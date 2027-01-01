"""Screen layout checks in a real browser, on a phone width and a desktop width.

Each signed-in page is rendered by the app, saved with its CSS pointing at the files in
static/, and opened in headless Chrome. A small script then measures the page: nothing
may be wider than the screen, no visible text may be smaller than 12 px, and on a phone
the Excluir button on a student card must be narrower than Editar. Chrome is on the CI
runner, so these run on every pull request; without Chrome they are skipped.
"""

from __future__ import annotations

import html as htmlmod
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import app as web_app
from test_app import _init_teacher_store, _login, _students_csv

ROOT = Path(__file__).resolve().parent.parent
CHROME_MAC = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


def _chrome_bin() -> Path | None:
    if CHROME_MAC.exists():
        return CHROME_MAC
    for name in ("google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return Path(found)
    return None


PROBE_JS = """
<script>
window.addEventListener('load', function () {
  setTimeout(function () {
    var out = {width: window.innerWidth, overflow: [], small: [], cards: []};
    var doc = document.documentElement;
    if (doc.scrollWidth > window.innerWidth + 1) {
      document.querySelectorAll('body *').forEach(function (el) {
        var r = el.getBoundingClientRect();
        if (r.width && r.right > window.innerWidth + 1 && !el.closest('.table-wrap, .csv-preview-wrap, [style*="overflow"]')) {
          out.overflow.push((el.className || el.tagName) + ':' + Math.round(r.right));
        }
      });
      out.overflow = out.overflow.slice(0, 5);
      if (!out.overflow.length) out.overflow.push('page:' + doc.scrollWidth);
    }
    document.querySelectorAll('body *').forEach(function (el) {
      if (!el.offsetParent && getComputedStyle(el).position !== 'fixed') return;
      var hasText = Array.prototype.some.call(el.childNodes, function (n) {
        return n.nodeType === 3 && n.textContent.trim();
      });
      if (!hasText) return;
      var size = parseFloat(getComputedStyle(el).fontSize);
      if (size < 12) out.small.push(el.tagName + '.' + el.className + ':' + size + ':' + el.textContent.trim().slice(0, 20));
    });
    out.small = out.small.slice(0, 5);
    document.querySelectorAll('.student-card-actions').forEach(function (box) {
      var edit = box.querySelector('a.btn');
      var del = box.querySelector('.btn-danger');
      if (edit && del && edit.offsetParent) {
        out.cards.push([Math.round(edit.getBoundingClientRect().width), Math.round(del.getBoundingClientRect().width)]);
      }
    });
    document.body.setAttribute('data-layout-check', JSON.stringify(out));
  }, 300);
});
</script>
"""


def _static_to_files(page: str) -> str:
    static = (ROOT / "static").resolve().as_uri()
    page = re.sub(r'(href|src)="/static/([^"?]+)(\?[^"]*)?"', lambda m: f'{m.group(1)}="{static}/{m.group(2)}"', page)
    return page.replace("</body>", PROBE_JS + "\n</body>")


def _measure(tmp_path: Path, name: str, page: str, width: int, height: int) -> dict:
    target = tmp_path / f"{name}-{width}.html"
    target.write_text(_static_to_files(page), encoding="utf-8")
    profile = tmp_path / f"profile-{name}-{width}"
    profile.mkdir()
    proc = subprocess.Popen(
        [
            str(_chrome_bin()), "--headless=new", "--disable-gpu", "--hide-scrollbars",
            f"--window-size={width},{height}", "--virtual-time-budget=4000",
            f"--user-data-dir={profile}", "--allow-file-access-from-files",
            "--dump-dom", target.resolve().as_uri(),
        ],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        stdout, _stderr = proc.communicate(timeout=60)
    except subprocess.TimeoutExpired:
        proc.kill()
        stdout, _stderr = proc.communicate()
    match = re.search(r'data-layout-check="([^"]*)"', (stdout or b"").decode("utf-8", "replace"))
    assert match, f"layout probe did not run for {name} at {width}px"
    return json.loads(htmlmod.unescape(match.group(1)))


@pytest.fixture
def pages(monkeypatch, tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "students.csv").write_text(_students_csv(), encoding="utf-8")
    (data_dir / "lessons.csv").write_text(
        "turma,aula_num,date,licao_conteudo,atividade_extra,habilidades\nMASTER,1,01/09/2026,Lesson 1,,\n",
        encoding="utf-8",
    )
    (data_dir / "extra_sessions.csv").write_text(
        "teacher,student_name,turma,date,horario,turno,session_type,assuntos,observacao,contatado,marcado,realizado\n"
        "Chuck,Jane Doe,MASTER,10/10/2026,09:00,Manhã,Reposição,,,,,\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(web_app, "DATA_DIR", data_dir)
    monkeypatch.setattr(web_app, "OUT_DIR", tmp_path / "output")
    monkeypatch.setattr(web_app, "db_store", None)
    web_app.OUT_DIR.mkdir()
    _init_teacher_store(monkeypatch, data_dir, teacher_name="Chuck")

    rendered = {"login": web_app.app.test_client().get("/login").get_data(as_text=True)}
    admin = web_app.app.test_client()
    _login(admin)
    for path in ("/", "/students", "/lessons", "/extra-sessions", "/reports", "/upload",
                 "/admin/teachers", "/students/0/edit", "/extra-sessions/new"):
        response = admin.get(path)
        assert response.status_code == 200, path
        rendered["admin" + path.replace("/", "_")] = response.get_data(as_text=True)
    teacher = web_app.app.test_client()
    _login(teacher, email="teacher@test.local", password="teachpass")
    for path in ("/", "/students"):
        rendered["teacher" + path.replace("/", "_")] = teacher.get(path).get_data(as_text=True)
    return rendered


@pytest.mark.skipif(_chrome_bin() is None, reason="Chrome is required to measure the screen layout")
@pytest.mark.parametrize("width,height", [(390, 844), (1280, 900)], ids=["phone", "desktop"])
def test_pages_fit_the_screen_and_text_is_readable(pages, tmp_path, width, height):
    problems = []
    cards_seen = []
    for name, page in pages.items():
        result = _measure(tmp_path, name, page, width, height)
        if result["overflow"]:
            problems.append(f"{name} wider than screen: {result['overflow']}")
        if result["small"]:
            problems.append(f"{name} small text: {result['small']}")
        cards_seen.extend(result["cards"])
    if width < 640:
        assert cards_seen, "no student cards measured on the phone"
        for edit_width, delete_width in cards_seen:
            if delete_width >= edit_width:
                problems.append(f"Excluir {delete_width}px not narrower than Editar {edit_width}px")
    assert not problems, " | ".join(problems)[:900]
