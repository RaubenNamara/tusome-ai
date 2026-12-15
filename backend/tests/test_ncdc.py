"""NCDC lesson plans and schemes of work: staff only, the school's NCDC layout,
theme/topic/competency taken from the curriculum."""

import io

from test_api import client, events, login  # noqa: F401  (fixture)

from app import db as dbmod
from app.ai import ncdc
from app.models import CurriculumTopic

LESSON = {
    "subject": "Physics", "class_name": "S.2N", "term": "Term 2", "week": "8", "date": "3rd March 2026",
    "time": "7:30 - 8:50 AM", "duration_minutes": 80, "number_of_pupils": "Boys: 44, Girls: 38",
    "theme": "made up theme", "topic": "made up topic", "competency": "made up competency",
    "generic_skills": [{"skill": "Communication", "how": "Explaining stability clearly."},
                       {"skill": "Mathematical computation", "how": "Using the principle of moments."}],
    "values": [{"value": "Integrity", "how": "Accurate results."}],
    "cross_cutting_issue": [{"issue": "Life skills", "how": "Vehicle safety."}],
    "key_learning_outcomes": [{"outcome": "Lifelong learners", "how": "Who direct their own learning."},
                              {"outcome": "Self-assured individuals", "how": "Who manage practical tasks."}],
    "prerequisite_knowledge": "Balanced moments.", "learning_materials": "Laminas, plumb lines, pins.",
    "references": "Lower Secondary Curriculum Physics Syllabus.",
    "phases": [
        {"minutes": 10, "stage": "Greetings & Introduction", "teacher_activity": "Greets | reviews.", "learners_activity": "Respond."},
        {"minutes": 40, "stage": "Practical Investigation (Discovery)", "teacher_activity": "Tasks groups.", "learners_activity": "Investigate."},
        {"minutes": 40, "stage": "Conclusion & Recap", "teacher_activity": "Summarises.", "learners_activity": "Take notes."},
    ],
    "assessment": {"observation": "Watching groups.", "conversation": "Probing questions.", "product": "Reports."},
}


def seed_curriculum():
    with dbmod.new_session() as s:
        for term, theme, topic, comp in [
            ("Term 1", "MECHANICS AND PROPERTIES OF MATTER", "TURNING EFFECTS OF FORCES, CENTRE OF GRAVITY AND STABILITY",
             "investigate the relation between turning effect of forces and stability of bodies"),
            ("Term 2", "MECHANICS AND PROPERTIES OF MATTER", "PRESSURE IN SOLIDS AND FLUIDS",
             "explain pressure in solids and fluids and identify their applications in everyday life"),
            ("Term 2", "LIGHT", "REFLECTION OF LIGHT BY CURVED SURFACES", "understand how curved mirrors form images"),
        ]:
            s.add(CurriculumTopic(subject="PHY", class_level="S.2", term=term, theme=theme, topic=topic,
                                  competence=comp, source_ids="1"))
        s.commit()


def docx_text(data: bytes) -> tuple[list[list[str]], str]:
    from docx import Document

    d = Document(io.BytesIO(data))
    tables = [[c.text for c in row.cells] for t in d.tables for row in t.rows]
    return tables, "\n".join(p.text for p in d.paragraphs)


def make(c, h, **body):
    ev = events(c.post("/api/create", headers=h, json={"kind": "document", "format": "docx", **body}))
    assert ev[-1]["type"] == "file", ev[-1]
    return ev


def test_lesson_plan_follows_ncdc_layout_and_curriculum(client):
    seed_curriculum()
    h = login(client, "tea")
    client.fake.json_reply = LESSON
    ev = make(client, h, template="lesson_plan",
              prompt="Lesson plan for S.2N physics, week 8, 7:30 - 8:50 AM, Boys: 44, Girls: 38, on centre of gravity and stability")
    # The NCDC names are schema choices: the model cannot invent others.
    props = client.fake.last_schema["properties"]
    assert props["generic_skills"]["items"]["properties"]["skill"]["enum"] == ncdc.GENERIC_SKILLS
    assert props["key_learning_outcomes"]["items"]["properties"]["outcome"]["enum"] == ncdc.KEY_OUTCOMES
    assert "investigate the relation between turning effect" in client.fake.last_prompt[0].content
    f = ev[-1]["file"]
    tables, text = docx_text(client.get(f["download"], headers=h).content)
    grid = {row[0]: row[1] for row in tables[:6]} | {row[2]: row[3] for row in tables[:6]}
    assert grid["Teacher:"] == "Tea Person" and grid["Class:"] == "S.2N" and grid["Subject:"] == "Physics"
    assert grid["Week:"] == "8" and grid["Number of pupils:"] == "Boys: 44, Girls: 38"
    assert grid["Date:"] == "" and grid["Time:"] == "7:30 - 8:50 AM"  # not given: left for the teacher
    # Theme, topic and competency come from the curriculum, not the model.
    assert grid["Theme:"] == "Mechanics and Properties of Matter"
    assert grid["Topic:"] == "Turning Effects of Forces, Centre of Gravity and Stability"
    assert grid["Competency:"].startswith("The learner should be able to investigate the relation")
    for heading in ("Generic Skill(s)", "Value(s)", "Cross-cutting Issue(s)", "Key Learning Outcome(s)",
                    "Learning Phases and Activities", "Sample Assessment Strategy (Triangulation)"):
        assert heading in text
    assert "Teacher Self-Assessment:" in text and "Pre-Requisite Knowledge: Learners already have knowledge of: Balanced moments." in text
    phases = tables[6:]
    assert phases[0] == ["Time", ncdc.TEACHER_HEAD, ncdc.LEARNER_HEAD]
    assert sum(int(r[0].split()[0]) for r in phases[1:]) == 80
    assert phases[1][1] == "Greetings & Introduction: Greets / reviews."


def test_students_cannot_have_plans_made(client):
    hs = login(client, "stu")
    client.fake.json_reply = LESSON
    r = client.post("/api/create", headers=hs, json={"kind": "document", "format": "docx", "template": "free",
                                                       "prompt": "Write a lesson plan for S.2 physics on pressure"})
    assert r.status_code == 403 and "prepared by teachers" in r.json()["detail"]
    conv = client.post("/api/conversations", headers=hs).json()
    client.fake.last_prompt = None
    ev = events(client.post(f"/api/conversations/{conv['id']}/messages", headers=hs,
                            json={"content": "Please make me a scheme of work for S.3 chemistry"}))
    answer = "".join(e["text"] for e in ev if e["type"] == "delta")
    assert "Schemes of work are prepared by teachers" in answer and client.fake.last_prompt is None  # no model call
    # Asking what a lesson plan is, is an ordinary question.
    ev = events(client.post(f"/api/conversations/{conv['id']}/messages", headers=hs,
                            json={"content": "What is a lesson plan?"}))
    assert "prepared by teachers" not in "".join(e["text"] for e in ev if e["type"] == "delta")


def test_teacher_gets_ncdc_plan_in_chat(client):
    seed_curriculum()
    h = login(client, "tea")
    client.fake.json_reply = LESSON
    conv = client.post("/api/conversations", headers=h).json()
    ev = events(client.post(f"/api/conversations/{conv['id']}/messages", headers=h,
                            json={"content": "Prepare a lesson plan for S.2 physics on stability"}))
    answer = "".join(e["text"] for e in ev if e["type"] == "delta")
    assert "| Topic: | **Turning Effects of Forces, Centre of Gravity and Stability** |" in answer
    assert "## Learning Phases and Activities" in answer
    assert any(e["type"] == "status" and "NCDC" in e["text"] for e in ev)  # the chat is told what is happening
    assert len([e for e in ev if e["type"] == "delta"]) > 5  # written part by part, not all at once
    mid = next(e for e in ev if e["type"] == "done")["message_id"]
    r = client.post(f"/api/messages/{mid}/export", headers=h, json={"format": "pdf"})
    assert r.status_code == 200


def test_scheme_of_work_uses_curriculum_topics(client):
    seed_curriculum()
    h = login(client, "tea")
    row = {"sub_topic": "s", "learning_outcomes": "lo", "activities": "a", "skills_values": "sv",
           "materials": "m", "assessment": "as"}
    client.fake.json_reply = {"subject": "x", "class_name": "x", "term": "x", "rows": [
        {"topic": "Pressure in Solids and Fluids", **row}, {"topic": "Pressure in Solids and Fluids", **row},
        {"topic": "Reflection of Light by Curved Surfaces", **row}]}
    f = make(client, h, template="scheme_of_work", format="xlsx", prompt="S.2 physics term 2, 3 weeks")[-1]["file"]
    rows = client.fake.last_schema["properties"]["rows"]
    assert rows["minItems"] == rows["maxItems"] == 3
    assert rows["items"]["properties"]["topic"]["enum"] == ["Pressure in Solids and Fluids", "Reflection of Light by Curved Surfaces"]
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(client.get(f["download"], headers=h).content))
    details, plan = wb.worksheets
    assert details["A1"].value == "Subject:" and details["B1"].value == "Physics" and details["D2"].value == "Term 2"
    assert [c.value for c in plan[1]] == ncdc.SCHEME_COLUMNS
    assert plan["A4"].value == 3 and plan["B4"].value == "Light" and plan["E2"].value.startswith("explain pressure")
    assert "NCDC Lower Secondary Curriculum Physics Syllabus" in plan["K2"].value
    # A wide table prints on a landscape page.
    pdf = make(client, h, template="scheme_of_work", format="pdf", prompt="S.2 physics term 2, 3 weeks")[-1]["file"]
    import fitz

    page = fitz.open(stream=client.get(pdf["download"], headers=h).content, filetype="pdf")[0]
    assert page.rect.width > page.rect.height


def test_details_come_from_the_request():
    d = ncdc.details("S.5 physics, week 11, 29th July, 2026, 10:40 am to 1:10 pm, 150 minutes, 40 learners")
    assert d == {"week": "11", "date": "29th July, 2026", "time": "10:40 AM - 1:10 PM", "pupils": "40", "minutes": 150}
    d = ncdc.details("S.2N physics 10/07/2026, 2 periods, 44 boys and 38 girls")
    assert (d["date"], d["minutes"], d["pupils"], d["week"]) == ("10/07/2026", 80, "Boys: 44, Girls: 38", "")


def test_reading_requests():
    assert ncdc.wants("make a lesson plan for S.1 biology") == "lesson_plan"
    assert ncdc.wants("Generate schemes of work for term 2") == "scheme_of_work"
    assert ncdc.wants("lesson plan on photosynthesis") == "lesson_plan"
    assert ncdc.wants("What is a lesson plan?") is None
    r = ncdc.read_request("S.5 sub maths term three, 10 weeks")
    assert (r.subject_codes, r.class_level, r.term, r.weeks) == (("SUB-MTC", "SUM-MTC"), "S.5", "Term 3", 10)
    assert ncdc.read_request("Senior 2N Physics").class_name == "S.2N"
    assert ncdc.split_minutes([5, 30, 30, 15], 80) == [5, 30, 30, 15]
    out = ncdc.split_minutes([10, 10, 10], 150)
    assert sum(out) == 150 and all(m % 5 == 0 for m in out)
    assert ncdc.nice('MECHANICAL PROPERTIES OF MATERIALS; HOOKE"S LAW') == "Mechanical Properties of Materials; Hooke's Law"


def test_plan_is_written_part_by_part(client):
    import asyncio
    import json

    seed_curriculum()

    class Streamer:
        def __init__(self, reply):
            self.reply = reply

        async def stream_json(self, messages, schema, max_tokens=800, timeout=None):
            text = json.dumps(self.reply)
            for i in range(0, len(text), 5):
                yield text[i:i + 5]

    async def collect(what, reply, request):
        with dbmod.new_session() as s:
            from app.models import User

            me = s.query(User).filter_by(username="tea").one()
            return [p async for p in ncdc.make_stream(Streamer(reply), s, me, what, request)]

    row = {"sub_topic": "s", "learning_outcomes": "lo", "activities": "a", "skills_values": "sv", "materials": "m", "assessment": "as"}
    scheme = {"subject": "x", "class_name": "x", "term": "x", "rows": [{"topic": "Pressure in Solids and Fluids", **row}] * 3}
    pieces = asyncio.run(collect("scheme_of_work", scheme, "S.2 physics term 2, 3 weeks"))
    # The heading at once, then the details with week 1, then each further week as it is written.
    assert pieces[0].startswith("# ") and len(pieces) == 4 and all(isinstance(p, str) for p in pieces)
    assert pieces[2].strip().startswith("| 2 |") and pieces[3].strip().startswith("| 3 |")
    with dbmod.new_session() as s:
        assert "".join(pieces) == ncdc.scheme_md(scheme, ncdc.scheme_context(s, s.query(__import__("app.models", fromlist=["User"]).User).filter_by(username="tea").one(), "S.2 physics term 2, 3 weeks")[1])
    # Phase minutes that do not add up are shown as written, then the finished plan replaces them.
    lesson = {**LESSON, "phases": [{**ph, "minutes": 10} for ph in LESSON["phases"]]}
    pieces = asyncio.run(collect("lesson_plan", lesson, "S.2 physics lesson plan on stability, 80 minutes"))
    assert len([p for p in pieces if isinstance(p, str)]) > 5
    assert "| 10 min |" in "".join(p for p in pieces if isinstance(p, str))
    final = pieces[-1]["replace"]
    assert sum(int(m) for m in __import__("re").findall(r"\| (\d+) min \|", final)) == 80


def test_partial_json():
    assert ncdc.partial_json('{"a": "x", "rows": [{"b": 1}, {"b": 2') == {"a": "x", "rows": [{"b": 1}]}
    assert ncdc.partial_json('{"a": "x}{", "rows": [') is None
    assert ncdc.partial_json('{"rows": [{"b": "q\\"}"}]}') == {"rows": [{"b": 'q"}'}]}
