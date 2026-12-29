"""Reforço/reposição flow: a teacher flags a student, the coordination assigns a teacher and a date."""

import csv
import html as html_lib
import io
import re

import app as web_app
from extra_sessions import EXTRA_SESSION_FIELDS
from test_teacher_isolation import school  # noqa: F401  (pytest fixture: Chuck owns Jane/MASTER, Paula owns Bob/SPARK)

JANE = {"orig_turma": "MASTER", "orig_student_name": "Jane Doe"}


def _client(email, password):
    client = web_app.app.test_client()
    assert client.post("/login", data={"email": email, "password": password}).status_code in (302, 303)
    with client.session_transaction() as sess:
        sess["review_month"] = "2026-09"
    return client


def _sessions(school):
    text = (school["data"] / "extra_sessions.csv").read_text(encoding="utf-8")
    return list(csv.DictReader(io.StringIO(text)))


def _jane_reposicao(school):
    rows = [r for r in _sessions(school) if r["session_type"] == "Reposição" and r["turma"] == "MASTER"]
    assert len(rows) == 1, rows
    return rows[0]


def _flag_jane(chuck, value="Reposição"):
    resp = chuck.post("/students/0/autosave", data={
        **JANE, "teacher": "Chuck", "turma": "MASTER", "student_name": "Jane Doe", "aula_extra": value,
    }, headers={"Accept": "application/json"})
    assert resp.get_json()["ok"], resp.get_data(as_text=True)


def _panel(page):
    if 'id="aguardando-agendamento"' not in page:
        return ""
    return page.split('id="aguardando-agendamento"', 1)[1].split("<!-- /pedidos -->", 1)[0]


def _awaiting(page, student="Jane Doe"):
    """(index, identity hidden fields) of the student's awaiting row, as a browser would post them."""
    for idx, block in re.findall(r'data-awaiting="(\d+)"[^>]*>(.*?)(?=data-awaiting="|\Z)', _panel(page), re.S):
        if student in block:
            ident = {k: html_lib.unescape(v) for k, v in
                     re.findall(r'<input type="hidden" name="(orig_[a-z_]+)" value="([^"]*)"', block)}
            return int(idx), ident
    raise AssertionError(f"{student} not awaiting")


def _schedule(admin, teacher="Paula", date="2026-10-20", horario=""):
    idx, ident = _awaiting(admin.get("/extra-sessions").get_data(as_text=True))
    return admin.post(f"/extra-sessions/{idx}/schedule", data={
        **ident, "assigned_teacher": teacher, "date_picker": date, "horario": horario})


def test_print_handoff_lists_waiting_students_by_teacher(school):
    chuck = _client("chuck@test.local", "chuckpass")
    admin = _client("admin@test.local", "testpass")
    _flag_jane(chuck, "Reposição")

    page = admin.get("/extra-sessions/print").get_data(as_text=True)
    assert "Lista para os professores" in page
    assert 'data-handoff="Reposição"' in page
    assert 'data-teacher="Chuck"' in page and 'data-teacher="Paula"' in page
    assert "Jane Doe" in page and "Masters" in page
    assert "Bob Smith" in page and "Spark" in page
    assert 'data-handoff="Reforço"' not in page  # Jane's booked reforço stays off the sheet
    assert "Faltou:" in page  # missed lesson from the review
    assert "Horários que funcionam" in page and "Motivo" in page
    assert page.count('class="blank date"') >= 4
    # table-layout:fixed sizes columns from the first row (the full-width title), so the
    # widths only apply when declared on <col>; without them all four columns come out equal.
    assert page.count("<colgroup>") == page.count('class="handoff-table"') >= 1

    own = chuck.get("/extra-sessions/print").get_data(as_text=True)
    assert "Jane Doe" in own and "Bob Smith" not in own
    paula = school["paula"].get("/extra-sessions/print").get_data(as_text=True)
    assert "Bob Smith" in paula and "Jane Doe" not in paula

    listing = admin.get("/extra-sessions").get_data(as_text=True)
    assert "Lista para os professores" in listing


def test_flagged_student_waits_then_coordination_schedules(school):
    chuck = _client("chuck@test.local", "chuckpass")
    admin = _client("admin@test.local", "testpass")
    paula = school["paula"]
    _flag_jane(chuck)

    teacher_page = chuck.get("/extra-sessions").get_data(as_text=True)
    panel = _panel(teacher_page)
    assert "Aguardando agendamento (1)" in panel and "Aguardando a coordenação" in panel
    assert "Jane Doe" in panel and "Bob Smith" not in panel  # a teacher only sees their own students
    assert 'name="assigned_teacher"' not in panel

    admin_panel = _panel(admin.get("/extra-sessions").get_data(as_text=True))
    assert "Jane Doe" in admin_panel and "Bob Smith" in admin_panel  # the coordination sees everyone

    idx, ident = _awaiting(admin.get("/extra-sessions").get_data(as_text=True))
    forged = chuck.post(f"/extra-sessions/{idx}/schedule",
                        data={**ident, "assigned_teacher": "Chuck", "date_picker": "2026-10-20"})
    assert forged.status_code == 403  # teachers cannot schedule
    assert _jane_reposicao(school)["date"] == ""

    assert _schedule(admin, horario="15:30").status_code == 302
    row = _jane_reposicao(school)
    assert (row["teacher"], row["assigned_teacher"], row["date"], row["horario"], row["marcado"]) == \
        ("Chuck", "Paula", "20/10/2026", "15:30", "OK")
    assert "agendado com Prof. Paula em 20/10/2026 às 15:30" in admin.get("/extra-sessions").get_data(as_text=True)

    # The student's teacher and the class teacher both see it, and it left their waiting lists.
    for client in (chuck, paula):
        page = client.get("/extra-sessions").get_data(as_text=True)
        assert "20/10/2026" in page and "Jane Doe" not in _panel(page)
    assert "Aula com <strong>Prof. Paula</strong>" in chuck.get("/extra-sessions").get_data(as_text=True)

    # Chuck saving Jane again keeps the appointment (no reset, no duplicate request).
    _flag_jane(chuck)
    row = _jane_reposicao(school)
    assert row["assigned_teacher"] == "Paula" and row["date"] == "20/10/2026"


def test_schedule_requires_teacher_and_date(school):
    admin = _client("admin@test.local", "testpass")
    _flag_jane(_client("chuck@test.local", "chuckpass"))
    _schedule(admin, teacher="", date="2026-10-20")
    _schedule(admin, teacher="Paula", date="")
    assert _jane_reposicao(school)["date"] == ""
    assert "Escolha o professor e a data" in admin.get("/extra-sessions").get_data(as_text=True)


def test_class_teacher_can_record_the_class_but_not_take_over_or_delete(school):
    chuck = _client("chuck@test.local", "chuckpass")
    admin = _client("admin@test.local", "testpass")
    paula = school["paula"]
    _flag_jane(chuck)
    _schedule(admin)

    page = paula.get("/extra-sessions").get_data(as_text=True)
    edit_links = sorted(set(int(i) for i in re.findall(r'/extra-sessions/(\d+)/edit', page)))
    row = _jane_reposicao(school)
    ident = {f"orig_{k}": row[k] for k in ("student_name", "turma", "date", "session_type")}
    for i in edit_links:  # whichever index is Jane's, the forged owner/assignment must not stick
        paula.post(f"/extra-sessions/{i}/edit", data={
            **ident, "student_name": row["student_name"], "turma": "MASTER", "teacher": "Paula",
            "assigned_teacher": "Somebody Else", "session_type": "Reposição", "date_picker": "2026-10-27",
            "horario": "14:00", "turno": "Tarde", "marcado": "", "realizado": "OK",
        })
    row = _jane_reposicao(school)
    assert (row["teacher"], row["assigned_teacher"]) == ("Chuck", "Paula")
    assert row["date"] == "20/10/2026"
    assert row["realizado"] != "OK"
    assert row["marcado"] == "OK"

    for i in edit_links:
        paula.post(f"/extra-sessions/{i}/delete", data={**ident, "orig_date": row["date"]})
    _jane_reposicao(school)  # still there: only Chuck or the coordination may delete it


def test_teacher_edit_cannot_schedule_or_record_result(school):
    chuck = _client("chuck@test.local", "chuckpass")
    admin = _client("admin@test.local", "testpass")
    paula = school["paula"]
    _flag_jane(chuck)
    _schedule(admin, horario="09:00")
    row = _jane_reposicao(school)
    idx = sorted(set(int(i) for i in re.findall(
        r'/extra-sessions/(\d+)/edit', paula.get("/extra-sessions").get_data(as_text=True))))[0]

    form = paula.get(f"/extra-sessions/{idx}/edit").get_data(as_text=True)
    assert 'name="date_picker"' not in form
    assert 'name="horario"' not in form
    assert 'name="turno"' not in form
    assert 'name="marcado"' not in form
    assert 'name="realizado"' not in form
    assert 'name="teacher"' not in form
    assert "Chuck" in form
    assert "Paula" not in form.split("Aluno e professor", 1)[1].split("Agendamento", 1)[0]

    ident = _ident(row)
    paula.post(f"/extra-sessions/{idx}/edit", data={
        **ident, "student_name": row["student_name"], "turma": "MASTER",
        "session_type": "Reposição", "date_picker": "2026-10-27", "horario": "14:00",
        "turno": "Tarde", "marcado": "", "realizado": "OK", "motivo": "Kept by teacher",
    })
    row = _jane_reposicao(school)
    assert row["date"] == "20/10/2026"
    assert row["horario"] == "09:00"
    assert row["turno"] == ""
    assert row["marcado"] == "OK"
    assert row["realizado"] != "OK"
    assert row["motivo"] == "Kept by teacher"

    admin.post(f"/extra-sessions/{idx}/edit", data={
        **_ident(row), "student_name": row["student_name"], "turma": "MASTER",
        "teacher": "Chuck", "assigned_teacher": "Paula", "session_type": "Reposição",
        "date_picker": "21/10/2026", "horario": "10:00", "turno": "Tarde", "marcado": "OK",
    })
    row = _jane_reposicao(school)
    assert (row["date"], row["horario"], row["turno"]) == ("21/10/2026", "10:00", "Tarde")

    page = paula.get("/extra-sessions").get_data(as_text=True)
    out_idx = int(re.search(r'data-scheduled="(\d+)"', page).group(1))
    paula.post(f"/extra-sessions/{out_idx}/outcome", data={**_ident(row), "result": "OK"})
    assert _jane_reposicao(school)["realizado"] == "OK"


def _ident(row):
    return {f"orig_{k}": row[k] for k in ("student_name", "turma", "date", "session_type")}


def test_class_teacher_records_result_and_missed_class_goes_back_to_coordination(school):
    chuck = _client("chuck@test.local", "chuckpass")
    admin = _client("admin@test.local", "testpass")
    paula = school["paula"]
    _flag_jane(chuck)
    _schedule(admin, date="2026-10-20")
    row = _jane_reposicao(school)
    page = paula.get("/extra-sessions").get_data(as_text=True)
    idx = int(re.search(r'data-scheduled="(\d+)"', page).group(1))
    assert "Registrar resultado" in page

    # Student did not come: stays open, flagged for rescheduling.
    paula.post(f"/extra-sessions/{idx}/outcome", data={**_ident(row), "result": "NAO"})
    row = _jane_reposicao(school)
    assert row["realizado"] == "NÃO"
    assert "Faltou · reagendar" in admin.get("/extra-sessions").get_data(as_text=True)
    assert "A coordenação vai reagendar" in chuck.get("/extra-sessions").get_data(as_text=True)

    # Coordination reschedules: the missed mark is cleared.
    page = admin.get("/extra-sessions").get_data(as_text=True)
    a_idx = int(re.search(r'data-scheduled="(\d+)"', page).group(1))
    admin.post(f"/extra-sessions/{a_idx}/schedule", data={**_ident(row), "assigned_teacher": "Paula",
                                                          "date_picker": "2026-10-27"})
    row = _jane_reposicao(school)
    assert (row["date"], row["realizado"]) == ("27/10/2026", "")

    # Done, with what was worked on; the student's flag is cleared so no new request appears.
    paula.post(f"/extra-sessions/{idx}/outcome", data={**_ident(row), "result": "OK",
                                                        "assuntos": "Unit 3 past simple"})
    row = _jane_reposicao(school)
    assert (row["realizado"], row["assuntos"]) == ("OK", "Unit 3 past simple")
    page = chuck.get("/extra-sessions").get_data(as_text=True)
    assert "Jane Doe" not in _panel(page) and "Unit 3 past simple" in page.split('id="concluidas"', 1)[1]


def test_unrelated_teacher_cannot_record_result(school):
    chuck = _client("chuck@test.local", "chuckpass")
    admin = _client("admin@test.local", "testpass")
    _flag_jane(chuck)
    _schedule(admin, teacher="Chuck")
    row = _jane_reposicao(school)
    for i in range(4):
        school["paula"].post(f"/extra-sessions/{i}/outcome", data={**_ident(row), "result": "OK"})
    assert _jane_reposicao(school)["realizado"] == ""


def test_cancelling_a_request_does_not_bring_it_back(school):
    chuck = _client("chuck@test.local", "chuckpass")
    _flag_jane(chuck)
    page = chuck.get("/extra-sessions").get_data(as_text=True)
    action = re.search(r'action="(/extra-sessions/\d+/delete)"', _panel(page)).group(1)
    assert "Cancelar pedido" in _panel(page)
    chuck.post(action, data=_ident(_jane_reposicao(school)))
    chuck.get("/extra-sessions")  # page load reconciles flagged students
    assert not [r for r in _sessions(school) if r["turma"] == "MASTER" and r["session_type"] == "Reposição"]
    student = chuck.get("/students/0/edit").get_data(as_text=True)
    assert '<option value="Reposição" selected' not in student


def test_request_form_uses_roster_and_blocks_duplicates(school):
    chuck = _client("chuck@test.local", "chuckpass")
    form = chuck.get("/extra-sessions/new").get_data(as_text=True)
    assert 'value="MASTER|Jane Doe"' in form and "Bob Smith" not in form  # only own students

    resp = chuck.post("/extra-sessions/new", data={"student_pick": "SPARK|Bob Smith", "session_type": "Reforço"})
    assert resp.status_code == 400  # not Chuck's student
    chuck.post("/extra-sessions/new", data={"student_pick": "MASTER|Jane Doe", "session_type": "Nivelamento",
                                            "motivo": "Past simple"})
    chuck.post("/extra-sessions/new", data={"student_pick": "MASTER|Jane Doe", "session_type": "Nivelamento"})
    rows = [r for r in _sessions(school) if r["session_type"] == "Nivelamento"]
    assert len(rows) == 1
    assert (rows[0]["student_name"], rows[0]["turma"], rows[0]["teacher"], rows[0]["motivo"]) == \
        ("Jane Doe (MASTER)", "MASTER", "Chuck", "Past simple")
    page = chuck.get("/extra-sessions").get_data(as_text=True)
    assert "Past simple" in _panel(page) and "já tem um pedido de Nivelamento em aberto" in page


def test_edit_form_hides_internal_marker_and_keeps_request_linked(school):
    chuck = _client("chuck@test.local", "chuckpass")
    _flag_jane(chuck)
    idx, _ = _awaiting(chuck.get("/extra-sessions").get_data(as_text=True))
    edit = chuck.get(f"/extra-sessions/{idx}/edit").get_data(as_text=True)
    assert "__auto_aula_extra__" not in edit
    row = _jane_reposicao(school)
    chuck.post(f"/extra-sessions/{idx}/edit", data={**_ident(row), "student_name": row["student_name"],
                                                     "turma": "MASTER", "session_type": "Reposição",
                                                     "motivo": "Faltou às aulas 3 e 4", "observacao": ""})
    row = _jane_reposicao(school)
    assert row["observacao"] == "__auto_aula_extra__" and row["motivo"] == "Faltou às aulas 3 e 4"


def _dashboard_count(client):
    return int(re.search(r'data-extra-requested="(\d+)"', client.get("/").get_data(as_text=True)).group(1))


def test_dashboard_shows_pending_requests(school):
    chuck = _client("chuck@test.local", "chuckpass")
    admin = _client("admin@test.local", "testpass")
    paula = school["paula"]
    _flag_jane(chuck, value="")  # the fixture starts Jane flagged; begin from no request
    base_admin, base_chuck, base_paula = _dashboard_count(admin), _dashboard_count(chuck), _dashboard_count(paula)
    _flag_jane(chuck)  # counted even before anyone opens the Reforço page
    assert (_dashboard_count(admin), _dashboard_count(chuck), _dashboard_count(paula)) == \
        (base_admin + 1, base_chuck + 1, base_paula)
    _schedule(admin)
    assert (_dashboard_count(admin), _dashboard_count(chuck)) == (base_admin, base_chuck)
    assert "aguardando agendamento" in admin.get("/").get_data(as_text=True)
    assert "aguardando a coordenação" in chuck.get("/").get_data(as_text=True)


def test_result_only_for_scheduled_classes(school):
    chuck = _client("chuck@test.local", "chuckpass")
    _flag_jane(chuck)
    idx, _ = _awaiting(chuck.get("/extra-sessions").get_data(as_text=True))
    chuck.post(f"/extra-sessions/{idx}/outcome", data={**_ident(_jane_reposicao(school)), "result": "OK"})
    row = _jane_reposicao(school)
    assert row["realizado"] == "" and row["date"] == ""  # still a request, not "done"
    assert "Só é possível registrar o resultado de aulas agendadas" in chuck.get("/extra-sessions").get_data(as_text=True)


def _add_session_rows(school, *rows):
    path = school["data"] / "extra_sessions.csv"
    existing = _sessions(school)
    fields = EXTRA_SESSION_FIELDS
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in existing + [dict({f: "" for f in fields}, **r) for r in rows]:
            writer.writerow(row)


def test_renamed_student_keeps_one_request(school):
    chuck = _client("chuck@test.local", "chuckpass")
    _flag_jane(chuck)
    chuck.post("/students/0/autosave", data={
        **JANE, "teacher": "Chuck", "turma": "MASTER", "student_name": "Jane Doe Smith", "aula_extra": "Reposição",
    }, headers={"Accept": "application/json"})
    chuck.get("/extra-sessions")
    reps = [r for r in _sessions(school) if r["session_type"] == "Reposição" and r["turma"] == "MASTER"]
    assert [r["student_name"] for r in reps] == ["Jane Doe Smith (MASTER)"]


def test_requests_follow_the_roster_and_unknown_names_are_flagged(school):
    # Imported with the wrong teacher and no class, as on the live site; plus a name nobody has.
    _add_session_rows(school,
                      {"teacher": "Paula", "student_name": "JANE DOE", "turma": "", "session_type": "Nivelamento"},
                      {"teacher": "Paula", "student_name": "Ghost Kid (SPARK)", "turma": "SPARK",
                       "session_type": "Reforço"})
    chuck = _client("chuck@test.local", "chuckpass")
    admin = _client("admin@test.local", "testpass")
    page = admin.get("/extra-sessions").get_data(as_text=True)
    row = next(r for r in _sessions(school) if r["session_type"] == "Nivelamento")
    assert (row["student_name"], row["turma"], row["teacher"]) == ("Jane Doe (MASTER)", "MASTER", "Chuck")
    assert "Jane Doe" in _panel(chuck.get("/extra-sessions").get_data(as_text=True))  # now with her teacher
    ghost = page.split("Ghost Kid", 1)[1].split("</article>", 1)[0]
    assert "Aluno não encontrado no cadastro" in ghost
    assert page.count("Aluno não encontrado no cadastro") == 1
    assert any(r["student_name"] == "Ghost Kid (SPARK)" for r in _sessions(school))  # flagged, never deleted


def test_realign_fills_blank_fields_and_flags_ambiguous_names():
    from extra_sessions import move_open_sessions, realign_open_sessions
    jane = {"student_name": "Jane Doe", "turma": "MASTER", "teacher": "Chuck"}
    twin = {"student_name": "Jane Doe", "turma": "SPARK", "teacher": "Paula"}
    blank = {"student_name": "Jane Doe", "turma": "", "teacher": "Chuck", "realizado": ""}
    out, orphans = realign_open_sessions([blank], [jane])
    assert (out[0]["turma"], out[0]["teacher"], orphans) == ("MASTER", "Chuck", set())
    _, orphans = realign_open_sessions([blank], [jane, twin])  # two Janes: can't tell which
    assert orphans == {0}
    done = dict(blank, realizado="OK")
    _, orphans = realign_open_sessions([done, {"student_name": "Ghost", "realizado": ""}], [jane])
    assert orphans == {1}  # history is never flagged
    renamed = dict(jane, student_name="Jane Doe Smith")
    moved = move_open_sessions([blank], jane, renamed)
    assert (moved[0]["student_name"], moved[0]["turma"]) == ("Jane Doe Smith (MASTER)", "MASTER")


def test_orphan_label_stays_on_its_own_row(school):
    # A completed class with the same name/class/date/type as an orphan request must not be flagged.
    _add_session_rows(school,
                      {"teacher": "Paula", "student_name": "Ghost Kid (SPARK)", "turma": "SPARK",
                       "session_type": "Reforço", "date": "01/10/2026", "realizado": "OK",
                       "assuntos": "Done class"},
                      {"teacher": "Paula", "student_name": "Ghost Kid (SPARK)", "turma": "SPARK",
                       "session_type": "Reforço", "date": "01/10/2026"})
    page = _client("admin@test.local", "testpass").get("/extra-sessions").get_data(as_text=True)
    assert page.count("Aluno não encontrado no cadastro") == 1
    assert "Aluno não encontrado" not in page.split('id="concluidas"', 1)[1]


def test_teacher_get_does_not_drop_another_teachers_duplicate(school):
    chuck = _client("chuck@test.local", "chuckpass")
    paula = school["paula"]
    admin = _client("admin@test.local", "testpass")
    _flag_jane(chuck)
    row = _jane_reposicao(school)
    _add_session_rows(school, dict(row))
    jane_repos = [
        r for r in _sessions(school)
        if r["session_type"] == "Reposição" and r["turma"] == "MASTER"
    ]
    assert len(jane_repos) == 2
    paula.get("/extra-sessions")
    jane_repos = [
        r for r in _sessions(school)
        if r["session_type"] == "Reposição" and r["turma"] == "MASTER"
    ]
    assert len(jane_repos) == 2
    admin.get("/extra-sessions")
    jane_repos = [
        r for r in _sessions(school)
        if r["session_type"] == "Reposição" and r["turma"] == "MASTER"
    ]
    assert len(jane_repos) == 1


def test_duplicate_requests_merge_but_booked_or_reasoned_ones_stay():
    from extra_sessions import realign_open_sessions
    lais = {"student_name": "Lais Correa Alves", "turma": "CLOUD", "teacher": "Jaqueline"}
    current = {"student_name": "Lais Correa Alves (CLOUD)", "turma": "CLOUD", "teacher": "Jaqueline",
               "session_type": "Reposição", "realizado": ""}
    stale = dict(current, student_name="Lais Correa Alves (BEYOND)", turma="BEYOND", teacher="Chuck")
    out, orphans = realign_open_sessions([current, stale], [lais])
    assert len(out) == 1 and orphans == set()
    booked = dict(stale, date="20/10/2026", assigned_teacher="Chuck")
    out, _ = realign_open_sessions([current, booked], [lais])
    assert len(out) == 1 and out[0]["date"] == "20/10/2026"  # the booked one is kept
    reasoned = dict(stale, motivo="Faltou às aulas 3 e 4")
    out, _ = realign_open_sessions([current, reasoned], [lais])
    assert [r.get("motivo", "") for r in out] == ["Faltou às aulas 3 e 4"]
    other = dict(current, motivo="Outro motivo")
    out, _ = realign_open_sessions([reasoned, other], [lais])
    assert len(out) == 2  # two different reasons: both stay for the coordination


def test_cancelling_one_of_two_requests_keeps_the_review_mark(school):
    chuck = _client("chuck@test.local", "chuckpass")
    _flag_jane(chuck)
    row = _jane_reposicao(school)
    others = [r for r in _sessions(school) if r is not None and not (r["session_type"] == "Reposição"
                                                                      and r["turma"] == "MASTER")]
    (school["data"] / "extra_sessions.csv").write_text(",".join(EXTRA_SESSION_FIELDS) + "\n", encoding="utf-8")
    _add_session_rows(school, *others, dict(row, motivo="Repor a Unit 3"),
                      dict(row, motivo="Faltou às aulas 3 e 4"))  # two requests, each with its own reason
    page = chuck.get("/extra-sessions").get_data(as_text=True)
    assert _panel(page).count("Cancelar pedido") == 2
    action = re.search(r'action="(/extra-sessions/\d+/delete)"', _panel(page)).group(1)
    chuck.post(action, data=_ident(row))
    left = [r for r in _sessions(school) if r["session_type"] == "Reposição" and r["turma"] == "MASTER"]
    assert len(left) == 1
    assert '<option value="Reposição" selected' in chuck.get("/students/0/edit").get_data(as_text=True)


def test_duplicate_merge_never_loses_legacy_reasons_notes_or_contact():
    from extra_sessions import AUTO_AULA_EXTRA_MARKER, realign_open_sessions
    lais = {"student_name": "Lais Correa Alves", "turma": "CLOUD", "teacher": "Jaqueline"}
    auto = {"student_name": "Lais Correa Alves (CLOUD)", "turma": "CLOUD", "teacher": "Jaqueline",
            "session_type": "Reposição", "assuntos": "Reposição", "observacao": AUTO_AULA_EXTRA_MARKER,
            "realizado": ""}
    imported = dict(auto, assuntos="Reforço - Reposição até a lição 12", observacao="")
    out, _ = realign_open_sessions([auto, imported], [lais])  # the plain one is older
    assert [r["assuntos"] for r in out] == ["Reforço - Reposição até a lição 12"]
    noted = dict(auto, observacao="Mãe pediu horário de manhã")
    contacted = dict(auto, contatado="OK")
    out, _ = realign_open_sessions([auto, noted, contacted], [lais])
    assert len(out) == 2 and {r.get("observacao") for r in out} >= {"Mãe pediu horário de manhã"}
    assert any(r.get("contatado") == "OK" for r in out)
    same_reason = dict(auto, motivo="Repor Unit 3", observacao="")
    with_topics = dict(same_reason, assuntos="Verbos no passado")
    out, _ = realign_open_sessions([same_reason, with_topics], [lais])
    assert [r["assuntos"] for r in out] == ["Verbos no passado"]  # same reason, own topics: kept


def _freeze_today(monkeypatch):
    from datetime import date
    monkeypatch.setattr(web_app, "school_today", lambda: date(2026, 10, 23))


def test_schedule_refuses_a_date_in_a_semester_that_is_over(school, monkeypatch):
    _freeze_today(monkeypatch)
    admin = _client("admin@test.local", "testpass")
    _flag_jane(_client("chuck@test.local", "chuckpass"))
    _schedule(admin, date="2026-02-11")  # day and month swapped: 02/11 typed as 11/02
    assert _jane_reposicao(school)["date"] == ""
    page = admin.get("/extra-sessions").get_data(as_text=True)
    assert "A data 11/02/2026 é do 1º semestre 2026" in html_lib.unescape(page)
    assert _schedule(admin, date="2026-10-22").status_code == 302
    assert _jane_reposicao(school)["date"] == "22/10/2026"


def test_completed_class_dated_in_another_semester_says_where_it_went(school, monkeypatch):
    # Booked before the date check existed, as Daniel Breder's class on the live site.
    _freeze_today(monkeypatch)
    _add_session_rows(school, {"teacher": "Chuck", "student_name": "Jane Doe (MASTER)", "turma": "MASTER",
                               "session_type": "Aula extra", "assigned_teacher": "Chuck",
                               "date": "11/02/2026", "horario": "17:00", "marcado": "OK"})
    chuck = _client("chuck@test.local", "chuckpass")
    row = next(r for r in _sessions(school) if r["session_type"] == "Aula extra")
    page = chuck.get("/extra-sessions").get_data(as_text=True)
    assert "11/02/2026" in page  # an open class shows in every semester
    links = sorted(set(int(i) for i in re.findall(r'/extra-sessions/(\d+)/outcome', page)))
    locations = []
    for i in links:
        resp = chuck.post(f"/extra-sessions/{i}/outcome", data={**_ident(row), "result": "OK", "assuntos": "Revisão"})
        locations.append(resp.headers.get("Location", ""))
    assert next(r for r in _sessions(school) if r["session_type"] == "Aula extra")["realizado"] == "OK"
    assert any(loc.endswith("#concluidas") for loc in locations)
    page = html_lib.unescape(chuck.get("/extra-sessions").get_data(as_text=True))
    assert "registrada como realizada" in page
    # Chuck is a teacher: dates belong to the coordination, so he is told to ask them.
    assert "o dia e o mês parecem trocados" in page and "Avise a coordenação" in page
    # A likely day/month swap stays on the semester on screen, under the month on screen
    # (so it is not filtered away), with steps for the teacher.
    concluidas = page.split('data-stage="concluidas"', 1)[1]
    assert "Revisão" in concluidas
    assert 'data-month="2026-09"' in concluidas
    assert "Confira a data desta aula" in concluidas and "talvez a aula tenha sido em 02/11/2026" in concluidas
    assert "Só a coordenação muda datas" in concluidas
    # The coordination gets the steps, with a link to the edit form that shows the hint too.
    admin = _client("admin@test.local", "testpass")
    admin_done = html_lib.unescape(admin.get("/extra-sessions").get_data(as_text=True)).split('data-stage="concluidas"', 1)[1]
    assert "dia/mês/ano" in admin_done and "Só a coordenação muda datas" not in admin_done
    edit_idx = int(re.search(r'/extra-sessions/(\d+)/edit">Editar</a>\.</li>', admin_done).group(1))
    edit = html_lib.unescape(admin.get(f"/extra-sessions/{edit_idx}/edit").get_data(as_text=True))
    assert "Confira a data." in edit and "(seria 02/11/2026)" in edit
    teacher_edit = html_lib.unescape(chuck.get(f"/extra-sessions/{edit_idx}/edit").get_data(as_text=True))
    assert "parecem trocados. Avise a coordenação" in teacher_edit
    # That semester has no lessons here, but the class is still reachable to fix its date.
    s1 = chuck.get("/extra-sessions?semester=2026-S1").get_data(as_text=True)
    assert 'value="2026-S1"' in s1 and "Revisão" in s1


def test_edit_refuses_moving_a_class_into_a_past_semester(school, monkeypatch):
    _freeze_today(monkeypatch)
    admin = _client("admin@test.local", "testpass")
    _flag_jane(_client("chuck@test.local", "chuckpass"))
    _schedule(admin, date="2026-10-22")
    row = _jane_reposicao(school)
    page = admin.get("/extra-sessions").get_data(as_text=True)
    form = {**_ident(row), "student_name": row["student_name"], "turma": "MASTER", "teacher": "Chuck",
            "assigned_teacher": "Paula", "session_type": "Reposição"}
    for i in sorted(set(int(i) for i in re.findall(r'/extra-sessions/(\d+)/edit', page))):
        resp = admin.post(f"/extra-sessions/{i}/edit", data={**form, "date_picker": "11/02/2026"})
        if resp.status_code == 400:
            body = html_lib.unescape(resp.get_data(as_text=True))
            assert "é do 1º semestre 2026, que já terminou" in body
            # The form still points at the stored row, so fixing the date and saving works.
            assert 'name="orig_date" value="22/10/2026"' in body
            ok = admin.post(f"/extra-sessions/{i}/edit", data={**form, "date_picker": "21/10/2026"})
            assert ok.status_code == 302
            break
    else:
        raise AssertionError("past-semester date was not refused")
    assert _jane_reposicao(school)["date"] == "21/10/2026"


def test_real_classes_from_past_semesters_stay_in_their_own_semester(school, monkeypatch):
    # Only a likely day/month swap is pulled into the semester on screen.
    _freeze_today(monkeypatch)
    base = {"teacher": "Chuck", "student_name": "Jane Doe (MASTER)", "turma": "MASTER",
            "assigned_teacher": "Chuck", "marcado": "OK", "realizado": "OK"}
    _add_session_rows(school,
                      {**base, "session_type": "Reforço", "date": "15/03/2026", "assuntos": "Março real"},
                      {**base, "session_type": "Reforço", "date": "05/03/2026", "assuntos": "Swap fica no S1"},
                      {**base, "session_type": "Reforço", "date": "10/02/2026", "assuntos": "Talvez outubro"})
    chuck = _client("chuck@test.local", "chuckpass")
    s2 = chuck.get("/extra-sessions?semester=2026-S2").get_data(as_text=True)
    concluidas = s2.split('data-stage="concluidas"', 1)[1]
    assert "Março real" not in concluidas and "Swap fica no S1" not in concluidas
    assert "Talvez outubro" in concluidas
    s1 = chuck.get("/extra-sessions?semester=2026-S1").get_data(as_text=True)
    assert "Março real" in s1 and "Swap fica no S1" in s1
    assert "Confira a data desta aula" not in s1.split('data-stage="concluidas"', 1)[1]


def test_swapped_date_helper():
    assert web_app._swapped_day_month("11/02/2026") == "02/11/2026"
    assert web_app._swapped_day_month("15/03/2026") == ""  # 15 cannot be a month
    assert web_app._swapped_day_month("05/05/2026") == ""  # same either way
    done = {"realizado": "OK", "date": "11/02/2026"}
    assert web_app.likely_swapped_date(done, "2026-S2") == "02/11/2026"
    assert web_app.likely_swapped_date(done, "2026-S1") == ""  # already in its own semester
    assert web_app.likely_swapped_date({**done, "realizado": ""}, "2026-S2") == ""  # open classes show anyway
    assert web_app.likely_swapped_date({"realizado": "OK", "date": "02/11/2026"}, "2027-S1") == ""  # later, not earlier


def test_semester_holding_only_a_swapped_class_is_selectable(school, monkeypatch):
    # 11/02/2025 swapped is 02/11/2025: 2025-S2 has no lessons, yet the class must be reachable there.
    _freeze_today(monkeypatch)
    _add_session_rows(school, {"teacher": "Chuck", "student_name": "Jane Doe (MASTER)", "turma": "MASTER",
                               "session_type": "Reforço", "assigned_teacher": "Chuck", "marcado": "OK",
                               "realizado": "OK", "date": "11/02/2025", "assuntos": "Aula de 2025"})
    admin = _client("admin@test.local", "testpass")
    page = admin.get("/extra-sessions?semester=2025-S2").get_data(as_text=True)
    assert 'value="2025-S2"' in page
    assert "Aula de 2025" in page.split('data-stage="concluidas"', 1)[1]


def test_teacher_completing_a_class_from_another_semester_is_told_to_ask_the_coordination(school, monkeypatch):
    _freeze_today(monkeypatch)
    _add_session_rows(school, {"teacher": "Chuck", "student_name": "Jane Doe (MASTER)", "turma": "MASTER",
                               "session_type": "Aula extra", "assigned_teacher": "Chuck",
                               "date": "15/03/2026", "horario": "17:00", "marcado": "OK"})
    chuck = _client("chuck@test.local", "chuckpass")
    row = next(r for r in _sessions(school) if r["session_type"] == "Aula extra")
    page = chuck.get("/extra-sessions").get_data(as_text=True)
    for i in sorted(set(int(i) for i in re.findall(r'/extra-sessions/(\d+)/outcome', page))):
        chuck.post(f"/extra-sessions/{i}/outcome", data={**_ident(row), "result": "OK"})
    page = html_lib.unescape(chuck.get("/extra-sessions").get_data(as_text=True))
    assert "aparece em Concluídas do 1º semestre 2026" in page
    assert "avise a coordenação o dia em que a aula aconteceu" in page and "corrija em Editar" not in page


def _freeze_both(monkeypatch, day):
    import extra_sessions
    monkeypatch.setattr(web_app, "school_today", lambda: day)
    monkeypatch.setattr(extra_sessions, "school_today", lambda: day)


def test_requests_keep_the_day_they_came_in_and_list_newest_first(school, monkeypatch):
    from datetime import date
    chuck = _client("chuck@test.local", "chuckpass")
    _freeze_both(monkeypatch, date(2026, 10, 1))
    _flag_jane(chuck, value="")
    _flag_jane(chuck)  # auto request from the review flag
    assert _jane_reposicao(school)["requested_at"] == "01/10/2026"
    _freeze_both(monkeypatch, date(2026, 10, 20))
    chuck.post("/extra-sessions/new", data={"student_pick": "MASTER|Jane Doe", "session_type": "Nivelamento"})
    [nivel] = [r for r in _sessions(school) if r["session_type"] == "Nivelamento"]
    assert nivel["requested_at"] == "20/10/2026"

    panel = _panel(chuck.get("/extra-sessions").get_data(as_text=True))
    assert "Pedido em 20/10/2026 · hoje" in panel and "Pedido em 01/10/2026 · há 19 dias" in panel
    assert panel.index("Pedido em 20/10/2026") < panel.index("Pedido em 01/10/2026")  # newest first

    # Editing the request keeps the day it came in.
    row = _jane_reposicao(school)
    idx, _ = _awaiting(chuck.get("/extra-sessions").get_data(as_text=True))
    chuck.post(f"/extra-sessions/{idx}/edit", data={**_ident(row), "student_name": row["student_name"],
                                                     "turma": "MASTER", "session_type": "Reposição",
                                                     "motivo": "Faltou à aula 5", "observacao": ""})
    assert _jane_reposicao(school)["requested_at"] == "01/10/2026"


def test_requests_from_before_the_date_was_kept_say_so_and_go_last():
    from extra_sessions import request_age_days, requested_sort_key
    from datetime import date
    today = date(2026, 12, 29)
    old, newer, dated = {"requested_at": ""}, {}, {"requested_at": "28/12/2026"}
    assert request_age_days(old, today) is None and request_age_days(dated, today) == 1
    order = sorted([(0, old), (1, dated), (2, newer)], key=requested_sort_key, reverse=True)
    assert [i for i, _ in order] == [1, 2, 0]  # dated first, then undated by the order they were added


def test_overdue_class_shows_how_many_days_it_is_late(school, monkeypatch):
    from datetime import date
    from extra_sessions import overdue_days
    assert overdue_days({"date": "03/11/2026", "realizado": ""}, date(2026, 12, 29)) == 56
    assert overdue_days({"date": "30/12/2026", "realizado": ""}, date(2026, 12, 29)) == 0
    assert overdue_days({"date": "03/11/2026", "realizado": "OK"}, date(2026, 12, 29)) == 0

    _freeze_both(monkeypatch, date(2026, 10, 23))
    admin = _client("admin@test.local", "testpass")
    _flag_jane(_client("chuck@test.local", "chuckpass"))
    _schedule(admin, date="2026-10-20")
    page = admin.get("/extra-sessions").get_data(as_text=True)
    assert 'data-overdue-days="3"' in page and "atrasada há 3 dias" in page
    assert "a mais antiga há" in admin.get("/").get_data(as_text=True)
