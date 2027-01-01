import json
import secrets
import time

import pytest

from test_api import client  # noqa: F401  (fixture)

SECRET = "s" * 48


@pytest.fixture()
def svc(client, monkeypatch):
    from app.config import get_settings
    from app.routers import service

    monkeypatch.setattr(get_settings(), "tusome_sso_secret", SECRET)
    monkeypatch.setattr(get_settings(), "tusome_school", "home")
    service._jobs.clear(), service._used.clear(), service._lanes.clear()

    def call(method, path, data=None, secret=SECRET, ts=None, nonce=None, signed_path=None):
        body = json.dumps(data).encode() if data is not None else b""
        ts, nonce = ts or int(time.time()), nonce or secrets.token_hex(16)
        sig = service.sign(secret, method, (signed_path or path).split("?")[0], body, ts, nonce)
        return client.request(method, path, content=body, headers={
            "X-Tusome-Service": f"{ts}.{nonce}.{sig}", "Content-Type": "application/json"})

    call.raw = client
    return call


ASK = {"system": "Be kind", "messages": [{"role": "user", "content": "Hello"}]}


def test_text_and_json_work(svc):
    for extra in ({}, {"json_schema": {"type": "object"}, "quality": "quick"}):
        r = svc("POST", "/api/service/jobs", ASK | extra)
        assert r.status_code == 202, r.text
        got = svc("GET", f"/api/service/jobs/{r.json()['id']}?wait=5").json()
        assert got["state"] == "done" and got["text"]
    assert svc("GET", "/api/service/jobs/" + "0" * 32).status_code == 404


def test_only_tusome_gets_in(svc):
    assert svc.raw.post("/api/service/jobs", json=ASK).status_code == 401
    assert svc("POST", "/api/service/jobs", ASK, secret="x" * 48).status_code == 401
    assert svc("POST", "/api/service/jobs", ASK, ts=int(time.time()) - 600).status_code == 401
    assert svc("POST", "/api/service/jobs", ASK, signed_path="/api/service/examples").status_code == 401
    n = secrets.token_hex(16)
    assert svc("POST", "/api/service/jobs", ASK, nonce=n).status_code == 202
    assert svc("POST", "/api/service/jobs", ASK, nonce=n).status_code == 401


def test_off_without_a_secret(svc, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "tusome_sso_secret", None)
    assert svc("POST", "/api/service/jobs", ASK).status_code == 404


def test_a_failed_model_says_so(svc):
    from app.llm import LLMUnavailable

    async def broken(*a, **k):
        raise LLMUnavailable("down")

    svc.raw.fake.complete_json = broken
    r = svc("POST", "/api/service/jobs", ASK | {"json_schema": {"type": "object"}})
    got = svc("GET", f"/api/service/jobs/{r.json()['id']}?wait=5").json()
    assert got["state"] == "failed" and got["error"] == "down"


def test_examples_are_kept_once_and_only_for_this_school(svc):
    from app import db as dbmod
    from app.models import FinetuneExample

    one = {"school": "home", "source_id": 7, "question": "What is force?", "answer": "A push or a pull."}
    assert svc("POST", "/api/service/examples", one).json() == {"kept": True}
    assert svc("POST", "/api/service/examples", one | {"answer": "A push or pull."}).json() == {"kept": True}
    assert svc("POST", "/api/service/examples", one | {"school": "kings"}).json() == {"kept": False}
    with dbmod.new_session() as s:
        rows = s.query(FinetuneExample).all()
        assert [(r.answer, r.enabled) for r in rows] == [("A push or pull.", True)]


def test_a_photo_and_a_pdf_are_read_page_by_page(svc):
    import base64
    import io

    import pymupdf
    from PIL import Image

    png = io.BytesIO()
    Image.new("RGB", (3000, 2000), "white").save(png, "PNG")
    doc = pymupdf.open()
    for _ in range(8):
        doc.new_page()
    for data, pages, of in ((png.getvalue(), 1, 1), (doc.tobytes(), 6, 8)):
        r = svc("POST", "/api/service/read", {"file": base64.b64encode(data).decode()})
        assert r.status_code == 202 and (r.json()["pages"], r.json()["of"]) == (pages, of), r.text
        got = svc("GET", f"/api/service/jobs/{r.json()['id']}?wait=5").json()
        assert got["state"] == "done" and len(json.loads(got["text"])) == pages
    assert svc("POST", "/api/service/read", {"file": base64.b64encode(b"x" * 300).decode()}).status_code == 422
    assert svc("POST", "/api/service/read", {"file": "not base64 " * 20}).status_code == 422
    assert svc.raw.post("/api/service/read", json={"file": "A" * 200}).status_code == 401


def test_the_same_careful_question_is_one_piece_of_work(svc):
    first = svc("POST", "/api/service/jobs", ASK | {"temperature": 0}).json()["id"]
    assert svc("POST", "/api/service/jobs", ASK | {"temperature": 0}).json()["id"] == first
    assert svc("POST", "/api/service/jobs", ASK | {"temperature": 0, "system": "Be brief"}).json()["id"] != first
    assert svc("POST", "/api/service/jobs", ASK).json()["id"] != svc("POST", "/api/service/jobs", ASK).json()["id"]


def test_waiting_work_nobody_asks_for_is_dropped(svc, monkeypatch):
    import asyncio

    from app.routers import service

    async def go():
        ran = []

        async def work(job):
            async with service._lanes.setdefault("t", asyncio.Lock()):
                if service._left(job):
                    return
                ran.append(job["same"])
                job.update(state="done", text="x", ended=time.time())

        async with service._lanes.setdefault("t", asyncio.Lock()):
            ids = [service._begin("t", work, same, group)["id"] for same, group in (("left", ""), ("with", "g"), ("asked", "g"))]
            await asyncio.sleep(0)
            for i in ids:
                service._jobs[i]["asked"] -= service.ALONE + 1
            await service.result(ids[2], 0)  # one of the group is asked for: both stay
        for i in ids:
            await service._jobs[i]["task"]
        assert ran == ["with", "asked"]
        assert service._jobs[ids[0]]["state"] == "failed"
        # asked for again, dropped work starts anew
        assert service._begin("t", work, "left")["id"] != ids[0]
        await asyncio.sleep(0.01)

    asyncio.run(go())
