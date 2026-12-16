from app.models import User
from sqlalchemy import select
"""The admin dashboard: models people choose, library files and taught answers."""

import io

import pytest

from app.ai import knowledge, model_choice
from app.llm import OpenAICompatibleLLM, get_llm, set_llm
from tests.test_api import client as _client  # noqa: F401  (the app with a fake model)
from tests.test_api import events, login


@pytest.fixture()
def client(_client, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(knowledge, "STORAGE", tmp_path / "knowledge")
    knowledge.clear_cache()
    yield _client
    knowledge.clear_cache()


def ask(client, h, text, model=None):
    conv = client.post("/api/conversations", headers=h).json()
    body = {"content": text, **({"model": model} if model else {})}
    ev = events(client.post(f"/api/conversations/{conv['id']}/messages", headers=h, json=body))
    return "".join(e["text"] for e in ev if e["type"] == "delta"), ev


def upload(client, h, name, data, **form):
    r = client.post("/api/admin/library", headers=h, files={"file": (name, data)}, data=form)
    assert r.status_code == 201, r.text
    return r.json()


def xlsx(rows_by_sheet):
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in rows_by_sheet.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def docx(paragraphs):
    from docx import Document

    d = Document()
    for kind, text in paragraphs:
        d.add_heading(text, 1) if kind == "h" else d.add_paragraph(text)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


# --------------------------------------------------------------------------- models
def test_models_listed_and_admin_can_rename(client):
    hs, ha = login(client, "stu"), login(client, "adm")
    names = [m["name"] for m in client.get("/api/models", headers=hs).json()]
    assert names == ["Tusome Swift", "Tusome Classic", "Tusome Scholar"]  # every model, students too
    staff = [m["name"] for m in client.get("/api/models", headers=login(client, "tea")).json()]
    assert staff == ["Tusome Swift", "Tusome Classic", "Tusome Scholar"]
    assert client.patch("/api/admin/models/swift", headers=hs, json={"name": "X"}).status_code == 403
    r = client.patch("/api/admin/models/swift", headers=ha, json={"name": "Haraka", "description": "Quick"})
    assert r.status_code == 200 and r.json()["name"] == "Haraka"
    # The default cannot be switched off; another model must be made the default first.
    assert client.patch("/api/admin/models/swift", headers=ha, json={"enabled": False}).status_code == 400
    client.patch("/api/admin/models/classic", headers=ha, json={"default": True})
    assert client.patch("/api/admin/models/swift", headers=ha, json={"enabled": False}).status_code == 200
    listed = client.get("/api/models", headers=hs).json()
    assert [m["key"] for m in listed] == ["classic", "scholar"] and listed[0]["default"]


def test_chosen_model_answers(client):
    from app.db import new_session

    fake = get_llm()
    real = OpenAICompatibleLLM("http://127.0.0.1:1", "tusome-classic", 5, 100)
    set_llm(real)
    try:
        with new_session() as s:
            assert model_choice.llm_for(model_choice.choose(s, "swift")).model == "tusome-swift"
            assert model_choice.llm_for(model_choice.choose(s, "scholar")).model == "tusome-scholar"
            assert model_choice.llm_for(model_choice.choose(s, "classic")) is real
            assert model_choice.llm_for(model_choice.choose(s, None)).model == "tusome-swift"  # the default
            assert model_choice.llm_for(model_choice.choose(s, "nonsense")).model == "tusome-swift"
            stu = s.scalar(select(User).where(User.username == "stu"))
            tea = s.scalar(select(User).where(User.username == "tea"))
            # every model is open to students too (STAFF_ONLY is empty)
            assert model_choice.choose(s, "scholar", stu).key == "scholar"
            assert model_choice.choose(s, "scholar", tea).key == "scholar"
            s.get(model_choice.AiModel, "classic").enabled = False
            s.commit()
            assert model_choice.choose(s, "classic").key == "swift"  # switched off: the default
    finally:
        set_llm(fake)
    # Sending with a model name works end to end (the fake engine stands in for all of them).
    said, ev = ask(client, login(client, "tea"), "What is photosynthesis?", model="scholar")
    assert said == "Photosynthesis makes food." and ev[-1]["type"] in ("done", "title")


# --------------------------------------------------------------------------- library
def test_admin_only(client):
    ht = login(client, "tea")
    assert client.get("/api/admin/library", headers=ht).status_code == 403
    assert client.post("/api/admin/library", headers=ht, files={"file": ("a.txt", b"x")}).status_code == 403
    assert client.get("/api/admin/overview", headers=ht).status_code == 403


def test_word_file_feeds_answers(client):
    ha, hs = login(client, "adm"), login(client, "stu")
    d = upload(client, ha, "Visiting days.docx", docx([
        ("h", "Visiting days"), ("p", "Visiting day for Term I 2026 is Sunday 15 March 2026, from 9:00 am to 4:00 pm."),
        ("h", "Canteen"), ("p", "A chapati costs 1,000 shillings at the school canteen."),
    ]))
    files = client.get("/api/admin/library", headers=ha).json()
    assert files[0]["state"] == "ready" and files[0]["title"] == "Visiting days" and files[0]["type"] == "Word"
    pieces = client.get(f"/api/admin/library/{d['id']}/pieces", headers=ha).json()["pieces"]
    assert [p["heading"] for p in pieces] == ["Visiting days", "Canteen"]
    ask(client, hs, "When is visiting day?")
    sent = client.fake.last_prompt[-1].content
    assert "15 March 2026" in sent and "1,000 shillings" not in sent
    # A question on another subject brings nothing from the library.
    ask(client, hs, "Explain Newton's first law of motion")
    assert "15 March" not in client.fake.last_prompt[-1].content


def test_switched_off_and_staff_only_files(client):
    ha, hs, ht = login(client, "adm"), login(client, "stu"), login(client, "tea")
    d = upload(client, ha, "marking.txt", b"Marking guide: the pass mark for Senior Four mocks is 45 percent.",
               audience="staff")
    ask(client, hs, "What is the pass mark for the mocks?")
    assert "45 percent" not in client.fake.last_prompt[-1].content
    ask(client, ht, "What is the pass mark for the mocks?")
    assert "45 percent" in client.fake.last_prompt[-1].content
    client.patch(f"/api/admin/library/{d['id']}", headers=ha, json={"enabled": False})
    ask(client, ht, "What is the pass mark for the mocks?")
    assert "45 percent" not in client.fake.last_prompt[-1].content
    assert client.delete(f"/api/admin/library/{d['id']}", headers=ha).status_code == 204
    assert client.get("/api/admin/library", headers=ha).json() == []
    assert not any(knowledge.STORAGE.iterdir())  # the stored file is gone too


def test_spreadsheet_rows_and_questions(client):
    ha, hs = login(client, "adm"), login(client, "stu")
    d = upload(client, ha, "transport.xlsx", xlsx({
        "Bus routes": [["Route", "Stops", "Fare per term"], ["Kampala", "Mukono, Seeta", 450000], ["Jinja", "Lugazi", 520000]],
        "FAQ": [["Question", "Answer"], ["What time does the school gate close?", "The gate closes at 6:00 pm every day."]],
    }))
    got = client.get(f"/api/admin/library/{d['id']}/pieces", headers=ha).json()
    assert "Route: Jinja; Stops: Lugazi; Fare per term: 520,000" in got["pieces"][0]["text"]
    assert got["answers"] == [{"question": "What time does the school gate close?",
                               "answer": "The gate closes at 6:00 pm every day."}]
    # Asked the same way: the taught answer word for word, without the model.
    client.fake.last_prompt = None
    said, _ = ask(client, hs, "what time does the school gate close")
    assert said == "The gate closes at 6:00 pm every day." and client.fake.last_prompt is None
    # The table goes with a question about it.
    ask(client, hs, "How much is the bus fare to Jinja?")
    assert "520,000" in client.fake.last_prompt[-1].content


def test_taught_answers(client):
    ha, hs = login(client, "adm"), login(client, "stu")
    r = client.post("/api/admin/answers", headers=ha,
                    json={"question": "Who started the school?", "answer": "The school was started in 1997 by its founders."})
    assert r.status_code == 201
    aid = r.json()["id"]
    said, _ = ask(client, hs, "Who started the school")
    assert said == "The school was started in 1997 by its founders."
    # A different question on the same thing: the answer goes to the model as material.
    client.fake.last_prompt = None
    said, _ = ask(client, hs, "Why was the school started and by whom?")
    assert said == "Photosynthesis makes food." and "started in 1997" in client.fake.last_prompt[-1].content
    client.patch(f"/api/admin/answers/{aid}", headers=ha, json={"enabled": False})
    said, _ = ask(client, hs, "Who started the school")
    assert said == "Photosynthesis makes food."
    # Staff-only answers are not given to students.
    client.patch(f"/api/admin/answers/{aid}", headers=ha, json={"enabled": True, "audience": "staff"})
    said, _ = ask(client, hs, "Who started the school")
    assert said == "Photosynthesis makes food."
    tried = client.post("/api/admin/library/try", headers=ha, json={"question": "who started the school", "role": "teacher"}).json()
    assert tried["taught"]["answer"].startswith("The school was started")
    assert client.delete(f"/api/admin/answers/{aid}", headers=ha).status_code == 204


def test_unreadable_files(client):
    ha = login(client, "adm")
    assert client.post("/api/admin/library", headers=ha, files={"file": ("x.exe", b"MZ")}).status_code == 400
    d = upload(client, ha, "broken.pdf", b"%PDF-1.4 not really")
    got = client.get("/api/admin/library", headers=ha).json()[0]
    assert got["id"] == d["id"] and got["state"] == "failed" and got["error"]


def test_overview(client):
    ha = login(client, "adm")
    ask(client, login(client, "stu"), "What is photosynthesis?")
    o = client.get("/api/admin/overview", headers=ha).json()
    assert o["people"]["student"] == 2 and o["questions_today"] == 1
    assert [m["key"] for m in o["models"]] == ["swift", "classic", "scholar"]


def test_pieces_and_respacing():
    secs = [knowledge.Section("page 1", "a" * 50), knowledge.Section("page 2", "b" * 50), knowledge.Section("Fees", "c" * 50)]
    got = knowledge.pieces(secs)
    assert [p.heading for p in got] == ["page 1 to page 2", "Fees"]
    assert knowledge.respace("Booksareborrowedfor twoweeks at Namagoma") == "Books are borrowed for two weeks at Namagoma"


def test_train_gives_pieces_meaning(client, monkeypatch):
    """Train stores a meaning vector per piece; a question in other words then finds it."""
    import numpy as np

    def fake_embed(texts, timeout=60):  # meaning by topic: holidays, visiting, other
        out = []
        for t in texts:
            low = t.lower()
            v = np.zeros(knowledge.DIMS, dtype=np.float32)
            v[0 if ("holiday" in low or "break off" in low or "term i ends" in low) else
              1 if ("visit" in low or "parents come" in low) else 2] = 1
            v[3] = 0.2
            out.append(v / np.linalg.norm(v))
        return np.array(out)

    monkeypatch.setattr(knowledge, "embed", fake_embed)
    ha, hs = login(client, "adm"), login(client, "stu")
    upload(client, ha, "calendar.txt", b"Term I ends on Friday 1 May 2026. Students leave after lunch.")
    upload(client, ha, "visits.txt", b"Visiting day is Sunday 15 March 2026, 9:00 am to 4:00 pm.")
    st = client.get("/api/admin/training", headers=ha).json()
    assert st["waiting"] == 2 and st["trained"] == 0
    # Before training: other words find nothing.
    ask(client, hs, "When do we break off?")
    assert "1 May 2026" not in client.fake.last_prompt[-1].content
    assert client.post("/api/admin/training", headers=login(client, "tea"), json={}).status_code == 403
    r = client.post("/api/admin/training", headers=ha, json={})
    assert r.status_code == 202
    st = client.get("/api/admin/training", headers=ha).json()
    assert st["trained"] == 2 and st["waiting"] == 0 and st["runs"][0]["state"] == "done" and st["runs"][0]["done"] == 2
    ask(client, hs, "When do we break off?")
    sent = client.fake.last_prompt[-1].content
    assert "1 May 2026" in sent and "15 March" not in sent
    tried = client.post("/api/admin/library/try", headers=ha, json={"question": "when do we break off", "role": "student"}).json()
    assert tried["pieces"][0]["how"] == "meaning"


def test_train_without_search_model_fails_cleanly(client, monkeypatch):
    def down(texts, timeout=60):
        raise knowledge.EmbedUnavailable("down")

    monkeypatch.setattr(knowledge, "embed", down)
    ha = login(client, "adm")
    upload(client, ha, "a.txt", b"The canteen opens at 10:30 am.")
    client.post("/api/admin/training", headers=ha, json={})
    run = client.get("/api/admin/training", headers=ha).json()["runs"][0]
    assert run["state"] == "failed" and "did not answer" in run["error"]
    # Words still find it.
    said, _ = ask(client, login(client, "stu"), "When does the canteen open?")
    assert "10:30" in client.fake.last_prompt[-1].content


def test_clear_training_runs(client, monkeypatch):
    """Runs can be cleared one by one, only the stopped ones, or all; never by students."""
    def down(texts, timeout=60):
        raise knowledge.EmbedUnavailable("down")

    monkeypatch.setattr(knowledge, "embed", down)
    ha, hs = login(client, "adm"), login(client, "stu")
    upload(client, ha, "a.txt", b"The canteen opens at 10:30 am.")
    for _ in range(3):
        client.post("/api/admin/training", headers=ha, json={"full": True})
    runs = client.get("/api/admin/training", headers=ha).json()["runs"]
    assert len(runs) == 3
    assert client.delete(f"/api/admin/training/runs/{runs[0]['id']}", headers=hs).status_code == 403
    left = client.delete(f"/api/admin/training/runs/{runs[0]['id']}", headers=ha).json()["runs"]
    assert [r["id"] for r in left] == [r["id"] for r in runs[1:]]
    assert client.delete("/api/admin/training/runs?which=failed", headers=ha).json()["runs"] == []
    client.post("/api/admin/training", headers=ha, json={"full": True})
    assert client.delete("/api/admin/training/runs?which=all", headers=ha).json()["runs"] == []
    assert client.delete("/api/admin/training/runs/999999", headers=ha).status_code == 404


def test_pronunciation_list(client):
    """Admins teach the voice how to say words; only the sound changes, never the text shown."""
    from app.ai import pronounce

    hs, ha = login(client, "stu"), login(client, "adm")
    assert client.get("/api/admin/pronunciations", headers=hs).status_code == 403
    rows = client.get("/api/admin/pronunciations", headers=ha).json()
    assert {"ST.", "St", "S.4", "HOD"} <= {r["written"] for r in rows}  # ready-made for the school
    pronounce.forget()
    assert pronounce.apply("Welcome to ST. MARK'S, S.4 students. The HOD is first.") == \
        "Welcome to Saint MARK'S, Senior Four students. The H O D is first."
    assert pronounce.apply("a pro tip, the first stage") == "a pro tip, the first stage"  # capitals / inside words
    r = client.post("/api/admin/pronunciations", headers=ha, json={"written": "Namagoma", "spoken": "Nah-ma-go-ma"})
    assert r.status_code == 201
    assert client.post("/api/admin/pronunciations", headers=ha, json={"written": "namagoma", "spoken": "x"}).status_code == 409
    assert pronounce.apply("College Namagoma.") == "College Nah-ma-go-ma."
    client.patch(f"/api/admin/pronunciations/{r.json()['id']}", headers=ha, json={"enabled": False})
    assert pronounce.apply("College Namagoma.") == "College Namagoma."
    assert client.delete(f"/api/admin/pronunciations/{r.json()['id']}", headers=ha).status_code == 204


def test_local_names_read_the_local_way():
    """Ugandan names get pure vowels and syllables; English words and names are left alone."""
    from app.ai import local_names as ln

    staff = {"wabwire", "joseph", "ssemwanga", "justine", "kisekka", "grace"}
    assert ln.respell("Wabwire") == "Wah-bwee-reh"
    assert ln.respell("Ssemwanga") == "Seh-mwahn-gah"
    assert ln.respell("Abiria") == "Ah-bee-ree-ah"
    for w in ("Wabwire", "Ssemwanga", "Kisekka", "Namagoma"):
        assert ln.is_local(w, staff), w
    for w in ("Joseph", "Justine", "Grace", "Banana", "Uganda", "Agenda", "Data", "Jackline"):
        assert not ln.is_local(w, staff), w


def test_finetune_examples_and_guards(client):
    """Examples come from taught answers (and the staff page, library); training needs enough of them,
    is admin-only, and never runs twice at once."""
    hs, ha = login(client, "stu"), login(client, "adm")
    assert client.get("/api/admin/finetune", headers=hs).status_code == 403
    client.post("/api/admin/answers", headers=ha, json={"question": "When is visiting day?", "answer": "The first Sunday of every month."})
    r = client.post("/api/admin/finetune/prepare", headers=ha, json={"library": False})
    assert r.status_code == 202
    st = client.get("/api/admin/finetune", headers=ha).json()
    assert st["by_source"].get("taught") == 1 and st["runs"][0]["state"] == "done"
    ex = client.get("/api/admin/finetune/examples", headers=ha).json()
    assert ex["examples"][0]["answer"] == "The first Sunday of every month."
    assert client.post("/api/admin/finetune/train", headers=ha, json={"epochs": 1}).status_code == 400  # too few
    e = client.post("/api/admin/finetune/examples", headers=ha, json={"question": "Who started the school?", "answer": "The Church."}).json()
    assert client.patch(f"/api/admin/finetune/examples/{e['id']}", headers=ha, json={"enabled": False}).json()["enabled"] is False
    assert client.post("/api/admin/finetune/stop", headers=ha).status_code == 409


def test_access_levels_and_marking_guides(client):
    """Four levels; a marking guide added for everyone is kept from students; staff-only material is
    never used to train a model."""
    from app.ai import knowledge

    hs, ht, ha = login(client, "stu"), login(client, "tea"), login(client, "adm")
    for audience, sees in (("everyone", {"stu", "tea", "adm"}), ("staff", {"tea", "adm"}),
                           ("hod", {"adm"}), ("admin", {"adm"})):
        a = client.post("/api/admin/answers", headers=ha, json={
            "question": f"What is the {audience} rota code?", "answer": f"Rota code {audience.upper()}-7.", "audience": audience})
        assert a.status_code == 201, a.text
        for name, h in (("stu", hs), ("tea", ht), ("adm", ha)):
            reply = ask(client, h, f"What is the {audience} rota code?")[0]
            assert (f"{audience.upper()}-7" in reply) == (name in sees), (audience, name, reply)
    assert knowledge.looks_private("S.4 Physics Paper 1 Marking Guide")
    assert knowledge.looks_private("", "", "MARKING SCHEME. Question 1 (a) 2 marks")
    assert not knowledge.looks_private("Boarding fees structure 2026", "fees.pdf", "Tuition fee per term 1,700,000")
    doc = upload(client, ha, "physics-marking-guide.docx", docx([("p", "1. (a) Force is a push or pull. (2 marks)")]))
    files = {f["id"]: f for f in client.get("/api/admin/library", headers=ha).json()}
    assert files[doc["id"]]["audience"] == "staff" and "marking guide" in files[doc["id"]]["note"]
    client.post("/api/admin/finetune/prepare", headers=ha, json={"library": False})
    trained = [e["answer"] for e in client.get("/api/admin/finetune/examples", headers=ha).json()["examples"]]
    assert "Rota code EVERYONE-7." in trained
    assert not any(x in " ".join(trained) for x in ("STAFF-7", "HOD-7", "ADMIN-7"))
