from form_ui import (
    NIVEL_CHOICES,
    capitalize_student_name,
    date_from_form,
    format_class_schedule,
    format_date_for_input,
    is_valid_nivel,
    is_valid_weekday,
    parse_storage_date,
    parse_time_range_from_horario,
    storage_date_to_iso,
    turma_code_from_nivel,
)


def test_capitalize_student_name():
    assert capitalize_student_name('maria da silva') == 'Maria da Silva'
    assert capitalize_student_name('JOÃO PEDRO') == 'João Pedro'
    assert capitalize_student_name('  ana-clara  de  souza ') == 'Ana-Clara de Souza'
    assert capitalize_student_name("d'angelo") == "D'Angelo"
    assert capitalize_student_name('jane doe (MASTER)') == 'Jane Doe (MASTER)'
    assert capitalize_student_name('') == ''


def test_nivel_choices():
    assert 'KIDS 1' in NIVEL_CHOICES
    assert 'TEENS 5' in NIVEL_CHOICES
    assert len(NIVEL_CHOICES) == 9


def test_turma_code_from_nivel():
    assert turma_code_from_nivel('KIDS 1') == 'KIDS_1'
    assert turma_code_from_nivel('TEENS 3') == 'TEENS_3'


def test_is_valid_nivel():
    assert is_valid_nivel('KIDS 2')
    assert not is_valid_nivel('Adults Book 4')


def test_is_valid_weekday():
    assert is_valid_weekday('Terça-feira')
    assert not is_valid_weekday('Feriado')


def test_format_class_schedule():
    assert format_class_schedule(
        ['Terça-feira', 'Quinta-feira'], '19:00', '20:00',
    ) == 'Terça-feira e Quinta-feira 19:00 - 20:00'
    assert format_class_schedule([], '19:00', '20:00') == '19:00 - 20:00'


def test_parse_storage_date_brazilian_day_first():
    assert parse_storage_date('05/03/2026') == '05/03/2026'
    assert parse_storage_date('5/3/26') == '05/03/2026'
    # Today is pinned to 23/10/2026: next March is closer than last March.
    assert parse_storage_date('05/03') == '05/03/2027'
    assert parse_storage_date('2026-03-05') == '05/03/2026'
    assert parse_storage_date('03/05/2026') == '03/05/2026'
    assert parse_storage_date('') == ''
    assert parse_storage_date('not-a-date') == ''


def test_parse_storage_date_rejects_implausible_years():
    # A 1966 typo used to open a "2º semestre 1966" and clone every class into it.
    assert parse_storage_date('15/09/1966') == ''
    assert parse_storage_date('1966-09-15') == ''
    assert parse_storage_date('15/09/2126') == ''
    assert parse_storage_date('2026-13-01') == ''
    assert parse_storage_date('15/09/2000') == '15/09/2000'
    assert parse_storage_date('15/09/66') == '15/09/2066'


def test_format_date_for_input():
    assert format_date_for_input('01/02/2026') == '01/02/2026'
    assert format_date_for_input('2026-02-01') == '01/02/2026'


def test_storage_date_to_iso_from_brazilian():
    assert storage_date_to_iso('05/03/2026') == '2026-03-05'


def test_date_from_form_accepts_brazilian_text():
    class Form(dict):
        def get(self, key, default=''):
            return super().get(key, default)

    assert date_from_form(Form({'date_picker': '10/02/2026'})) == '10/02/2026'
    assert date_from_form(Form({'date_picker': '2026-02-10'})) == '10/02/2026'


def test_parse_time_range_from_horario():
    assert parse_time_range_from_horario('Terça e quinta, 19:00 - 20:00') == (
        '19:00', '20:00',
    )
    assert parse_time_range_from_horario('Tue 19:00') == ('', '')


def test_yearless_input_takes_the_year_closest_to_today():
    from datetime import date
    from form_ui import year_for_day_month

    # Early January: a December lesson is last year's, a March lesson this year's.
    assert year_for_day_month(15, 12, date(2027, 1, 5)) == 2026
    assert year_for_day_month(15, 8, date(2027, 1, 5)) == 2026
    assert year_for_day_month(15, 3, date(2027, 1, 5)) == 2027
    # Late December: next February.
    assert year_for_day_month(10, 2, date(2026, 12, 20)) == 2027
    # Mid-semester: this month stays this year.
    assert year_for_day_month(15, 3, date(2027, 3, 20)) == 2027
    assert year_for_day_month(15, 9, date(2027, 9, 1)) == 2027
    # 29/02 only exists in a leap year.
    assert year_for_day_month(29, 2, date(2027, 3, 1)) == 2028


def test_saved_dates_without_a_year_stay_in_2026_after_new_year(monkeypatch):
    """Rows saved as 15/03 read as March 2026 all of 2026; Jan 1 must not move them."""
    from datetime import date
    import form_ui
    from form_ui import normalize_stored_date
    from report_periods import parse_lesson_month, semester_for_date

    for day in (date(2027, 1, 1), date(2027, 6, 1), date(2028, 2, 1)):
        monkeypatch.setattr(form_ui, 'today', lambda day=day: day)
        assert storage_date_to_iso('15/03') == '2026-03-15'
        assert format_date_for_input('15/03') == '15/03/2026'
        assert parse_lesson_month('20/11') == '2026-11'
        assert semester_for_date('20/11') == '2026-S2'
        assert normalize_stored_date('15/03') == '15/03/2026'
    assert normalize_stored_date('15/03/2025') == '15/03/2025'
    assert normalize_stored_date('sem data') == 'sem data'
