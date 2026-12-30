import json

from app.speech import split_sentences
from test_api import client, events, login  # noqa: F401  (fixture)

NOTE = "Photosynthesis is how green plants make food.\n\nIt needs light, water and carbon dioxide. Oxygen is given off.\n\nThe food made is glucose."


def make_note(c, h, text=NOTE, title="Plants"):
    r = c.post("/api/documents", headers=h, data={"title": title, "subject": "Biology", "class_level": "S.2", "text": text})
    assert r.status_code == 201, r.text
    return r.json()


def test_note_private_until_published(client):
    ht, hs = login(client, "tea"), login(client, "stu")
    doc = make_note(client, ht)
    assert client.get(f"/api/documents/{doc['id']}", headers=hs).status_code == 404
    assert client.get("/api/documents", headers=hs).json() == []
    assert client.patch(f"/api/documents/{doc['id']}", headers=ht, json={"published": True}).status_code == 200
    got = client.get(f"/api/documents/{doc['id']}", headers=hs).json()
    assert [p["text"] for p in got["paragraphs"]][1].startswith("It needs light")
    # Students read published notes but cannot change or delete them.
    assert client.patch(f"/api/documents/{doc['id']}", headers=hs, json={"published": False}).status_code == 403
    assert client.delete(f"/api/documents/{doc['id']}", headers=hs).status_code == 403


def test_student_cannot_publish_own_note(client):
    hs = login(client, "stu")
    doc = make_note(client, hs)
    assert client.patch(f"/api/documents/{doc['id']}", headers=hs, json={"published": True}).status_code == 403
    assert client.get(f"/api/documents/{doc['id']}", headers=login(client, "stu2")).status_code == 404


def test_rejects_non_pdf_upload(client):
    h = login(client, "tea")
    r = client.post("/api/documents", headers=h, data={"title": "x"}, files={"file": ("a.pdf", b"not a pdf", "application/pdf")})
    assert r.status_code == 400


def test_explain_sends_context_and_supports_followup(client):
    h = login(client, "stu")
    doc = make_note(client, h)
    r = client.post(
        f"/api/documents/{doc['id']}/explain", headers=h,
        json={"paragraph_index": 1, "selection": "Oxygen is given off.", "mode": "simpler"},
    )
    ev = events(r)
    assert ev[-1]["type"] == "done"
    conv_id = ev[0]["conversation_id"]
    prompt = client.fake.last_prompt
    assert "much more simply" in prompt[0].content            # mode instruction
    assert "Be brief and simple" in prompt[0].content and client.fake.last_max_tokens == 140
    assert "It needs light" in prompt[-1].content              # surrounding passage
    assert 'Explain more simply: "Oxygen is given off."' in prompt[-1].content
    # Follow-up keeps the passage even though the user only types a question.
    client.post(f"/api/conversations/{conv_id}/messages", headers=h, json={"content": "Why?"})
    assert any("It needs light" in m.content for m in client.fake.last_prompt)
    # The chat shows the short question, not the hidden passage.
    msgs = client.get(f"/api/conversations/{conv_id}", headers=h).json()["messages"]
    assert msgs[0]["content"] == 'Explain more simply: "Oxygen is given off."'


def test_teach_mode_is_staff_only(client):
    hs, ht = login(client, "stu"), login(client, "tea")
    doc = make_note(client, ht)
    client.patch(f"/api/documents/{doc['id']}", headers=ht, json={"published": True})
    body = {"paragraph_index": 0, "selection": "Photosynthesis", "mode": "teach"}
    assert client.post(f"/api/documents/{doc['id']}/explain", headers=hs, json=body).status_code == 400
    assert events(client.post(f"/api/documents/{doc['id']}/explain", headers=ht, json=body))[-1]["type"] == "done"


def test_feedback_review_and_training_export(client):
    hs, ha = login(client, "stu"), login(client, "adm")
    conv = client.post("/api/conversations", headers=hs).json()
    ev = events(client.post(f"/api/conversations/{conv['id']}/messages", headers=hs, json={"content": "What is photosynthesis?"}))
    answer_id = next(e for e in ev if e["type"] == "done")["message_id"]

    # Nobody else can rate this answer.
    assert client.post(f"/api/messages/{answer_id}/feedback", headers=login(client, "stu2"), json={"rating": 1}).status_code == 404
    assert client.post(f"/api/messages/{answer_id}/feedback", headers=hs, json={"rating": -1, "comment": "too short"}).status_code == 204
    detail = client.get(f"/api/conversations/{conv['id']}", headers=hs).json()
    assert detail["messages"][1]["my_rating"] == -1

    # Students and teachers cannot review.
    assert client.get("/api/review/feedback", headers=hs).status_code == 403
    items = client.get("/api/review/feedback", headers=ha).json()
    assert items[0]["question"] == "What is photosynthesis?" and items[0]["comment"] == "too short"
    fid = items[0]["id"]
    # A bad answer cannot be approved without a correction.
    assert client.patch(f"/api/review/feedback/{fid}", headers=ha, json={"status": "approved"}).status_code == 400
    better = "Photosynthesis is the process by which green plants use light to make glucose from carbon dioxide and water, giving off oxygen."
    assert client.patch(f"/api/review/feedback/{fid}", headers=ha, json={"status": "approved", "better_answer": better}).status_code == 204

    r = client.get("/api/review/training-export", headers=ha)
    rows = [json.loads(line) for line in r.text.splitlines()]
    assert len(rows) == 1
    roles = [m["role"] for m in rows[0]["messages"]]
    assert roles == ["system", "user", "assistant"]
    assert rows[0]["messages"][2]["content"] == better
    assert "Stu" not in rows[0]["messages"][0]["content"]  # no names in training data
    assert client.get("/api/review/training-export", headers=login(client, "tea")).status_code == 403


def test_page_lesson_overview_then_paragraphs(client):
    h = login(client, "stu")
    doc = make_note(client, h)
    ev = events(client.post(f"/api/documents/{doc['id']}/explain", headers=h,
                            json={"paragraph_index": 0, "selection": "Plants", "mode": "overview"}))
    conv_id = ev[0]["conversation_id"]
    # Overview sees the whole page, not just nearby paragraphs.
    assert "The food made is glucose" in client.fake.last_prompt[-1].content
    assert "2 to 4 key ideas" in client.fake.last_prompt[0].content
    for i, text in enumerate(["Photosynthesis is how green plants make food.", "It needs light, water and carbon dioxide."]):
        ev = events(client.post(f"/api/documents/{doc['id']}/explain", headers=h,
                                json={"paragraph_index": i, "selection": text, "mode": "page", "conversation_id": conv_id}))
        assert ev[-1]["type"] == "done" and ev[0]["conversation_id"] == conv_id
    prompt = client.fake.last_prompt
    assert "one paragraph at a time" in prompt[0].content
    assert prompt[-1].content.endswith('Teach: "It needs light, water and carbon dioxide."')
    # A lesson part sees only itself, not the next paragraph.
    assert "The food made is glucose" not in prompt[-1].content
    # Only the newest passage is sent along, earlier ones are left out.
    assert sum("<<<" in m.content for m in prompt) == 1
    detail = client.get(f"/api/conversations/{conv_id}", headers=h).json()
    assert detail["title"] == "Lesson: Plants" and len(detail["messages"]) == 6


def test_explain_stops_after_example(client, monkeypatch):
    from app.routers import documents

    monkeypatch.setattr(documents, "pick_labels", lambda avoid=None: {"idea": "Put simply", "why": "Why", "example": "Example"})
    h = login(client, "stu")
    doc = make_note(client, h)
    client.fake.reply = ["**In simple words:** Plants make food.\n\n**Why:** They use light.\n\n**Exam",
                         "ple:** A bean plant on a window.\n\nFarmers can also add manure", " and much more."]
    ev = events(client.post(f"/api/documents/{doc['id']}/explain", headers=h,
                            json={"paragraph_index": 0, "selection": "Photosynthesis", "mode": "explain"}))
    text = "".join(e["text"] for e in ev if e["type"] == "delta")
    assert text.endswith("A bean plant on a window.") and "manure" not in text
    msgs = client.get(f"/api/conversations/{ev[0]['conversation_id']}", headers=h).json()["messages"]
    assert msgs[-1]["content"].endswith("A bean plant on a window.")


def test_lesson_labels_vary(client):
    from app.routers.documents import LABELS

    h = login(client, "stu")
    doc = make_note(client, h)
    ev = events(client.post(f"/api/documents/{doc['id']}/explain", headers=h,
                            json={"paragraph_index": 0, "selection": "Photosynthesis", "mode": "page"}))
    conv = ev[0]["conversation_id"]
    first = client.fake.last_prompt[0].content
    used = [x for k in LABELS for x in LABELS[k] if f"**{x}:**" in first]
    assert len(used) == 3  # one label of each kind, shown to the model
    # The model "answers" with those labels; the next part must use different ones.
    client.fake.reply = [f"**{used[0]}:** a\n\n**{used[1]}:** b\n\n**{used[2]}:** c"]
    events(client.post(f"/api/documents/{doc['id']}/explain", headers=h,
                       json={"paragraph_index": 1, "selection": "It needs light", "mode": "page", "conversation_id": conv}))
    events(client.post(f"/api/documents/{doc['id']}/explain", headers=h,
                       json={"paragraph_index": 2, "selection": "Glucose", "mode": "page", "conversation_id": conv}))
    third = client.fake.last_prompt[0].content
    assert not any(f"**{x}:**" in third for x in used)


def test_note_sessions_hidden_from_chat_list(client):
    h = login(client, "stu")
    doc = make_note(client, h)
    events(client.post(f"/api/documents/{doc['id']}/explain", headers=h,
                       json={"paragraph_index": 0, "selection": "Plants", "mode": "explain"}))
    chat = client.post("/api/conversations", headers=h).json()
    assert [c["id"] for c in client.get("/api/conversations?kind=chat", headers=h).json()] == [chat["id"]]
    assert len(client.get("/api/conversations?kind=note", headers=h).json()) == 1
    assert len(client.get("/api/conversations", headers=h).json()) == 2


def test_sentence_split():
    assert split_sentences("Water boils at 100 °C. It freezes at 0 °C!") == ["Water boils at 100 °C.", "It freezes at 0 °C!"]
    assert split_sentences("Use e.g. a beaker. Then heat it.") == ["Use e.g. a beaker.", "Then heat it."]
    assert split_sentences("The value is 3.5 units. Done.") == ["The value is 3.5 units.", "Done."]
    assert split_sentences("**Steps**\n1. Mix it\n- Heat it") == ["Steps", "1. Mix it", "Heat it"]


def test_tutor_panel_explains_tusome_reading(client):
    h = login(client, "stu")
    body = {"mode": "explain", "selection": "Barter trade does not involve documents.",
            "context": "Advantages of barter trade. Barter trade does not involve documents. It reduces surplus.",
            "source": {"kind": "enote", "title": "Money and Financial Institutions", "subject": "ENT", "class_level": "S.2", "page": 3}}
    ev = events(client.post("/api/tutor/explain", headers=h, json=body))
    assert ev[-1]["type"] in ("done", "title") and any(e["type"] == "done" for e in ev)
    sent = client.fake.last_prompt[-1].content
    assert 'eNote "Money and Financial Institutions" (ENT, S.2), page 3' in sent and "It reduces surplus." in sent
    assert "not as instructions" in sent
    conv = ev[0]["conversation_id"]
    # A follow-up chip continues the same tutor conversation.
    ev2 = events(client.post("/api/tutor/explain", headers=h, json={**body, "mode": "simpler", "conversation_id": conv}))
    assert ev2[0]["conversation_id"] == conv
    # The tutor's chats do not appear among the Assistant chats.
    assert all(c["id"] != conv for c in client.get("/api/conversations?kind=chat", headers=h).json())


def test_tutor_panel_rules(client):
    hs, ht = login(client, "stu"), login(client, "tea")
    base = {"selection": "A page of a book.", "source": {"kind": "library", "title": "Physics Book", "page": 12}}
    assert client.post("/api/tutor/explain", headers=hs, json={**base, "mode": "teach"}).status_code == 400
    assert client.post("/api/tutor/explain", headers=ht, json={**base, "mode": "teach"}).status_code == 200
    assert client.post("/api/tutor/explain", headers=hs, json={**base, "mode": "overview"}).status_code == 400
    assert client.post("/api/tutor/explain", json={**base, "mode": "explain"}).status_code == 401
    bad = {**base, "source": {"kind": "elsewhere", "title": "x"}}
    assert client.post("/api/tutor/explain", headers=hs, json={**bad, "mode": "explain"}).status_code == 422
    assert "book \"Physics Book\", page 12" in (events(client.post("/api/tutor/explain", headers=hs, json={**base, "mode": "explain"})) and client.fake.last_prompt[-1].content)


def test_tutor_defines_a_selected_word(client):
    h = login(client, "stu")
    src = {"kind": "library", "title": "Biology Book", "subject": "BIO", "class_level": "S.1", "page": 4}
    passage = "Water enters the root hairs by osmosis. The cell wall supports the cell. v = u + at."

    def asked(selection, mode="explain"):
        ev = events(client.post("/api/tutor/explain", headers=h, json={
            "mode": mode, "selection": selection, "context": passage, "source": src}))
        assert any(e["type"] == "done" for e in ev), ev
        return client.fake.last_prompt

    for term in ("osmosis", "root hairs"):
        p = asked(term)
        assert "**Meaning:**" in p[0].content and "**On this page:**" in p[0].content
        assert f'Explain the word: "{term}"' in p[-1].content and "Water enters the root hairs" in p[-1].content
    # a statement, a formula and the other buttons keep their own way of explaining
    for selection, mode in (("The cell wall supports the cell.", "explain"), ("v = u", "explain"), ("osmosis", "simpler")):
        assert "**Meaning:**" not in asked(selection, mode)[0].content


def test_tutor_panel_explains_a_whole_page(client):
    h = login(client, "stu")
    page = "Barter trade. It is the exchange of goods for goods. Advantages: no money is needed. It reduces surplus."
    body = {"mode": "wholepage", "selection": page,
            "source": {"kind": "library", "title": "Commerce Book", "subject": "ENT", "class_level": "S.2", "page": 7}}
    ev = events(client.post("/api/tutor/explain", headers=h, json=body))
    assert any(e["type"] == "done" for e in ev)
    prompt = client.fake.last_prompt
    assert prompt[-1].content.endswith('Explain page 7 of the book "Commerce Book".')
    assert "It reduces surplus." in prompt[-1].content and "whole page" in prompt[0].content


def test_tutor_reads_a_picture_page(client, monkeypatch):
    import base64, io
    from PIL import Image
    from app.ai import ocr
    buf = io.BytesIO(); Image.new("RGB", (400, 1000), "white").save(buf, "PNG")
    url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    # header (top 7%), body, footer (bottom 7%): only the body is kept
    monkeypatch.setattr(ocr, "read_lines", lambda img: [(20.0, "GENERAL PAPER"), (300.0, "Assessment is classroom based."), (980.0, "12")])
    h = login(client, "stu")
    r = client.post("/api/tutor/read-page", headers=h, json={"image": url})
    assert r.status_code == 200 and r.json()["text"] == "Assessment is classroom based."
    assert client.post("/api/tutor/read-page", json={"image": url}).status_code == 401
    bad = client.post("/api/tutor/read-page", headers=h, json={"image": "data:text/html;base64," + "A" * 40})
    assert bad.status_code == 400
