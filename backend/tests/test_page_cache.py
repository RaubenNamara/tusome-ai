"""Saved AI Explainer answers for eNote pages (app/ai/page_cache.py)."""
import pytest

from app.ai import page_cache
from app.config import get_settings
from test_api import client, events, login  # noqa: F401  (fixture)

PAGE_TEXT = "Gears are simple machines with a wheel and teeth.\nThey interlock with other gears to form a gear train.\nGears are used in clocks and bicycles."


@pytest.fixture()
def tusome(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "tusome_db_url", "mysql+pymysql://test@127.0.0.1/espace")
    page = {"text": PAGE_TEXT, "calls": 0}

    def load(url, page_id):
        page["calls"] += 1
        if page_id != 82:
            return None  # not a published page
        return page_cache.TusomePage(page_id=82, topic_id=7, number=2, title="Work, Energy and Power",
                                     subject="Physics", class_level="S.2", text=page["text"])

    monkeypatch.setattr(page_cache, "load_page", load)
    return page


def ask(c, h, seen=PAGE_TEXT, page_id=82):
    body = {"mode": "wholepage", "selection": seen, "context": seen,
            "source": {"kind": "enote", "title": "Work, Energy and Power", "page": 2, "page_id": page_id}}
    ev = events(c.post("/api/tutor/explain", headers=h, json=body))
    assert any(e["type"] == "done" for e in ev), ev
    return "".join(e["text"] for e in ev if e["type"] == "delta")


def test_first_reader_writes_it_next_reader_gets_it_saved(client, tusome):
    client.fake.reply = ["Gears are wheels ", "with teeth that turn each other."]
    first = ask(client, login(client, "stu"))
    assert first == "Gears are wheels with teeth that turn each other."
    # written without the reader's name, from Tusome's own copy of the page
    assert "Stu" not in client.fake.last_prompt[0].content
    assert "Gears are used in clocks" in client.fake.last_prompt[-1].content

    client.fake.last_prompt = None
    client.fake.reply = ["SHOULD NOT BE USED"]
    second = ask(client, login(client, "stu2"))
    assert second == first and client.fake.last_prompt is None  # no model call at all


def test_edited_page_is_explained_again(client, tusome):
    client.fake.reply = ["Old answer."]
    ask(client, login(client, "stu"))
    tusome["text"] = PAGE_TEXT + "\nA gear train can change speed and direction."
    client.fake.reply = ["New answer."]
    assert ask(client, login(client, "stu2"), seen=tusome["text"]) == "New answer."


def test_teachers_get_their_own_saved_answer(client, tusome):
    client.fake.reply = ["For learners."]
    ask(client, login(client, "stu"))
    client.fake.reply = ["For teachers."]
    assert ask(client, login(client, "tea")) == "For teachers."
    assert client.fake.last_prompt[0].content.startswith("You are Hekima")


def test_another_pages_text_is_not_served_the_saved_answer(client, tusome):
    client.fake.reply = ["Saved."]
    ask(client, login(client, "stu"))
    # Text that is not this page: explained live from what was sent, nothing saved or served
    client.fake.reply = ["Live."]
    other = "Photosynthesis makes food in green leaves using sunlight water and carbon dioxide."
    assert ask(client, login(client, "stu2"), seen=other) == "Live."
    assert "Photosynthesis" in client.fake.last_prompt[-1].content
    # A page that is not published in Tusome: also live
    client.fake.reply = ["Live again."]
    assert ask(client, login(client, "stu2"), page_id=99) == "Live again."


def test_same_page_check():
    assert page_cache.same_page("  gears are SIMPLE machines with a wheel and teeth. They interlock with other gears to form a gear train. used in clocks bicycles", PAGE_TEXT)
    assert not page_cache.same_page("Photosynthesis makes food", PAGE_TEXT)
    assert not page_cache.same_page(PAGE_TEXT, "Hi")  # too little text to check
