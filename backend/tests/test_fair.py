"""Sharing one CPU server among a whole school (app/ai/fair.py)."""

import asyncio

from test_api import client, events, login  # noqa: F401  (fixture)

from app.ai import fair
from app.config import get_settings


def say(c, h, text, conv=None):
    conv = conv or c.post("/api/conversations", headers=h).json()["id"]
    r = c.post(f"/api/conversations/{conv}/messages", headers=h, json={"content": text})
    ev = events(r)
    return "".join(e.get("text", "") for e in ev if e["type"] == "delta"), ev


def test_students_get_a_shorter_answer_cap_than_staff(client):
    say(client, login(client, "stu"), "Explain how plants make food from sunlight")
    assert client.fake.last_max_tokens == get_settings().student_max_tokens
    say(client, login(client, "tea"), "Explain how plants make food from sunlight please")
    assert client.fake.last_max_tokens > get_settings().student_max_tokens


def test_the_same_first_question_reuses_the_answer(client):
    hs, h2 = login(client, "stu"), login(client, "stu2")
    first, _ = say(client, hs, "What is osmosis in plants?")
    client.fake.reply = ["A different answer."]
    client.fake.last_prompt = None
    again, _ = say(client, h2, "what is OSMOSIS in plants")  # another student, typed differently
    assert again == first and client.fake.last_prompt is None  # the model was not asked again
    # a follow-up in the same chat is always the model's own answer
    conv = client.post("/api/conversations", headers=h2).json()["id"]
    say(client, h2, "What is osmosis in plants?", conv)
    follow, _ = say(client, h2, "What is osmosis in plants?", conv)
    assert follow == "A different answer."


def test_hourly_limit_for_students_only(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "student_hourly_limit", 2)
    hs, ht = login(client, "stu"), login(client, "tea")
    say(client, hs, "Question one about cells")
    say(client, hs, "Question two about cells")
    said, _ = say(client, hs, "Question three about cells")
    assert "in the last hour" in said
    for i in range(3):
        said, _ = say(client, ht, f"Teacher question {i} about cells")
        assert "in the last hour" not in said


def test_one_answer_at_a_time_per_person(client):
    hs = login(client, "stu")
    me = client.get("/api/auth/me", headers=hs).json()["id"]
    fair.start(me)
    try:
        said, _ = say(client, hs, "Another question while one is written")
        assert said == fair.ONE_AT_A_TIME
    finally:
        fair.finish(me)


def test_queue_says_how_many_are_ahead():
    async def run():
        fair.clear()
        lane = fair._lane("question")
        lane.slots = 1
        async for _ in fair.wait("question"):  # takes the only place
            pass
        seen = []

        async def second():
            async for ahead in fair.wait("question"):
                seen.append(ahead)
            fair.release("question")

        t = asyncio.create_task(second())
        await asyncio.sleep(0.1)
        assert seen == [1] and lane.busy == 1
        fair.release("question")  # the first answer finishes: the waiter goes next
        await asyncio.wait_for(t, 3)
        assert lane.busy == 0 and not lane.waiting
        fair.clear()

    asyncio.run(run())
