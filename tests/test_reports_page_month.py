"""Reports page: a month with no reports shows every month, and class codes read as names."""

import app as web_app
from test_teacher_isolation import school  # noqa: F401  (pytest fixture)


def _admin():
    client = web_app.app.test_client()
    assert client.post("/login", data={"email": "admin@test.local", "password": "testpass"}).status_code in (302, 303)
    return client


def test_month_without_reports_shows_every_month(school):
    lessons = school["data"] / "lessons.csv"
    lessons.write_text(lessons.read_text(encoding="utf-8") + "MASTER,2,06/10/2026,Next lesson,,\n", encoding="utf-8")
    admin = _admin()

    page = admin.get("/reports?month=2026-10").get_data(as_text=True)
    assert 'data-month-empty="2026-10"' in page
    assert "Mostrando todos os meses" in page
    assert "searchParams.delete('month')" in page  # ?month=2026-10 no longer filters to nothing
    assert '"month": "2026-10"' not in page

    page = admin.get("/reports?month=2026-09").get_data(as_text=True)
    assert "data-month-empty" not in page
    assert "searchParams.delete('month')" not in page and '"month": "2026-09"' in page


def test_readable_class_code():
    f = web_app.readable_class_code
    assert f("KIDS_01_SUNNY") == "Kids 01 Sunny"
    assert f("teens 01") == "Teens 01"
    assert f("CLOUD") == "Cloud"
    assert f("VIP A1") == "VIP A1"
    assert f("") == ""
