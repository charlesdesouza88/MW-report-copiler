"""Interface fixes from the Dec 31 audit: linked labels, readable red, text size, wording."""

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

import app as web_app
from test_app import _init_teacher_store, _login, _seed_teacher_classes, _students_csv

ROOT = Path(__file__).resolve().parent.parent
CONTROLS = {"input", "select", "textarea"}


class FormAudit(HTMLParser):
    """Collects ids, label targets, and bare labels that sit right before a control."""

    def __init__(self):
        super().__init__()
        self.ids = []
        self.label_targets = []
        self.bare_labels = []
        self._open_label = None  # (has_for, text, wrapped_control)
        self._last_bare = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("id"):
            self.ids.append(attrs["id"])
        if tag == "label":
            self._open_label = {"for": attrs.get("for"), "text": "", "wraps": False}
            if attrs.get("for"):
                self.label_targets.append(attrs["for"])
            return
        if tag in CONTROLS and attrs.get("type") != "hidden":
            if self._open_label is not None:
                self._open_label["wraps"] = True
            elif self._last_bare is not None:
                if not attrs.get("aria-label"):
                    self.bare_labels.append(self._last_bare)
                self._last_bare = None
        elif tag in ("div", "p", "label"):
            self._last_bare = None

    def handle_data(self, data):
        if self._open_label is not None:
            self._open_label["text"] += data

    def handle_endtag(self, tag):
        if tag == "label" and self._open_label is not None:
            label = self._open_label
            self._open_label = None
            if not label["for"] and not label["wraps"]:
                self._last_bare = label["text"].strip()


def _audit(html):
    parser = FormAudit()
    parser.feed(html)
    return parser


@pytest.fixture
def admin_site(monkeypatch, tmp_path):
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
    return data_dir


ADMIN_PAGES = [
    "/", "/students/new", "/students/0/edit", "/lessons/new", "/lessons/0/edit",
    "/extra-sessions/new", "/extra-sessions/0/edit", "/turmas/MASTER/edit?teacher=Chuck",
    "/admin/teachers", "/admin/turmas/transfer", "/admin/alunos/transfer", "/profile",
]
TEACHER_PAGES = ["/", "/students/new", "/students/0/edit", "/lessons/new", "/extra-sessions/new"]


def _check_page(client, path):
    response = client.get(path)
    assert response.status_code == 200, (path, response.status_code)
    page = _audit(response.get_data(as_text=True))
    duplicates = sorted({i for i in page.ids if page.ids.count(i) > 1})
    assert not duplicates, (path, duplicates)
    missing = [t for t in page.label_targets if t not in page.ids]
    assert not missing, (path, missing)
    assert not page.bare_labels, (path, page.bare_labels)


@pytest.mark.parametrize("path", ADMIN_PAGES)
def test_admin_form_labels_point_at_their_fields(admin_site, path):
    client = web_app.app.test_client()
    _login(client)
    _check_page(client, path)


@pytest.mark.parametrize("path", TEACHER_PAGES)
def test_teacher_form_labels_point_at_their_fields(admin_site, path):
    client = web_app.app.test_client()
    _login(client, email="teacher@test.local", password="teachpass")
    _check_page(client, path)


def test_login_page_labels_help_and_password_box():
    html = web_app.app.test_client().get("/login").get_data(as_text=True)
    page = _audit(html)
    assert not page.bare_labels
    assert set(page.label_targets) <= set(page.ids)
    assert "Esqueci minha senha" in html
    assert "Fale com a coordenação" in html
    password = re.search(r'<input type="password"[^>]*>', html).group(0)
    assert "placeholder" not in password


def test_login_error_is_announced(monkeypatch, tmp_path):
    monkeypatch.setattr(web_app, "DATA_DIR", tmp_path)
    from test_app import _init_user_store

    _init_user_store(monkeypatch, tmp_path)
    html = web_app.app.test_client().post(
        "/login", data={"email": "admin@test.local", "password": "wrong"},
    ).get_data(as_text=True)
    assert 'role="alert"' in html and "E-mail ou senha incorretos." in html


# ── Colour and text size ─────────────────────────────────────────────────────────────

def _luminance(hex_colour):
    channels = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(a, b):
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_red_is_readable_on_white_and_on_the_error_box():
    css = (ROOT / "static/css/brand.css").read_text(encoding="utf-8")
    red = re.search(r"--red:\s*(#[0-9A-Fa-f]{6})", css).group(1)
    assert _contrast(red, "#FFFFFF") >= 4.5
    assert _contrast(red, "#F8E1E0") >= 4.5  # login and alert error boxes
    assert _contrast(red, "#FADBD8") >= 4.5
    for path in (ROOT / "web_templates").rglob("*.html"):
        assert "#E24B4A" not in path.read_text(encoding="utf-8"), path.name


def test_no_screen_text_below_12px():
    small = re.compile(r"font-size:\s*(\d+(?:\.\d+)?)px")
    for path in (ROOT / "web_templates").rglob("*.html"):
        if path.name == "extra_sessions_print.html":  # paper layout, sized for A4
            continue
        for match in small.finditer(path.read_text(encoding="utf-8")):
            assert float(match.group(1)) >= 12, (path.name, match.group(0))


# ── Wording ──────────────────────────────────────────────────────────────────────────

def test_menu_and_pages_use_portuguese_names(admin_site):
    client = web_app.app.test_client()
    _login(client)
    html = client.get("/").get_data(as_text=True)
    assert "</span> Início" in html
    assert "</span> Importar CSV" in html
    assert "Dashboard" not in re.sub(r"<style.*?</style>|<script.*?</script>", "", html, flags=re.S)
    assert "Upload CSV" not in html
    missing = client.get("/nao-existe").get_data(as_text=True)
    assert "Voltar ao início" in missing


def test_database_line_only_shows_when_something_is_wrong(admin_site, monkeypatch):
    client = web_app.app.test_client()
    _login(client)
    monkeypatch.setattr(web_app, "_database_status", lambda **_kw: {
        "configured": True, "connected": True, "message": "Connected to PostgreSQL.",
        "student_rows": 1, "lesson_rows": 1,
    })
    html = client.get("/").get_data(as_text=True)
    assert "Connected to PostgreSQL" not in html
    assert "Banco de dados" not in html

    monkeypatch.setattr(web_app, "_database_status", lambda **_kw: {
        "configured": True, "connected": False, "message": "Database unavailable.",
    })
    html = client.get("/").get_data(as_text=True)
    assert "Banco de dados indisponível" in html
    assert "Database unavailable." not in html


# ── Phone layout ─────────────────────────────────────────────────────────────────────

def test_phone_delete_button_is_smaller_than_edit_and_rows_do_not_fade():
    css = (ROOT / "web_templates/base.html").read_text(encoding="utf-8")
    assert ".student-card-actions { display: grid; grid-template-columns: 1fr auto;" in css
    assert ".student-card-actions .btn-danger { background: #fff; color: var(--red);" in css
    assert "tr.filter-row-item { animation: none; }" in css


def test_the_label_check_catches_a_bare_label():
    page = _audit('<div><label>Nome</label><input name="x"></div><label for="y">Y</label>')
    assert page.bare_labels == ["Nome"]
    assert page.label_targets == ["y"] and "y" not in page.ids
