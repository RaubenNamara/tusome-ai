"""Questions about the school are answered from its public website's facts, for every role;
named learners and their writing are never imported; school subjects are left alone."""

from test_api import client, events, login  # noqa: F401  (fixture)

from app import db as dbmod
from app.ai import school_info

FEED = [
    {"kind": "staff", "title": "Kinobe Umar", "text": "Physics (Head of Department)", "url": "/staff"},
    {"kind": "board", "title": "Rtn. Geofrey kulubya", "text": "Current Chairman, Board of Governors", "url": "/board-members"},
    {"kind": "achiever", "title": "SOME LEARNER", "text": "UACE 2025. 20 POINTS", "url": "/academics/high-achievers"},
    {"kind": "voice", "title": "My poem", "text": "A learner's own writing", "url": "/campus-voices/x"},
    {"kind": "event", "title": "Visitation Day", "text": "S1 to S3", "date": "2026-10-25", "url": "/academics/school-calendar"},
    {"kind": "document", "title": "Boarding fees structure 2026",
     "text": "FEES STRUCTURE 2026\nTuition fee per term: 1,700,000 (O-level) 1,800,000 (A-level)\n" + "Line\n" * 400},
]


def seed():
    cards = school_info.about_cards() + school_info.feed_cards(FEED, "https://school.example")
    with dbmod.new_session() as s:
        return school_info.replace_all(s, cards), cards


def test_feed_is_filtered_and_cut_into_cards(client):
    n, cards = seed()
    kinds = {c.kind for c in cards}
    assert "achiever" not in kinds and "voice" not in kinds  # named learners and their writing stay out
    assert not any("SOME LEARNER" in c.text or "poem" in c.title for c in cards)
    fees = [c for c in cards if c.title.startswith("Boarding fees structure 2026")]
    assert len(fees) > 1 and all(len(c.text) <= school_info.CARD_CHARS + 10 for c in fees)
    assert any(c.kind == "calendar" and "2026-10-25: Visitation Day" in c.text for c in cards)
    assert any(c.title == "Motto" for c in cards)  # from data/school/about.md


def test_finding_the_right_card(client):
    seed()
    with dbmod.new_session() as s:
        assert "School leadership" in [r.title for r in school_info.search(s, "Who is the headteacher?")[:2]]
        assert school_info.search(s, "What is the school motto?")[0].title == "Motto"
        assert "Kinobe Umar" in " ".join(r.text for r in school_info.search(s, "Who is the HOD for physics?"))
        assert school_info.search(s, "Where is the school located?")
    for q in ("Explain uniform acceleration", "What is the nth term of a sequence?", "Write a lab report on osmosis"):
        assert not school_info.about_school(q), q


def test_chat_answers_from_school_facts_for_every_role(client):
    seed()
    for who in ("stu", "tea"):
        h = login(client, who)
        conv = client.post("/api/conversations", headers=h).json()
        events(client.post(f"/api/conversations/{conv['id']}/messages", headers=h, json={"content": "What is our school motto?"}))
        sent = "\n".join(m.content for m in client.fake.last_prompt)
        assert "To Be, Not To Seem" in sent and "answer only from this information" in sent
        assert "Contact, location and office hours" in sent  # always there, so 'ask the office' has the numbers
    # A subject question carries no school information.
    events(client.post(f"/api/conversations/{conv['id']}/messages", headers=h, json={"content": "What is photosynthesis?"}))
    assert "To Be, Not To Seem" not in client.fake.last_prompt[-1].content


def test_nothing_imported_changes_nothing(client):
    with dbmod.new_session() as s:
        assert school_info.school_context(s, "Who is the headteacher?") is None


STAFF = {
    "Administrator": [{"name": "Wamala Livingstone", "department": "PRO"},
                      {"name": "Batindira George William", "department": "Asst DOS O-Level"},
                      {"name": "Kizza Joseph", "department": "DOS O-Level"}],
    "Head of Department": [{"name": "Kinobe Umar", "department": "Physics"},
                           {"name": "Luswata Moses", "department": "Exams Master"},
                           {"name": "Ariaka Fred", "department": "Security"}],
    "Teaching Staff": [{"name": "Byamukama Isaac", "department": "Physics/Warden"},
                       {"name": "Mwebaze Brighton", "department": "Physics"},
                       {"name": "Sserugo Moses", "department": "Mathematics"},
                       {"name": "SSEBAZIRA BEN", "department": "Ent/Warden"}],
    "Non Teaching Staff": [{"name": "Monicah Kajubi Nakabugo", "department": "Librarian"}],
    "Support Staff": [{"name": "Arigo Winifred", "department": "Matron"}],
}


def seed_staff():
    cards = school_info.about_cards() + school_info.staff_cards(STAFF, "https://school.example")
    with dbmod.new_session() as s:
        school_info.replace_all(s, cards)
    return {c.title: c for c in cards}


def test_staff_page_gives_departments_and_administrators(client):
    cards = seed_staff()
    physics = cards["Physics department: Physics teachers"].text
    assert "- Kinobe Umar (head of department, HOD Physics)" in physics and physics.count("Kinobe") == 1 and "- Byamukama Isaac (also a warden)" in physics and "All 3 Physics teachers" in physics
    assert "Mwebaze Brighton" in physics and "Sserugo" not in physics
    assert "No head of the Mathematics department is listed" in cards["Mathematics department: Mathematics teachers"].text
    assert "Ssebazira Ben" in cards["Entrepreneurship department: Entrepreneurship teachers"].text  # Ent, capitals tidied
    admin = cards["School administrators (administration team)"].text
    assert "Public Relations Officer (PRO): Wamala Livingstone" in admin
    assert "Assistant Director of Studies (Assistant DOS), O-Level: Batindira George William" in admin
    assert cards["Luswata Moses"].text.startswith("Luswata Moses: Exams Master")
    assert "Head of security" in cards["Ariaka Fred"].text
    assert "Matron: Arigo Winifred" in cards["Support staff (security, matrons, kitchen, compound)"].text


def test_staff_questions_find_the_lists(client):
    seed_staff()
    with dbmod.new_session() as s:
        top = lambda q: school_info.search(s, q)[0].title  # noqa: E731
        assert top("Which teachers teach maths?") == "Mathematics department: Mathematics teachers"
        assert top("Who teaches physics?") == "Physics department: Physics teachers"
        assert top("List all the administrators") == "School administrators (administration team)"
        assert "Batindira George William" in school_info.school_context(s, "Who is the assistant DOS for O level?")
        assert "Librarian" in school_info.school_context(s, "who is the librarian")
        assert "Kinobe Umar" in school_info.school_context(s, "what does Kinobe Umar teach")  # a name alone is enough
        assert school_info.school_context(s, "explain photosynthesis") is None


def test_website_text_is_cleaned():
    assert school_info._clean("St. Mark�s College � Week 9") == "St. Mark’s College - Week 9"
    assert school_info.strip_html("<p>One &amp; two</p><ul><li>three</li></ul>").split("\n")[:2] == ["One & two", "- three"]


def test_typing_slips_and_follow_ups(client):
    seed_staff()
    with dbmod.new_session() as s:
        ctx = school_info.school_context(s, "who teaches phyiscs")  # misspelt: still the Physics list
        assert ctx.index("[Physics department") < ctx.index("[All teaching staff")  # the Physics list comes first
        follow = school_info.school_context(s, "and maths?", previous="who teaches physics")
        assert "Mathematics department" in follow
        assert school_info.school_context(s, "explain photosynthesis", previous="who teaches physics") is None
        assert school_info.school_context(s, "what is a force", previous="who teaches physics") is None
        assert "Chemistry" in school_info.school_context(s, "those are for chemistry", previous="who teaches phyiscs")


def test_follow_up_names_its_own_subject(client):
    """'then tell me for history' after a Geography follow-up finds History, not Geography."""
    seed_staff()
    with dbmod.new_session() as s:
        ctx = school_info.school_context(s, "then tell me for maths", previous=["then physics", "who are the ICT teachers"])
        assert ctx.index("[Mathematics department") < ctx.index("[Contact")
        assert "[Physics department" not in ctx
        # A chain stops at an ordinary lesson question.
        assert school_info.school_context(s, "then maths", previous=["explain erosion", "who are the ICT teachers"]) is None


def test_failed_refresh_keeps_the_old_facts(client, monkeypatch):
    import asyncio

    from app.ai import school_site

    n, _ = seed()
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise OSError("website down")

    async def sleep(_):  # the first wait passes; the one after the failed refresh ends the loop
        if calls:
            raise asyncio.CancelledError

    monkeypatch.setattr(school_site, "refresh", boom)
    monkeypatch.setattr(school_site.asyncio, "sleep", sleep)
    try:
        asyncio.run(school_site.refresh_forever(6, first_after=0))
    except asyncio.CancelledError:
        pass
    with dbmod.new_session() as s:
        assert calls and s.query(school_info.SchoolFact).count() == n


def test_student_gets_public_teacher_list_not_a_refusal(client):
    """The staff page is public: 'tell me teachers for english' is answered for a student too."""
    seed_staff()
    h = login(client, "stu")
    conv = client.post("/api/conversations", headers=h).json()
    ev = events(client.post(f"/api/conversations/{conv['id']}/messages", headers=h,
                            json={"content": "tell me teachers for physics"}))
    said = "".join(e.get("text", "") for e in ev if e["type"] == "delta")
    assert "not available to your account" not in said
    assert "Mwebaze Brighton" in said  # from the public staff page (Tusome accounts are never read for this)


def test_student_list_stays_refused_even_with_school_facts(client):
    seed_staff()
    h = login(client, "stu")
    conv = client.post("/api/conversations", headers=h).json()
    ev = events(client.post(f"/api/conversations/{conv['id']}/messages", headers=h,
                            json={"content": "list all the students in the school"}))
    assert "not available to your account" in "".join(e.get("text", "") for e in ev if e["type"] == "delta")


def test_a_task_set_in_the_school_is_not_a_question_about_the_school():
    from app.ai.school_info import about_school

    q = ("Scenario: The school's Security Committee is concerned that intruders sometimes hide behind the gate "
         "in the evening. As S1 Physics student design a simple device that uses plane mirrors to help the "
         "gatekeeper see around the gate. Draw and label your design, then explain how it works.")
    assert not about_school(q)
    assert not about_school("Calculate the pressure at the bottom of the school water tank")
    for q in ["what are the school fees for boarders", "who is the head teacher of the school",
              "when does term two start", "what is the school motto"]:
        assert about_school(q), q
