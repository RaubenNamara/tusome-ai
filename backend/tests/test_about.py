import pytest
from test_api import client  # noqa: F401  (fixture)

from app.ai import about

ASKS = [
    "who developed you?",
    "Who made you",
    "who created tusome ai",
    "which company built this app?",
    "who are your developers",
    "tell me about your creators",
    "who is behind Tusome?",
    "the developers of tusome ai",
    "were you made by Google?",
    "did openai create you",
    "who is Arinaitwe Bright?",
    "tell me about Namara Rauben",
    "who programmed u",
]

NOT_ASKS = [
    "who developed the theory of evolution?",
    "who made the first aeroplane",
    "explain how plants make food",
    "who is the systems developer of the school?",
    "who teaches physics",
    "Bright is my classmate, help him with maths",
    "develop a lesson plan on osmosis",
]


@pytest.mark.parametrize("q", ASKS)
def test_questions_about_the_developers_are_answered(q):
    text = about.answer(q, "Hekima AI")
    assert text and "Arinaitwe Bright" in text and "Namara Rauben" in text and "Hekima AI" in text


@pytest.mark.parametrize("q", NOT_ASKS)
def test_other_questions_go_on_to_the_model(q):
    assert about.answer(q, "Akili AI") is None


def test_the_system_prompt_names_them_too():
    from app.prompts import _BASE

    assert "Arinaitwe Bright" in _BASE and "Namara Rauben" in _BASE


def test_the_chat_answers_without_the_model(client):
    from test_api import events, login

    h = login(client, "stu")
    conv = client.post("/api/conversations", headers=h).json()
    client.fake.last_prompt = None
    r = client.post(f"/api/conversations/{conv['id']}/messages", headers=h, json={"content": "Who developed you?"})
    said = "".join(e["text"] for e in events(r) if e["type"] == "delta")
    assert "Arinaitwe Bright" in said and "Namara Rauben" in said and said.startswith("I'm Akili AI")
