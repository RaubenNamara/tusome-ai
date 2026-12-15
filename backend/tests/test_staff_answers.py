"""Who teaches what, and who holds which post, is answered in code from the staff page: exact names,
no model involved, the same for every role; lesson questions and private records are left alone."""

from test_api import client, events, login  # noqa: F401  (fixture)
from test_school_info import seed_staff

from app import db as dbmod
from app.ai import staff_answers as sa


def ask(q, previous=None):
    with dbmod.new_session() as s:
        return sa.answer(s, q, previous=previous)


def test_subject_teachers_exact(client):
    seed_staff()
    a = ask("who teaches phyiscs")  # misspelt
    assert "- Kinobe Umar (head of department, HOD Physics)" in a and "- Byamukama Isaac (also a warden)" in a
    assert "- Mwebaze Brighton" in a and "Sserugo" not in a and a.count("Kinobe") == 1
    m = ask("which teachers teach maths?")
    assert "- Sserugo Moses" in m and "does not list a head of the Mathematics department" in m
    assert ask("who is the HOD of physics").endswith(sa.SOURCE) and "**Kinobe Umar**" in ask("who is the HOD of physics")
    assert "Ssebazira Ben" in ask("ent teachers")


def test_posts_and_people(client):
    seed_staff()
    assert "**Wamala Livingstone**" in ask("who is the PRO?")
    assert "**Batindira George William**" in ask("who is the assistant DOS for O level")
    assert "**Kizza Joseph**" in ask("who is the DOS O level") and "Batindira" not in ask("who is the DOS O level")
    assert "Kinobe Umar** is the head of the Physics department" in ask("what does Kinobe Umar teach?")
    assert "Monicah Kajubi Nakabugo" in ask("who is the librarian")
    admins = ask("list all the administrators")
    assert "Public Relations Officer (PRO): **Wamala Livingstone**" in admins


def test_follow_ups(client):
    seed_staff()
    assert "Mathematics teachers" in ask("then maths", previous=["then physics", "who teaches physics"])
    assert "**Kinobe Umar**" in ask("and the hod?", previous=["who teaches physics"])
    assert "**Kinobe Umar**" in ask("and the hod?", previous=["then physics", "who teaches maths"])
    assert ask("explain erosion", previous=["who teaches physics"]) is None


def test_left_to_the_model(client):
    seed_staff()
    for q in ("who discovered physics", "explain physics", "what is history", "list all the students in the school",
              "how many teachers use tusome", "which teachers were in the cantata", "what is our school motto"):
        assert ask(q) is None, q


def test_chat_answers_without_the_model_for_every_role(client):
    seed_staff()
    for who in ("stu", "tea"):
        h = login(client, who)
        conv = client.post("/api/conversations", headers=h).json()
        client.fake.last_prompt = None
        ev = events(client.post(f"/api/conversations/{conv['id']}/messages", headers=h,
                                json={"content": "tell me teachers for physics"}))
        said = "".join(e.get("text", "") for e in ev if e["type"] == "delta")
        assert "- Mwebaze Brighton" in said and client.fake.last_prompt is None  # no model call
