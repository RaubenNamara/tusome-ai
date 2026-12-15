import io
import zipfile

from test_api import client, events, login  # noqa: F401  (fixture)

LESSON = """# Lesson Plan: States of Matter

## Learning outcomes
- Describe solids, liquids and gases

## Lesson development
| Step | Teacher activity | Learner activity | Time |
|---|---|---|---|
| 1 | Show ice and water | Observe | 10 |
| 2 | Explain particles | Draw | 25 |
"""


def created(c, h, **body):
    ev = events(c.post("/api/create", headers=h, json=body))
    assert ev[-1]["type"] == "file", ev[-1]
    return ev


def fetch(c, h, f):
    r = c.get(f["download"], headers=h)
    assert r.status_code == 200
    return r


def test_document_formats(client):
    h = login(client, "tea")
    client.fake.reply = [LESSON[:40], LESSON[40:]]
    for fmt in ("docx", "pdf", "xlsx", "pptx"):
        ev = created(client, h, kind="document", format=fmt, template="notes", prompt="States of matter, S.1")
        f = ev[-1]["file"]
        assert f["format"] == fmt and f["title"] == "Lesson Plan: States of Matter"
        data = fetch(client, h, f).content
        assert data.startswith(b"%PDF") if fmt == "pdf" else zipfile.is_zipfile(io.BytesIO(data))
    # The streamed text is what the file was built from.
    assert "".join(e["text"] for e in ev if e["type"] == "delta") == LESSON
    # Excel keeps numbers as numbers.
    from openpyxl import load_workbook

    xl = load_workbook(io.BytesIO(fetch(client, h, [f for f in client.get("/api/files", headers=h).json() if f["format"] == "xlsx"][0]).content))
    assert xl.worksheets[0]["D2"].value == 10


def test_teacher_templates_hidden_from_students(client):
    hs = login(client, "stu")
    ids = {t["id"] for t in client.get("/api/create/templates", headers=hs).json()}
    assert "notes" in ids and "lesson_plan" not in ids and "mark_sheet" not in ids
    r = client.post("/api/create", headers=hs, json={"kind": "document", "format": "docx", "template": "lesson_plan", "prompt": "abc"})
    assert r.status_code == 400


def test_files_are_private(client):
    h1, h2, ha = login(client, "tea"), login(client, "stu"), login(client, "adm")
    client.fake.reply = ["# Notes\n\nSome text."]
    f = created(client, h1, kind="document", format="pdf", template="free", prompt="Notes on soil")[-1]["file"]
    for h in (h2, ha):
        assert client.get(f["download"], headers=h).status_code == 404
        assert client.delete(f"/api/files/{f['id']}", headers=h).status_code == 404
        assert client.get("/api/files", headers=h).json() == []
    assert client.get(f["download"]).status_code == 401


def test_convert_reuses_text(client):
    h = login(client, "tea")
    client.fake.reply = [LESSON]
    f = created(client, h, kind="document", format="docx", template="free", prompt="x y z")[-1]["file"]
    client.fake.reply = ["SHOULD NOT BE USED"]
    nf = client.post(f"/api/files/{f['id']}/convert", headers=h, json={"format": "pdf"}).json()
    assert nf["format"] == "pdf" and nf["title"] == f["title"]
    assert len(client.get("/api/files", headers=h).json()) == 2


def test_chart_marks_estimates(client):
    h = login(client, "stu")
    spec = {"type": "bar", "title": "Marks", "series_names": ["Score"], "rows": [{"label": "A", "values": [60]}, {"label": "B", "values": [75]}]}
    client.fake.json_reply = spec
    ev = created(client, h, kind="chart", format="png", template="free", prompt="Bar chart: A scored 60, B scored 75")
    assert next(e for e in ev if e["type"] == "chart")["estimate"] is False
    assert fetch(client, h, ev[-1]["file"]).content.startswith(b"\x89PNG")
    client.fake.json_reply = {**spec, "rows": [{"label": "Uganda", "values": [48]}, {"label": "Kenya", "values": [55]}]}
    ev = created(client, h, kind="chart", format="png", template="free", prompt="Population of Uganda and Kenya")
    assert next(e for e in ev if e["type"] == "chart")["estimate"] is True


def test_chart_rows_to_series():
    from app.render.chart import to_spec

    spec = to_spec({"type": "bar", "title": "t", "series_names": ["2025", "2026"],
                    "rows": [{"label": "Maths", "values": [50, 58]}, {"label": "English", "values": [61]}]})
    assert spec["labels"] == ["Maths", "English"]
    assert spec["series"] == [{"name": "2025", "values": [50, 61]}, {"name": "2026", "values": [58, 0]}]
    # Row labels wrongly listed as series names do not add empty series.
    spec = to_spec({"type": "bar", "title": "t", "y_label": "Average mark", "series_names": ["Maths", "English"],
                    "rows": [{"label": "Maths", "values": [58]}, {"label": "English", "values": [64]}]})
    assert spec["series"] == [{"name": "Average mark", "values": [58, 64]}]


def test_export_answer(client):
    hs = login(client, "stu")
    conv = client.post("/api/conversations", headers=hs).json()
    ev = events(client.post(f"/api/conversations/{conv['id']}/messages", headers=hs, json={"content": "Explain soil"}))
    mid = next(e for e in ev if e["type"] == "done")["message_id"]
    r = client.post(f"/api/messages/{mid}/export", headers=hs, json={"format": "docx"})
    assert r.status_code == 200 and r.json()["title"] == "Photosynthesis basics"  # the AI-written conversation title
    assert client.post(f"/api/messages/{mid}/export", headers=login(client, "stu2"), json={"format": "docx"}).status_code == 404


def test_mark_sheet_never_invents_learners(client):
    h = login(client, "tea")
    client.fake.json_reply = {"title": "S.2 East Maths Term 2", "assessments": ["Test 1", "Exam"]}
    f = created(client, h, kind="document", format="xlsx", template="mark_sheet", prompt="S.2 East maths")[-1]["file"]
    from openpyxl import load_workbook

    ws = load_workbook(io.BytesIO(fetch(client, h, f).content)).worksheets[0]
    assert [c.value for c in ws[1]] == ["No.", "Learner name", "Test 1", "Exam", "Total", "Grade", "Comment"]
    assert ws.max_row == 31 and ws["B31"].value == "Learner 30" and ws["C2"].value in (None, "")


def test_model_down_makes_no_file(client):
    h = login(client, "tea")
    client.fake.fail = True
    ev = events(client.post("/api/create", headers=h, json={"kind": "document", "format": "docx", "template": "free", "prompt": "abc"}))
    assert ev[-1]["type"] == "error"
    assert client.get("/api/files", headers=h).json() == []


def test_picture_requests_are_screened():
    import pytest

    from app.imagegen import Refused, check_prompt

    for ok in ("red blood cells under a microscope", "a farmer planting maize", "the human heart and blood vessels"):
        check_prompt(ok)
    for bad in ("a naked person", "a boy holding a gun", "bloody fight scene"):
        with pytest.raises(Refused):
            check_prompt(bad)


def test_question_numbers_and_options_survive():
    from app.render import parse

    md = """## Instructions
1. Answer all questions.
2. Show working.

## Section A
1. Which is an acid?
   - A) NaOH
   - B) HCl
2. Which is a base?
   A) H2SO4
   B) KOH
3. pH of water?
"""
    blocks = parse(md)
    lists = [b for b in blocks if b.kind == "numbers"]
    assert [b.start for b in lists] == [1, 1] and len(lists[1].items) == 3
    assert lists[1].items[0] == "Which is an acid?\nA) NaOH\nB) HCl"
    assert lists[1].items[1] == "Which is a base?\nA) H2SO4\nB) KOH"
    # Numbering written as the model wrote it, even when a list is split.
    assert parse("3. Third\n\nSome text\n\n4. Fourth")[-1].start == 4
