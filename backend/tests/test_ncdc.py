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
    assert "Competency:" not in grid  # under the table, as the school writes it
    assert "Competency: The learner should be able to investigate the relation" in text
    assert "References: Lower Secondary Curriculum (LSC) Physics Syllabus" in text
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


SCHEME_TOPIC = {"periods": 12, "weeks": 1,
                "outcomes": ["Explain pressure in solids and liquids (u, s)", "apply pressure to everyday devices (u, gs)"],
                "resources": ["Chalkboard illustrations", "charts showing a hydraulic press"],
                "methods": ["Group work will be used to develop team work as learners discuss pressure."]}


def test_scheme_of_work_follows_the_school_template(client):
    seed_curriculum()
    h = login(client, "tea")
    client.fake.json_reply = {"subject": "x", "class_name": "x", "term": "x", "topics": [
        {"topic": "Pressure in Solids and Fluids", **SCHEME_TOPIC},
        {"topic": "Reflection of Light by Curved Surfaces", **SCHEME_TOPIC, "weeks": 2, "periods": 20}]}
    f = make(client, h, template="scheme_of_work", format="docx",
             prompt="S.2 physics term 2 2026, from week 3, my name is Okello John")[-1]["file"]
    items = client.fake.last_schema["properties"]["topics"]
    assert items["minItems"] == items["maxItems"] == 2
    assert items["items"]["properties"]["topic"]["enum"] == ["Pressure in Solids and Fluids", "Reflection of Light by Curved Surfaces"]
    tables, text = docx_text(client.get(f["download"], headers=h).content)
    # The subject, term and year above one table, a row per topic, as in the school's chemistry scheme.
    assert "Name of teacher: Okello John" in text and "Class: S.2" in text
    assert "Subject: PHYSICS" in text and "Term: TWO" in text and "YEAR: 2026" in text
    assert tables[0] == ["WEEK", "PERIOD", "TOPIC", "COMPETENCY", "LEARNING OUTCOMES", "RESOURCES", "METHODOLOGY",
                         "REFERENCES", "Remarks"]
    first, second = tables[1], tables[2]
    # Week 3 of term 2 2026 (term begins Monday 18 May): 1 to 5 June.
    assert first[0].split("\n") == ["Week 3", "6/1/2026", "TO", "6/5/2026"] and first[1] == "12"
    assert first[2] == "Pressure in Solids and Fluids" and first[3].startswith("The learner should be able to explain pressure")
    assert first[4].startswith("The learner should be able to;\n- explain pressure") and "- apply pressure" in first[4]
    assert first[5].startswith("-Chalkboard illustrations") and first[6].startswith("Learner centered method")
    assert "• Group work will be used" in first[6] and "NCDC Learners' book" in first[7] and first[8] == ""
    assert second[0].startswith("Weeks 4 - 5")  # the next topic takes two weeks
    # The PDF prints across a landscape page.
    pdf = make(client, h, template="scheme_of_work", format="pdf", prompt="S.2 physics term 2")[-1]["file"]
    import fitz

    doc = fitz.open(stream=client.get(pdf["download"], headers=h).content, filetype="pdf")
    assert doc[0].rect.width > doc[0].rect.height and "LEARNING OUTCOMES" in doc[0].get_text()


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

    scheme = {"subject": "x", "class_name": "x", "term": "x", "topics": [
        {"topic": "Pressure in Solids and Fluids", **SCHEME_TOPIC}, {"topic": "Reflection of Light by Curved Surfaces", **SCHEME_TOPIC}]}
    pieces = asyncio.run(collect("scheme_of_work", scheme, "S.2 physics term 2"))
    # The heading at once, then each topic (each of its learning outcomes) as it is written.
    assert pieces[0].startswith("# ") and len(pieces) >= 3 and all(isinstance(p, str) for p in pieces)
    assert "| Pressure in Solids and Fluids |" in "".join(pieces[1:3]) and "| Reflection of Light by Curved Surfaces |" not in pieces[1]
    with dbmod.new_session() as s:
        assert "".join(pieces) == ncdc.scheme_md(scheme, ncdc.scheme_context(s, s.query(__import__("app.models", fromlist=["User"]).User).filter_by(username="tea").one(), "S.2 physics term 2")[1])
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


def test_misspelt_requests_and_roman_classes():
    """'scheem of work for ict si term one' is a scheme request for S.1 ICT, Term 1."""
    from app.ai import ncdc
    r = ncdc.read_request("create for me scheem of work for ict si term one according ncdc")
    assert ncdc.wants("create for me scheem of work for ict si term one according ncdc") == "scheme_of_work"
    assert (r.subject, r.class_level, r.term) == ("ICT", "S.1", "Term 1")
    assert ncdc.wants("write a lession plan for physics s.3") == "lesson_plan"
    assert ncdc.read_request("lesson plan S.IV biology").class_level == "S.4"
    assert ncdc.read_request("scheme of work senior two maths").class_level == "S.2"
    assert ncdc.wants("what is a scheme of work?") is None


def test_spelling_fix_reads_school_words():
    """Misspelt school words are read as meant; real words, maths and unknown names stay as typed."""
    import random
    from app import db as dbmod
    from app.ai import spelling
    with dbmod.new_session() as s:
        assert spelling.fix(s, "create for me scheem of work for ict") == "create for me scheme of work for ict"
        assert spelling.fix(s, "who teachs phyiscs") == "who teaches physics"
        assert spelling.fix(s, "who is the burser") == "who is the bursar"
        assert spelling.fix(s, "explain photosynthsis") == "explain photosynthesis"
        for same in ("solve 2x + 3 = 7", "who is Nakato Sarah", "I want to learn about cells"):
            assert spelling.fix(s, same) == same
    rng = random.Random(1)
    bad = spelling.typo("Who teaches physics at the school?", rng)
    assert bad != "Who teaches physics at the school?" and len(bad.split()) == 6


def test_follow_up_after_a_plan_makes_another_with_the_given_name(client):
    seed_curriculum()
    h = login(client, "tea")
    client.fake.json_reply = LESSON
    conv = client.post("/api/conversations", headers=h).json()
    events(client.post(f"/api/conversations/{conv['id']}/messages", headers=h,
                       json={"content": "generate for me a lesson plan for physics s.2"}))
    ev = events(client.post(f"/api/conversations/{conv['id']}/messages", headers=h,
                            json={"content": "generate for phsics s.2 , my name is Namara rauben"}))
    answer = next(e for e in ev if e["type"] == "done") and "".join(e["text"] for e in ev if e["type"] == "delta")
    assert "LESSON PLAN" in answer and "| Teacher: | Namara Rauben |" in answer
    # A real question after a plan is still a question.
    assert ncdc.follow_up("what is a competency?", answer) is None
    assert ncdc.follow_up("generate for physics s.2", "The answer is 5.") is None


def test_bare_generate_for_a_class_is_a_lesson_plan_with_the_given_name(client):
    seed_curriculum()
    h = login(client, "tea")
    client.fake.json_reply = LESSON
    conv = client.post("/api/conversations", headers=h).json()  # a new chat: nothing before it
    ev = events(client.post(f"/api/conversations/{conv['id']}/messages", headers=h,
                            json={"content": "generate for phsics s.2 , my name is Namara rauben"}))
    answer = "".join(e["text"] for e in ev if e["type"] == "delta")
    assert "LESSON PLAN" in answer and "| Teacher: | Namara Rauben |" in answer
    assert ncdc.wants("generate questions for physics s.2") is None
    from app.ai import staff_answers
    with dbmod.new_session() as db:
        assert staff_answers.answer(db, "hello, my name is Kinobe Umar") is None


def _say(client, h, conv, text):
    ev = events(client.post(f"/api/conversations/{conv['id']}/messages", headers=h, json={"content": text}))
    return "".join(e["text"] for e in ev if e["type"] == "delta")


def test_teacher_changes_the_scheme_columns_in_chat(client):
    seed_curriculum()
    h = login(client, "tea")
    client.fake.json_reply = {"subject": "x", "class_name": "x", "term": "x", "topics": [
        {"topic": "Pressure in Solids and Fluids", **SCHEME_TOPIC}]}
    conv = client.post("/api/conversations", headers=h).json()
    assert "| LEARNING OUTCOMES |" in _say(client, h, conv, "scheme of work for S.2 physics term 2")
    # Remove one column, add one the AI fills and one left blank, set the methods: the scheme is written again.
    client.fake.json_reply = {"subject": "x", "class_name": "x", "term": "x", "topics": [{"topic": "Pressure in Solids and Fluids",
        **SCHEME_TOPIC, "extra_1": "Quiz on pressure"}]}
    answer = _say(client, h, conv, "remove the remarks column")
    assert "Saved for your schemes of work" in answer and "| Remarks |" not in answer and "SCHEME OF WORK" in answer
    answer = _say(client, h, conv, "add a column for assessment")
    assert "| ASSESSMENT |" in answer.upper() and "Quiz on pressure" in answer
    props = client.fake.last_schema["properties"]["topics"]["items"]["properties"]
    assert "extra_1" in props
    answer = _say(client, h, conv, "methodology: discussion, group work")
    assert "• Discussion<br>• Group work" in answer and "• Group work will be used" not in answer
    # Kept for the next scheme, in a new chat, and in the Word download.
    conv2 = client.post("/api/conversations", headers=h).json()
    answer = _say(client, h, conv2, "scheme of work for S.2 physics term 2")
    assert "| Remarks |" not in answer and "Quiz on pressure" in answer
    f = make(client, h, template="scheme_of_work", format="docx", prompt="S.2 physics term 2")[-1]["file"]
    tables, _ = docx_text(client.get(f["download"], headers=h).content)
    assert "Remarks" not in tables[0] and any("ASSESSMENT" in c.upper() for c in tables[0])
    # Back to the school's layout.
    assert "school's layout" in _say(client, h, conv2, "reset the scheme of work layout")
    assert "| Remarks |" in _say(client, h, conv2, "scheme of work for S.2 physics term 2")


def test_teacher_changes_lesson_plan_sections_and_questions_are_left_alone(client):
    seed_curriculum()
    h = login(client, "tea")
    client.fake.json_reply = {**LESSON, "extra_1": "Learners copy the diagram of a see-saw."}
    conv = client.post("/api/conversations", headers=h).json()
    assert "**Value(s):**" in _say(client, h, conv, "lesson plan for S.2 physics on stability")
    answer = _say(client, h, conv, "remove the values section")
    assert "LESSON PLAN" in answer and "**Value(s):**" not in answer
    answer = _say(client, h, conv, "add a section for homework")
    assert "**Homework:** Learners copy the diagram" in answer
    # A question about methods is not a layout change.
    client.fake.reply = "Group work suits practical lessons."
    assert "Saved" not in _say(client, h, conv, "what methods are best for physics?")


def test_a_change_that_matches_nothing_says_so(client):
    seed_curriculum()
    h = login(client, "tea")
    client.fake.json_reply = {"subject": "x", "class_name": "x", "term": "x", "topics": [
        {"topic": "Pressure in Solids and Fluids", **SCHEME_TOPIC}]}
    conv = client.post("/api/conversations", headers=h).json()
    _say(client, h, conv, "scheme of work for S.2 physics term 2")
    client.fake.reply = "Saved for your schemes of work: removed VALUES."  # what a model might make up
    answer = _say(client, h, conv, "remove the values column")
    assert answer.startswith("Nothing changed") and "Remarks" in answer


def test_asking_for_more_topics_in_a_term(client):
    seed_curriculum()
    h = login(client, "tea")
    one = {"subject": "x", "class_name": "x", "term": "x", "topics": [{"topic": "Turning Effects of Forces, Centre of Gravity and Stability", **SCHEME_TOPIC}]}
    client.fake.json_reply = one
    conv = client.post("/api/conversations", headers=h).json()
    assert "Turning Effects" in _say(client, h, conv, "scheme of work for S.2 physics term 1")
    # Term 1 has one topic: the next ones in the curriculum come first, then the model adds the rest.
    client.fake.json_reply = {"subject": "x", "class_name": "x", "term": "x", "topics": [
        {"topic": "Turning Effects of Forces, Centre of Gravity and Stability", **SCHEME_TOPIC},
        {"topic": "Pressure in Solids and Fluids", **SCHEME_TOPIC},
        {"topic": "Reflection of Light by Curved Surfaces", **SCHEME_TOPIC},
        {"topic": "Simple Machines", "competency": "use simple machines to make work easier", **SCHEME_TOPIC}]}
    answer = _say(client, h, conv, "now i want to have like 4 topics in one term")
    items = client.fake.last_schema["properties"]["topics"]
    assert items["minItems"] == items["maxItems"] == 4
    prompt = client.fake.last_prompt[0].content
    assert "PRESSURE" in prompt.upper() and "REFLECTION" in prompt.upper() and "1 more" in prompt
    assert "**Term:** ONE" in answer and "Simple Machines" in answer and "website" not in answer


def test_scheme_year_and_term_dates():
    t = ("Week 1 2/9/2026 TO 2/13/202 these are wrong start from term one and it usually startes in early feb and "
         "change to 2027. scheme of work for s.2 physics term one 2026")
    assert ncdc.scheme_year(t) == 2027  # the year asked for, not the one inside a pasted date
    assert str(ncdc.term_start(t, 2027, "Term 1")) == "2027-02-08"  # the same week as 2026's Term I
    assert str(ncdc.term_start("term starts on 3rd February", 2027, "Term 1")) == "2027-02-01"  # its Monday
    assert ncdc._week_cell(3, 1, ncdc.term_start("", 2026, "Term 1")) == "*Week 3*<br>2/23/2026<br>TO<br>2/27/2026"


def test_layout_and_plan_changes_from_the_real_chat(client):
    seed_curriculum()
    h = login(client, "tea")
    client.fake.json_reply = {"subject": "x", "class_name": "x", "term": "x", "topics": [
        {"topic": "Pressure in Solids and Fluids", **SCHEME_TOPIC}]}
    conv = client.post("/api/conversations", headers=h).json()
    _say(client, h, conv, "scheme of work for S.2 physics term 2")
    # A heading pasted over three lines is one column, left blank for the teacher.
    answer = _say(client, h, conv, "now add another column called EVIDENCE OF\nACHIEVEMENT\nThe learner is able to:")
    assert "| EVIDENCE OF ACHIEVEMENT (The learner is able to:) |" in answer
    answer = _say(client, h, conv, "well add it after methodology")
    assert "| METHODOLOGY | EVIDENCE OF ACHIEVEMENT (The learner is able to:) | REFERENCES |" in answer
    # A change to the year is a change to the plan, and keeps the class and subject asked for at the start.
    answer = _say(client, h, conv, "ok now change year to 2028")
    assert "**YEAR:** 2028" in answer and "**Subject:** PHYSICS" in answer and "**Class:** S.2" in answer
    answer = _say(client, h, conv, "i mean this Week 1 2/8/2027 TO 2/12/2027")
    assert "**Subject:** PHYSICS" in answer and "**Class:** S.2" in answer
