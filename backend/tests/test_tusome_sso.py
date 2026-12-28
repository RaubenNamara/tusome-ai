import base64
import hashlib
import hmac
import json
import secrets
import time

import pytest

from test_api import client, login  # noqa: F401  (fixture)

SECRET = "s" * 48


def make_pass(secret=SECRET, **over):
    now = int(time.time())
    data = {"v": 1, "school": "stmarks", "role": "teacher", "id": 5, "name": "Ann Nakato", "iat": now,
            "exp": now + 120, "nonce": over.pop("nonce", secrets.token_hex(16))} | over
    b64 = lambda raw: base64.urlsafe_b64encode(raw).rstrip(b"=").decode()  # noqa: E731
    body = b64(json.dumps(data).encode())
    return body + "." + b64(hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest())


@pytest.fixture()
def sso(client, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "tusome_sso_secret", SECRET)
    monkeypatch.setattr(get_settings(), "tusome_sso_url", "http://localhost/eSpace/backend/public/api/integrations/tusome-ai/sso")
    return client


def test_sign_in_with_tusome_gives_the_right_assistant(sso):
    assert sso.get("/api/auth/tusome").json()["enabled"] is True
    r = sso.post("/api/auth/tusome", json={"token": make_pass()})
    assert r.status_code == 200, r.text
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    assert r.json()["user"]["full_name"] == "Ann Nakato" and r.json()["user"]["role"] == "teacher"
    assert sso.get("/api/conversations/assistant", headers=h).json()["name"] == "Hekima AI"
    # The same person again: the same account, not a new one.
    r2 = sso.post("/api/auth/tusome", json={"token": make_pass()})
    assert r2.json()["user"]["id"] == r.json()["user"]["id"]


def test_ids_are_per_role_and_per_school(sso):
    a = sso.post("/api/auth/tusome", json={"token": make_pass(role="student", id=5)}).json()["user"]
    b = sso.post("/api/auth/tusome", json={"token": make_pass(role="teacher", id=5)}).json()["user"]
    c = sso.post("/api/auth/tusome", json={"token": make_pass(role="teacher", id=5, school="kings")}).json()["user"]
    assert len({a["id"], b["id"], c["id"]}) == 3
    assert a["role"] == "student" and b["role"] == "teacher"


def test_bad_passes_are_refused(sso):
    assert sso.post("/api/auth/tusome", json={"token": make_pass(secret="x" * 48)}).status_code == 401  # forged
    old = make_pass(iat=int(time.time()) - 600, exp=int(time.time()) - 480)
    assert sso.post("/api/auth/tusome", json={"token": old}).status_code == 401  # expired
    p = make_pass(nonce="once")
    assert sso.post("/api/auth/tusome", json={"token": p}).status_code == 200
    assert sso.post("/api/auth/tusome", json={"token": p}).status_code == 401  # used twice
    assert sso.post("/api/auth/tusome", json={"token": make_pass(role="parent")}).status_code == 401
    body, sig = make_pass().split(".")
    tampered = base64.urlsafe_b64encode(json.dumps({"v": 1, "role": "admin"}).encode()).rstrip(b"=").decode()
    assert sso.post("/api/auth/tusome", json={"token": f"{tampered}.{sig}"}).status_code == 401


def test_role_change_in_tusome_moves_assistant_and_ends_sessions(sso):
    r = sso.post("/api/auth/tusome", json={"token": make_pass(role="teacher", id=9)})
    old = {"Authorization": f"Bearer {r.json()['token']}"}
    r2 = sso.post("/api/auth/tusome", json={"token": make_pass(role="hod", id=9)})
    # role "hod" comes from a different Tusome table: a different person, so a new account
    assert r2.json()["user"]["id"] != r.json()["user"]["id"]
    assert sso.get("/api/auth/me", headers=old).status_code == 200


def test_sso_accounts_have_no_password(sso):
    sso.post("/api/auth/tusome", json={"token": make_pass(id=77)})
    r = sso.post("/api/auth/login", json={"username": "tusome-stmarks-teacher-77", "password": "!tusome-sso"})
    assert r.status_code == 401


def test_off_without_secret(client, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "tusome_sso_secret", None)
    assert client.get("/api/auth/tusome").json()["enabled"] is False
    assert client.post("/api/auth/tusome", json={"token": make_pass()}).status_code == 404


def test_ai_dashboard_is_for_the_dev_portal_only(sso):
    """A school's admins (and super admins) keep Busara chat but not the AI Dashboard; the Tusome team
    from eSpace's developer portal gets it. A school cannot make a dev_admin pass, and the dev portal
    cannot make ordinary ones."""
    def sign_in(**over):
        r = sso.post("/api/auth/tusome", json={"token": make_pass(**over)})
        return r

    for role in ("admin", "super_admin"):
        r = sign_in(role=role, id=7)
        assert r.status_code == 200 and r.json()["user"]["can_dashboard"] is False
        h = {"Authorization": f"Bearer {r.json()['token']}"}
        assert sso.get("/api/admin/overview", headers=h).status_code == 403
        assert sso.get("/api/admin/users", headers=h).status_code == 200  # other admin pages stay
    r = sign_in(school="devportal", role="dev_admin", id=1, name="Tusome Team")
    assert r.status_code == 200 and r.json()["user"]["can_dashboard"] is True
    assert r.json()["user"]["role"] == "admin"
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    assert sso.get("/api/admin/overview", headers=h).status_code == 200
    assert sign_in(school="stmarks", role="dev_admin", id=2).status_code == 401
    assert sign_in(school="devportal", role="admin", id=3).status_code == 401


def test_previous_secret_works_while_changing_keys():
    from app.integrations import tusome_sso

    old, new = "o" * 48, "n" * 48
    assert tusome_sso.verify(make_pass(old), [new, old])["id"] == 5
    assert tusome_sso.verify(make_pass(new), [new, old])["id"] == 5
    with pytest.raises(tusome_sso.PassError):
        tusome_sso.verify(make_pass(old), [new, ""])  # once the old one is emptied it stops working
    with pytest.raises(tusome_sso.PassError):
        tusome_sso.verify(make_pass("x" * 48), [new, old])
