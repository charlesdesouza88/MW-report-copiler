"""Account and sign-in protections from the Dec 31 security audit."""

import io
import json
import time
from datetime import timedelta

import pytest

import app as web_app
from auth import UserStore
from csv_safety import escape_cell, unescape_cell

STUDENTS_HEADER = (
    "teacher,turma,turma_display,nivel,horario,student_name,participacao,comportamento,"
    "speaking,listening,foco,writing,reading,gramatica,trabalho_equipe,organizacao,"
    "pontualidade,respeito_regras,faltas,missed_aulas,aula_extra,feedback_participacao,"
    "feedback_foco,feedback_trabalho_equipe,recomendacoes,observacao\n"
)


@pytest.fixture
def site(monkeypatch, tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    out_dir = tmp_path / "output"
    out_dir.mkdir()
    monkeypatch.setattr(web_app, "DATA_DIR", data_dir)
    monkeypatch.setattr(web_app, "OUT_DIR", out_dir)
    monkeypatch.setattr(web_app, "db_store", None)
    store = UserStore(
        db_store=None,
        json_path=data_dir / "users.json",
        id_floor=lambda: web_app._highest_referenced_user_id(),
    )
    store.initialize()
    store.ensure_bootstrap_superadmin("boss@test.local", "bosspass1")
    monkeypatch.setattr(web_app, "user_store", store)
    monkeypatch.setattr(web_app, "SUPERADMIN_EMAIL", "boss@test.local")
    monkeypatch.setattr(web_app, "SUPERADMIN_PASSWORD", "bosspass1")
    web_app.account_login_throttle.reset()
    return data_dir


def _client(email, password, addr="10.0.0.1"):
    client = web_app.app.test_client()
    client.environ_base["REMOTE_ADDR"] = addr
    response = client.post("/login", data={"email": email, "password": password})
    assert response.status_code == 302, response.get_data(as_text=True)[:200]
    assert response.headers["Location"].endswith("/")
    return client


def _signed_in(client):
    response = client.get("/profile")
    return response.status_code == 200


# ── Account numbers ──────────────────────────────────────────────────────────────────

def test_user_store_never_goes_below_the_id_floor(tmp_path):
    store = UserStore(json_path=tmp_path / "users.json", id_floor=lambda: 7)
    store.initialize()
    store.ensure_bootstrap_superadmin("boss@test.local", "bosspass1")
    assert store.get_by_email("boss@test.local")["id"] == 8
    assert store.create_teacher("a@test.local", "teachpass1", "Ana") == 9


def test_user_store_still_creates_accounts_when_the_floor_fails(tmp_path):
    def broken():
        raise RuntimeError("store offline")

    store = UserStore(json_path=tmp_path / "users.json", id_floor=broken)
    store.initialize()
    store.ensure_bootstrap_superadmin("boss@test.local", "bosspass1")
    assert store.create_teacher("a@test.local", "teachpass1", "Ana") == 2


def test_deleted_account_number_is_not_given_to_the_next_account(site):
    store = web_app.user_store
    old_id = store.create_teacher("old@test.local", "teachpass1", "Old")
    teacher = _client("old@test.local", "teachpass1")  # writes a login event for old_id
    assert _signed_in(teacher)

    store.delete_user(old_id)
    new_id = store.create_teacher("new@test.local", "teachpass2", "New")

    assert new_id > old_id
    assert not _signed_in(teacher)


def test_old_sign_in_cannot_open_an_account_that_reused_its_number(site, monkeypatch):
    # Older data may already hold a reused number; the sign-in check still refuses it.
    store = web_app.user_store
    monkeypatch.setattr(store, "id_floor", None)
    old_id = store.create_teacher("old@test.local", "teachpass1", "Old")
    teacher = _client("old@test.local", "teachpass1")
    events = site / "login_events.json"
    if events.exists():
        events.unlink()

    store.delete_user(old_id)
    assert store.create_teacher("new@test.local", "teachpass2", "New") == old_id

    assert not _signed_in(teacher)


# ── Ending sign-ins ──────────────────────────────────────────────────────────────────

def test_password_change_ends_the_teachers_other_sign_ins(site):
    store = web_app.user_store
    teacher_id = store.create_teacher("t@test.local", "teachpass1", "Tina")
    teacher = _client("t@test.local", "teachpass1")
    assert _signed_in(teacher)

    boss = _client("boss@test.local", "bosspass1")
    saved = boss.post("/admin/teachers", data={
        "action": "update", "user_id": str(teacher_id), "email": "t@test.local",
        "teacher_name": "Tina", "password": "newpass123", "active": "1",
    })
    assert saved.status_code == 200
    assert "Usuário atualizado." in saved.get_data(as_text=True)

    assert not _signed_in(teacher)
    assert _signed_in(_client("t@test.local", "newpass123"))


def test_changing_your_own_password_keeps_you_signed_in_here(site):
    boss = _client("boss@test.local", "bosspass1")
    other_device = _client("boss@test.local", "bosspass1", addr="10.0.0.2")
    boss_id = web_app.user_store.get_by_email("boss@test.local")["id"]

    boss.post("/admin/teachers", data={
        "action": "update", "user_id": str(boss_id), "email": "boss@test.local",
        "teacher_name": "", "password": "bosspass2", "active": "1",
    })

    assert _signed_in(boss)
    assert not _signed_in(other_device)


def test_sign_in_older_than_the_idle_limit_is_refused(site, monkeypatch):
    assert web_app.app.permanent_session_lifetime == timedelta(minutes=120)
    store = web_app.user_store
    store.create_teacher("t@test.local", "teachpass1", "Tina")
    teacher = _client("t@test.local", "teachpass1")
    assert _signed_in(teacher)

    monkeypatch.setattr(web_app.app, "permanent_session_lifetime", timedelta(seconds=1))
    time.sleep(2.2)
    response = teacher.get("/profile")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_each_request_renews_the_idle_limit(site, monkeypatch):
    web_app.user_store.create_teacher("t@test.local", "teachpass1", "Tina")
    teacher = _client("t@test.local", "teachpass1")
    monkeypatch.setattr(web_app.app, "permanent_session_lifetime", timedelta(seconds=3))
    for _ in range(3):
        time.sleep(1.2)
        assert _signed_in(teacher)


def test_sign_out_needs_the_button_not_a_link(site):
    boss = _client("boss@test.local", "bosspass1")
    page = boss.get("/").get_data(as_text=True)
    assert 'action="/logout"' in page and 'method="post"' in page

    typed = boss.get("/logout")
    assert typed.status_code == 302
    assert _signed_in(boss)

    signed_out = boss.post("/logout")
    assert "/login" in signed_out.headers["Location"]
    assert not _signed_in(boss)


def test_sign_out_link_still_works_when_already_signed_out(site):
    response = web_app.app.test_client().get("/logout")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_sign_out_form_carries_a_csrf_token(site):
    web_app.app.config["WTF_CSRF_ENABLED"] = True
    try:
        client = web_app.app.test_client()
        login_page = client.get("/login").get_data(as_text=True)
        token = login_page.split('name="csrf_token" value="')[1].split('"')[0]
        client.post("/login", data={
            "email": "boss@test.local", "password": "bosspass1", "csrf_token": token,
        })
        page = client.get("/").get_data(as_text=True)
        form = page.split('action="/logout"')[1].split("</form>")[0]
        assert 'name="csrf_token"' in form
        assert client.post("/logout").status_code == 400  # no token: refused
    finally:
        web_app.app.config["WTF_CSRF_ENABLED"] = False


# ── Admins and other admins ──────────────────────────────────────────────────────────

def _admin_pair(store):
    admin_id = store.create_admin("admin1@test.local", "adminpass1")
    other_id = store.create_admin("admin2@test.local", "adminpass2")
    teacher_id = store.create_teacher("t@test.local", "teachpass1", "Tina")
    return admin_id, other_id, teacher_id


def test_admin_cannot_change_or_remove_another_admin(site):
    store = web_app.user_store
    admin_id, other_id, _ = _admin_pair(store)
    admin = _client("admin1@test.local", "adminpass1")

    changed = admin.post("/admin/teachers", data={
        "action": "update", "user_id": str(other_id), "email": "taken@test.local",
        "teacher_name": "", "password": "hijacked1", "active": "1",
    }).get_data(as_text=True)
    removed = admin.post("/admin/teachers", data={
        "action": "delete", "user_id": str(other_id),
    }).get_data(as_text=True)

    assert changed.count("Somente um superadmin pode alterar esta conta.") >= 1
    assert "Somente um superadmin pode alterar esta conta." in removed
    other = store.get_by_id(other_id)
    assert other["email"] == "admin2@test.local"
    assert store.authenticate("admin2@test.local", "adminpass2")


def test_admin_still_manages_teachers_and_their_own_account(site):
    store = web_app.user_store
    admin_id, other_id, teacher_id = _admin_pair(store)
    admin = _client("admin1@test.local", "adminpass1")

    admin.post("/admin/teachers", data={
        "action": "update", "user_id": str(teacher_id), "email": "t@test.local",
        "teacher_name": "Tina", "password": "teachpass9", "active": "1",
    })
    admin.post("/admin/teachers", data={
        "action": "update", "user_id": str(admin_id), "email": "admin1@test.local",
        "teacher_name": "", "password": "adminpass9", "active": "1",
    })

    assert store.authenticate("t@test.local", "teachpass9")
    assert store.authenticate("admin1@test.local", "adminpass9")
    assert _signed_in(admin)


def test_users_page_hides_edit_for_accounts_an_admin_cannot_change(site):
    store = web_app.user_store
    admin_id, other_id, teacher_id = _admin_pair(store)
    boss_id = store.get_by_email("boss@test.local")["id"]

    admin_html = _client("admin1@test.local", "adminpass1").get("/admin/teachers").get_data(as_text=True)
    assert f'id="edit-{teacher_id}"' in admin_html
    assert f'id="edit-{admin_id}"' in admin_html
    assert f'id="edit-{other_id}"' not in admin_html
    assert f'id="edit-{boss_id}"' not in admin_html

    boss_html = _client("boss@test.local", "bosspass1").get("/admin/teachers").get_data(as_text=True)
    for user_id in (admin_id, other_id, teacher_id):
        assert f'id="edit-{user_id}"' in boss_html


# ── Sign-in limits ───────────────────────────────────────────────────────────────────

def test_one_account_is_limited_even_across_many_addresses(site):
    for attempt in range(10):
        client = web_app.app.test_client()
        client.environ_base["REMOTE_ADDR"] = f"10.1.0.{attempt}"
        response = client.post("/login", data={"email": "Boss@Test.local", "password": "wrong"})
        assert response.status_code == 200

    client = web_app.app.test_client()
    client.environ_base["REMOTE_ADDR"] = "10.1.0.99"
    blocked = client.post("/login", data={"email": "boss@test.local", "password": "bosspass1"})
    assert blocked.status_code == 429

    # Another teacher on the same network is not affected.
    web_app.user_store.create_teacher("t@test.local", "teachpass1", "Tina")
    assert _signed_in(_client("t@test.local", "teachpass1", addr="10.1.0.99"))


# ── Spreadsheet formulas in exports ──────────────────────────────────────────────────

@pytest.mark.parametrize("raw, exported", [
    ("=HYPERLINK(\"http://x\",\"x\")", "'=HYPERLINK(\"http://x\",\"x\")"),
    ("+cmd", "'+cmd"),
    ("@SUM(A1)", "'@SUM(A1)"),
    ("-2+3", "'-2+3"),
    ("\t=1", "'\t=1"),
    ("-1", "-1"),
    ("+2", "+2"),
    ("4,5", "4,5"),
    ("Good work", "Good work"),
    ("", ""),
])
def test_escape_cell(raw, exported):
    assert escape_cell(raw) == exported
    assert unescape_cell(exported) == raw


def test_unescape_leaves_ordinary_apostrophes():
    assert unescape_cell("'Tis fine") == "'Tis fine"
    assert unescape_cell("'5") == "'5"


def test_student_export_escapes_formulas_and_reimports_unchanged(site):
    row = (
        "Chuck,MASTER,Masters,Adults Book 4,Tue 19:00,Jane Doe,4,3,4,5,4,3,4,2,3,3,3,3,1,2,,"
        "\"=HYPERLINK(\"\"http://evil\"\",\"\"x\"\")\",Focus,Team,@risk,-1\n"
    )
    (site / "students.csv").write_text(STUDENTS_HEADER + row, encoding="utf-8")
    boss = _client("boss@test.local", "bosspass1")

    export = boss.get("/upload/download/students")
    assert export.status_code == 200
    text = export.get_data(as_text=True)
    assert "'=HYPERLINK" in text
    assert "'@risk" in text
    assert ",-1" in text and "'-1" not in text

    # Sending the export back through Upload CSV gives the teacher's words back unchanged.
    from csv_import import parse_upload_csv

    rows, _note, errors = parse_upload_csv("students", text.lstrip("\ufeff"))
    assert not errors
    assert rows[0]["feedback_participacao"] == '=HYPERLINK("http://evil","x")'
    assert rows[0]["recomendacoes"] == "@risk"
    assert rows[0]["observacao"] == "-1"

    saved = boss.post("/upload", data={
        "students": (io.BytesIO(export.get_data()), "students.csv"),
        "confirm_replace": "1",
    }, content_type="multipart/form-data")
    assert saved.status_code == 200
    assert "Alunos carregado" in saved.get_data(as_text=True)


def test_full_backup_csv_escapes_formulas(site, monkeypatch):
    class FakeDb:
        def export_all(self):
            return {
                "students": [{"student_name": "Jane", "observacao": "=1+1"}],
                "lessons": [{"turma": "MASTER", "licao_conteudo": "+bad"}],
            }

    monkeypatch.setattr(web_app, "db_store", FakeDb())
    boss = _client("boss@test.local", "bosspass1")
    import zipfile

    archive = zipfile.ZipFile(io.BytesIO(boss.get("/admin/backups/download").get_data()))
    assert "'=1+1" in archive.read("alunos.csv").decode("utf-8")
    assert "'+bad" in archive.read("aulas.csv").decode("utf-8")
    data = json.loads(archive.read("mister_wiz_dados.json"))
    assert data["students"][0]["observacao"] == "=1+1"  # the JSON copy stays exact
