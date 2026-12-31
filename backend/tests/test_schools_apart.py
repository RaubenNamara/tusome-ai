"""One server, many schools: what a school's own people may reach stops at their school."""

from test_api import FakeLLM, client, login  # noqa: F401  (fixture)
from test_tusome_sso import make_pass, sso  # noqa: F401  (fixture)


def person(sso, **over):  # noqa: F811
    r = sso.post("/api/auth/tusome", json={"token": make_pass(**over)})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}, r.json()["user"]


def test_a_schools_admin_cannot_touch_accounts(sso):  # noqa: F811
    school_admin, _ = person(sso, role="admin", id=1, school="kings")
    team = login(sso, "adm")
    adm = next(u for u in sso.get("/api/admin/users", headers=team).json() if u["username"] == "adm")
    person(sso, role="student", id=11, school="stmark", name="Another School")
    _, own = person(sso, role="student", id=12, school="kings", name="Own Learner")
    names = [u["full_name"] for u in sso.get("/api/admin/users", headers=school_admin).json()]
    assert "Own Learner" in names and "Another School" not in names and adm["full_name"] not in names
    # the Tusome team's own login cannot be reached, nor any role or password
    assert sso.patch(f"/api/admin/users/{adm['id']}", headers=school_admin, json={"password": "Taken0ver1"}).status_code == 404
    for change in ({"password": "Taken0ver1"}, {"role": "admin"}):
        assert sso.patch(f"/api/admin/users/{own['id']}", headers=school_admin, json=change).status_code == 403
    assert sso.patch(f"/api/admin/users/{own['id']}", headers=school_admin, json={"is_active": False}).status_code == 200
    new = {"username": "sneaky", "full_name": "S", "role": "admin", "password": "Password1"}
    assert sso.post("/api/admin/users", headers=school_admin, json=new).status_code == 403
    ids = {u["id"] for u in sso.get("/api/admin/users", headers=school_admin).json()}
    assert {a["user_id"] for a in sso.get("/api/admin/audit", headers=school_admin).json()} <= ids
    assert sso.get("/api/review/training-export", headers=school_admin).status_code == 403
    dev, _ = person(sso, role="dev_admin", id=1, school="devportal")
    assert sso.get("/api/admin/users", headers=dev).status_code == 200


def test_published_notes_stay_in_the_school(sso):  # noqa: F811
    ours, _ = person(sso, role="teacher", id=1, school="stmark")
    learner, _ = person(sso, role="student", id=2, school="stmark")
    other, _ = person(sso, role="teacher", id=1, school="kings")
    other_admin, _ = person(sso, role="admin", id=1, school="kings")
    note = sso.post("/api/documents", headers=ours, data={"title": "Osmosis", "text": "Water moves."}).json()
    sso.patch(f"/api/documents/{note['id']}", headers=ours, json={"published": True})
    assert [n["title"] for n in sso.get("/api/documents", headers=learner).json()] == ["Osmosis"]
    assert sso.get(f"/api/documents/{note['id']}", headers=learner).status_code == 200
    for h in (other, other_admin):
        assert sso.get("/api/documents", headers=h).json() == []
        assert sso.get(f"/api/documents/{note['id']}", headers=h).status_code == 404
        assert sso.delete(f"/api/documents/{note['id']}", headers=h).status_code == 404


def test_reviews_stay_in_the_school(sso):  # noqa: F811
    learner, _ = person(sso, role="student", id=3, school="stmark")
    conv = sso.post("/api/conversations", headers=learner).json()
    sso.post(f"/api/conversations/{conv['id']}/messages", headers=learner, json={"content": "What is photosynthesis?"})
    answer = sso.get(f"/api/conversations/{conv['id']}", headers=learner).json()["messages"][-1]
    assert sso.post(f"/api/messages/{answer['id']}/feedback", headers=learner, json={"rating": 1}).status_code == 204
    hod, _ = person(sso, role="hod", id=4, school="stmark")
    other_hod, _ = person(sso, role="hod", id=4, school="kings")
    mine = sso.get("/api/review/feedback", headers=hod).json()
    assert len(mine) == 1
    assert sso.get("/api/review/feedback", headers=other_hod).json() == []
    r = sso.patch(f"/api/review/feedback/{mine[0]['id']}", headers=other_hod, json={"status": "approved"})
    assert r.status_code == 404
    assert sso.patch(f"/api/review/feedback/{mine[0]['id']}", headers=hod, json={"status": "approved"}).status_code == 204


def test_admin_figures_are_the_schools_own(sso):  # noqa: F811
    from app.ai.assistants import gather
    from app.db import new_session
    from app.models import User

    _, a = person(sso, role="admin", id=7, school="kings")
    person(sso, role="teacher", id=8, school="stmark", name="Secret Teacher")
    person(sso, role="teacher", id=8, school="kings", name="Kings Teacher")
    with new_session() as db:
        text = gather(db, db.get(User, a["id"]), "List all the users").context
    assert "Kings Teacher" in text and "Secret Teacher" not in text


def test_students_file_limit(client, monkeypatch):  # noqa: F811
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "student_hourly_limit", 12)
    h = login(client, "stu")
    body = {"kind": "document", "format": "docx", "template": "free", "prompt": "notes about cells"}
    codes = [client.post("/api/create", headers=h, json=body).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]


def test_one_address_trying_many_usernames_is_stopped(client):  # noqa: F811
    codes = [client.post("/api/auth/login", json={"username": f"nobody{i}", "password": "x"}).status_code for i in range(32)]
    assert codes[0] == 401 and codes[-1] == 429
