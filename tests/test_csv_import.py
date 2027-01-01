from pathlib import Path

from csv_import import (
    apply_attendance_to_students,
    convert_teacher_folder,
    merge_lessons,
    month_sort_key_from_filename,
    normalize_student_row,
    parse_attendance_control_csv,
    parse_lesson_plan_csv,
    parse_students_csv,
    parse_teacher_student_report_csv,
    parse_upload_csv,
    student_name_matches,
    turma_from_filename,
    write_lessons_csv,
)

SAMPLE_PLAN = """\
,,,,,,
,"SPARK - KIDS 1 (Segunda e quarta, 8:00-9:30)",,,,,PRAZO: Semanal - Segunda-feira
,,DATA,LIÇÃO + CONTEÚDO,ATIVIDADE EXTRA,HABILIDADES,
,1,09/02/2026,,,,
,5,02/03/2026,Class 0,Introductions / Class rules,,
,6,04/03/2026,Lesson 1,Family names,Inteligencia Emocional,
,27,,,,,
"""


def test_parse_lesson_plan_csv_spark():
    rows, errors = parse_lesson_plan_csv(SAMPLE_PLAN)
    assert not errors
    assert len(rows) == 3
    assert rows[0]['turma'] == 'SPARK'
    assert rows[0]['aula_num'] == '1'
    assert rows[1]['licao_conteudo'] == 'Class 0'
    assert rows[2]['habilidades'] == 'Inteligência emocional'


def test_parse_students_csv_compiler_format():
    text = Path(__file__).resolve().parents[1].joinpath('data/templates/students_template.csv').read_text(
        encoding='utf-8-sig',
    )
    rows, errors = parse_students_csv(text)
    assert not errors
    assert len(rows) == 1
    assert rows[0]['student_name'] == 'Jane Doe'


def test_merge_lessons_replaces_one_turma():
    existing = [
        {'turma': 'MASTER', 'aula_num': '1', 'date': '01/01', 'licao_conteudo': 'A', 'atividade_extra': '', 'habilidades': ''},
        {'turma': 'SPARK', 'aula_num': '1', 'date': '01/01', 'licao_conteudo': 'Old', 'atividade_extra': '', 'habilidades': ''},
    ]
    updated = [
        {'turma': 'SPARK', 'aula_num': '1', 'date': '02/02', 'licao_conteudo': 'New', 'atividade_extra': '', 'habilidades': ''},
    ]
    merged = merge_lessons(existing, updated, turma='SPARK')
    assert len(merged) == 2
    assert merged[0]['turma'] == 'MASTER'
    assert merged[1]['licao_conteudo'] == 'New'


def test_write_lessons_csv_roundtrip(tmp_path):
    rows = [{
        'turma': 'SPARK',
        'aula_num': '1',
        'date': '09/02/2026',
        'licao_conteudo': 'Lesson 1',
        'atividade_extra': 'Extra',
        'habilidades': 'Speaking',
    }]
    path = tmp_path / 'lessons.csv'
    write_lessons_csv(path, rows)
    text = path.read_text(encoding='utf-8')
    assert 'SPARK,1,09/02/2026,Lesson 1,Extra,Speaking' in text


SAMPLE_TEACHER_REPORT = """\
,,,,,,,,,,,,,
,Amanda - COMET,,,,,,,,,,,,
,Alunos,Participação,Foco,Comportamento,Speaking,Listening,Writing,Reading,Aula extra,Materias,Atrasos,Faltas,Observação
,Bernardo Souza Barbosa,4,4,5,3,4,4,4,,,,,
,Lais Machado Castro Neves,2,3,5,1,1,1,1,Reforço,,,,"A aluna nao traz o material"
,Nº de alunos: 2,,,,,,,,,,,,
"""


def test_parse_teacher_student_report_csv():
    rows, errors = parse_teacher_student_report_csv(
        SAMPLE_TEACHER_REPORT,
        'Amanda',
        'Amanda - Abril-COMET.csv',
    )
    assert not errors
    assert len(rows) == 2
    assert rows[0]['teacher'] == 'Amanda'
    assert rows[0]['turma'] == 'COMET'
    assert rows[1]['aula_extra'] == 'Reforço'
    assert rows[1]['faltas'] == '0'


def test_turma_from_filename_ignores_teacher_and_month():
    assert turma_from_filename('Bárbara - Março - Rise.csv', 'Barbara') == 'RISE'
    assert month_sort_key_from_filename('Jaqueline - Maio - Impact.csv') == 5


def test_convert_teacher_folder(tmp_path):
    teacher_dir = tmp_path / 'Amanda'
    teacher_dir.mkdir()
    (teacher_dir / 'Amanda - Abril-COMET.csv').write_text(SAMPLE_TEACHER_REPORT, encoding='utf-8')
    (teacher_dir / 'Amanda - Planejamento de aula - Comet.csv').write_text(
        """,,,,,,
,"COMET - KIDS 2 (Segunda e quarta, 8:00-9:30)",,,,,PRAZO: Semanal - Segunda-feira
,,DATA,LIÇÃO + CONTEÚDO,ATIVIDADE EXTRA,HABILIDADES,
,1,09/02/2026,Aula zero,Dinâmica,,
""",
        encoding='utf-8',
    )
    students, lessons, warnings = convert_teacher_folder(teacher_dir)
    assert not warnings
    assert len(students) == 2
    assert students[0]['horario'] == 'Segunda e quarta, 8:00-9:30'
    assert lessons[0]['turma'] == 'COMET'


SAMPLE_ATTENDANCE = """\
MAY,teens 01, MAY,,,,,,,,,,
Turma,teens 01,,,,,,,,,,,
Horário,14 as 15,5,7,12,15,19,21,26,28,30,31,OBSERVAÇÕES
Mentor,JAQUELINE,,,,,,,,,,,
,ALUNOS,,,,,,,,,,,
,ARTHUR BOA VENTURA,P,P,A,P,A,A,P,,,,
,MATEUS G. VIEIRA,P,A,P,P,P,P,P,,,,COLOCAR LIVRO EM DIA
"""


def test_student_name_matches():
    assert student_name_matches('ARTHUR BOA VENTURA', 'Arthur Boaventura Campos')
    assert student_name_matches('MATEUS G. VIEIRA', 'Mateus Guerson Juste Azevedo Vieira')


def test_parse_attendance_control_csv():
    lessons = [
        {'turma': 'IMPACT', 'aula_num': '22', 'date': '05/05/2026', 'licao_conteudo': '', 'atividade_extra': '', 'habilidades': ''},
        {'turma': 'IMPACT', 'aula_num': '26', 'date': '12/05/2026', 'licao_conteudo': '', 'atividade_extra': '', 'habilidades': ''},
        {'turma': 'IMPACT', 'aula_num': '28', 'date': '19/05/2026', 'licao_conteudo': '', 'atividade_extra': '', 'habilidades': ''},
    ]
    records, errors = parse_attendance_control_csv(
        SAMPLE_ATTENDANCE,
        'Jaqueline',
        'IMPACT',
        lessons,
        'Jaqueline - ATTENDANCE CONTROL.csv',
    )
    assert not errors
    arthur = next(r for r in records if 'ARTHUR BOA VENTURA' in r['attendance_name'])
    assert arthur['faltas'] == '3'
    assert arthur['missed_aulas'] == '26,28'


def test_apply_attendance_to_students():
    students = [{
        'teacher': 'Jaqueline',
        'turma': 'IMPACT',
        'student_name': 'Arthur Boaventura Campos',
        'faltas': '0',
        'missed_aulas': '',
        'observacao': 'existing',
    }]
    records = [{
        'teacher': 'Jaqueline',
        'turma': 'IMPACT',
        'attendance_name': 'ARTHUR BOA VENTURA',
        'faltas': '2',
        'missed_aulas': '26,28',
        'notes': 'late once',
    }]
    apply_attendance_to_students(students, records, [])
    assert students[0]['faltas'] == '2'
    assert students[0]['missed_aulas'] == '26,28'
    assert 'Attendance: late once' in students[0]['observacao']


def test_normalize_student_row_fills_gramatica():
    row = normalize_student_row({
        'teacher': 'Amanda',
        'turma': 'COMET',
        'student_name': 'Test',
        'speaking': '4',
        'writing': '2',
        'reading': '4',
        'listening': '4',
        'participacao': '4',
        'comportamento': '5',
    })
    assert row['gramatica'] == '4'
    assert row['trabalho_equipe'] == '5'
    assert row['student_name'] == 'Test'


def test_normalize_student_row_capitalizes_name():
    row = normalize_student_row({
        'teacher': 'Amanda',
        'turma': 'COMET',
        'student_name': 'maria da silva',
        'speaking': '4',
        'writing': '2',
        'reading': '4',
        'listening': '4',
        'participacao': '4',
        'comportamento': '5',
    })
    assert row['student_name'] == 'Maria da Silva'


def test_parse_upload_csv_amanda_grade_sheet():
    rows, note, errors = parse_upload_csv(
        'students',
        SAMPLE_TEACHER_REPORT,
        user={'teacher_name': 'Amanda'},
        source_filename='Amanda - Abril-COMET.csv',
    )
    assert not errors
    assert note
    assert rows[0]['teacher'] == 'Amanda'
    assert rows[0]['turma'] == 'COMET'
    assert rows[0]['gramatica']


def test_normalize_student_row_leaves_unscored_student_blank():
    row = normalize_student_row({
        'teacher': 'Chuck', 'turma': 'MASTER', 'student_name': 'nina costa',
    })
    for field in ('comportamento', 'gramatica', 'trabalho_equipe', 'organizacao',
                  'pontualidade', 'respeito_regras', 'speaking'):
        assert row[field] == '', field


def test_normalize_student_row_subscores_still_follow_comportamento():
    row = normalize_student_row({
        'teacher': 'Chuck', 'turma': 'MASTER', 'student_name': 'Jane', 'comportamento': '4',
    })
    assert row['organizacao'] == '4'
    assert row['respeito_regras'] == '4'


YEARLESS_PLAN = """\
,,,,,,
,"SPARK - KIDS 1 (Segunda e quarta, 8:00-9:30)",,,,,
,,DATA,LIÇÃO + CONTEÚDO,ATIVIDADE EXTRA,HABILIDADES,
,30,15/12,Review,,,
,31,10/02,Lesson 1,,,
,32,12/03/2026,Lesson 2,,,
"""


def test_upload_saves_yearless_lesson_dates_with_the_nearest_year(monkeypatch):
    from datetime import date
    import form_ui

    monkeypatch.setattr(form_ui, 'today', lambda: date(2027, 1, 5))
    rows, _note, errors = parse_upload_csv('lessons', YEARLESS_PLAN, source_filename='plano.csv')
    assert not errors
    assert [row['date'] for row in rows] == ['15/12/2026', '10/02/2027', '12/03/2026']

    text = 'turma,aula_num,date,licao_conteudo,atividade_extra,habilidades\nSPARK,1,5/3,L1,,\nSPARK,2,sem data,L2,,\n'
    rows, _note, errors = parse_upload_csv('lessons', text)
    assert not errors
    assert rows[0]['date'] == '05/03/2027'
    assert rows[1]['date'] == 'sem data'  # not a date: left for the upload check
