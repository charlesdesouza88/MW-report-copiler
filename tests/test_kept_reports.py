"""Generated reports are copied to the database so a redeploy (empty OUT_DIR) doesn't lose them."""

from pathlib import Path

import pytest

import app as web_app
from db_store import DatabaseStore
from test_app import _init_user_store, _lessons_csv, _login, _students_csv


@pytest.fixture
def school(monkeypatch, tmp_path):
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "output"
    data_dir.mkdir()
    out_dir.mkdir()
    (data_dir / "students.csv").write_text(_students_csv(), encoding="utf-8")
    (data_dir / "lessons.csv").write_text(_lessons_csv(), encoding="utf-8")
    _init_user_store(monkeypatch, data_dir)
    monkeypatch.setattr(web_app, "BASE", Path(web_app.__file__).parent)
    monkeypatch.setattr(web_app, "DATA_DIR", data_dir)
    monkeypatch.setattr(web_app, "TMPL_DIR", Path(web_app.__file__).parent / "templates")
    monkeypatch.setattr(web_app, "OUT_DIR", out_dir)
    store = DatabaseStore(f"sqlite:///{tmp_path / 'app.db'}")
    store.initialize()
    client = web_app.app.test_client()
    _login(client)
    return {"store": store, "out_dir": out_dir, "client": client, "monkeypatch": monkeypatch}


def test_store_saves_and_loads_reports(tmp_path):
    store = DatabaseStore(f"sqlite:///{tmp_path / 'app.db'}")
    store.initialize()
    assert store.load_generated_reports() == {}
    store.save_generated_reports({"a_report.html": "<p>1</p>", "b_report.html": "<p>2</p>"})
    store.save_generated_reports({"a_report.html": "<p>new</p>"})
    assert store.load_generated_reports() == {"a_report.html": "<p>new</p>", "b_report.html": "<p>2</p>"}


def test_generated_reports_come_back_after_output_is_wiped(school):
    out_dir, store = school["out_dir"], school["store"]
    school["monkeypatch"].setattr(web_app, "db_store", None)
    response = school["client"].post("/generate")
    assert response.status_code == 302
    generated = {p.name: p.read_text(encoding="utf-8") for p in out_dir.glob("*.html")}
    assert generated

    # Keep the copy, as generation does when the database is on.
    school["monkeypatch"].setattr(web_app, "db_store", store)
    web_app._keep_generated_reports()
    assert store.load_generated_reports() == generated

    # A redeploy starts with an empty output folder.
    for path in out_dir.glob("*.html"):
        path.unlink()
    assert web_app._restore_generated_reports() == len(generated)
    assert {p.name: p.read_text(encoding="utf-8") for p in out_dir.glob("*.html")} == generated

    # Nothing to do the second time, and files on disk are never overwritten.
    name = next(iter(generated))
    (out_dir / name).write_text("<p>newer on disk</p>", encoding="utf-8")
    assert web_app._restore_generated_reports() == 0
    assert (out_dir / name).read_text(encoding="utf-8") == "<p>newer on disk</p>"


def test_generation_keeps_a_copy_in_the_database(school, monkeypatch):
    store = school["store"]
    monkeypatch.setattr(web_app, "db_store", store)
    calls = []
    real_keep = web_app._keep_generated_reports

    def spy():
        calls.append(True)
        real_keep()

    monkeypatch.setattr(web_app, "_keep_generated_reports", spy)
    monkeypatch.setattr(web_app, "generate_individual_reports",
                        lambda *a, **k: (school["out_dir"] / "Jane_report.html").write_text(
                            "<p>Jane</p>", encoding="utf-8"))
    monkeypatch.setattr(web_app, "generate_class_diagnostics", lambda *a, **k: None)
    monkeypatch.setattr(web_app, "_load_snapshot_store", lambda: {})
    monkeypatch.setattr(web_app, "upsert_month_snapshot_store", lambda *a, **k: {})
    monkeypatch.setattr(web_app, "_save_snapshot_store", lambda *a, **k: True)
    monkeypatch.setattr(web_app, "_load_lesson_attendance", lambda: [])
    monkeypatch.setattr(web_app, "_load_student_photos", lambda: {})
    web_app._run_report_generation([], [], "2026-11")
    assert calls == [True]
    assert store.load_generated_reports() == {"Jane_report.html": "<p>Jane</p>"}


def test_restore_skips_unsafe_names(school, monkeypatch):
    store, out_dir = school["store"], school["out_dir"]
    monkeypatch.setattr(web_app, "db_store", store)
    store.save_generated_reports({
        "../escape_report.html": "<p>x</p>",
        "notes.txt": "x",
        "ok_report.html": "<p>ok</p>",
    })
    web_app._restore_generated_reports()
    names = sorted(p.name for p in out_dir.iterdir())
    assert "ok_report.html" in names
    assert "notes.txt" not in names
    assert "escape_report.html" not in names
    assert not (out_dir.parent / "escape_report.html").exists()


def test_no_database_means_nothing_to_keep(school, monkeypatch):
    monkeypatch.setattr(web_app, "db_store", None)
    web_app._keep_generated_reports()
    assert web_app._restore_generated_reports() == 0
