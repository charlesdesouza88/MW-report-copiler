import pytest

import app as web_app


@pytest.fixture(autouse=True)
def disable_security_middleware():
    """Disable CSRF and reset rate limit storage for each test."""
    web_app.app.config['WTF_CSRF_ENABLED'] = False
    web_app.limiter.reset()
    web_app.login_throttle.reset()
    web_app.account_login_throttle.reset()
    yield
    web_app.app.config['WTF_CSRF_ENABLED'] = True


@pytest.fixture(autouse=True)
def fixed_school_day(monkeypatch):
    """Tests book classes on fixed 2026 dates; the past-semester check must not age them out."""
    from datetime import date
    monkeypatch.setattr(web_app, 'school_today', lambda: date(2026, 10, 23))
    # Dates typed without a year (01/01) take the year closest to today; pin today in
    # 2026 too, so the fixtures' year-less lesson dates don't move to a new year on Jan 1.
    import form_ui
    monkeypatch.setattr(form_ui, 'today', lambda: date(2026, 10, 23))
