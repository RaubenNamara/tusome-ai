"""Sharing one CPU server fairly among many students and teachers.

- A queue in front of the model: at most `llm_parallel` answers are written at once (the server
  is no faster with more), and lesson plans and schemes have their own small lane so a few long
  plans never hold up everyone's questions. Someone waiting is told how many are ahead.
- One answer at a time per person, and an hourly limit for students.
- The same first question asked again (a whole class asking "what is osmosis?") gets the answer
  already written, for a day, instead of the model writing it again.

All of this lives in the one API process (uvicorn runs a single worker).
"""

from __future__ import annotations

import asyncio
import re
import time
from collections import OrderedDict

from ..config import get_settings


class _Lane:
    def __init__(self, slots: int):
        self.slots = slots
        self.busy = 0
        self.waiting: list[asyncio.Future] = []

    def ahead(self, me: asyncio.Future) -> int:
        """How many are in front of this waiter: everyone waiting before it."""
        return self.waiting.index(me) + 1 if me in self.waiting else 0


_lanes: dict[str, _Lane] = {}


def _lane(kind: str) -> _Lane:
    if kind not in _lanes:
        s = get_settings()
        _lanes[kind] = _Lane(max(1, s.llm_plan_parallel if kind == "plan" else s.llm_parallel))
    return _lanes[kind]


async def wait(kind: str):
    """Waits for a free place in the lane ("question" or "plan"), yielding how many are ahead every
    couple of seconds while it waits (so the person sees the queue move). Once it ends the place is
    taken: give it back with release(kind), also when stopped early."""
    lane = _lane(kind)
    if lane.busy < lane.slots and not lane.waiting:
        lane.busy += 1
        return
    me = asyncio.get_running_loop().create_future()
    lane.waiting.append(me)
    try:
        while not me.done():
            yield lane.ahead(me)
            try:
                await asyncio.wait_for(asyncio.shield(me), timeout=2)
            except asyncio.TimeoutError:
                pass
    except BaseException:
        if me in lane.waiting:
            lane.waiting.remove(me)
        elif me.done():  # handed a place it will not use: pass it on
            lane.busy -= 1
            _wake(lane)
        raise


def release(kind: str) -> None:
    lane = _lane(kind)
    lane.busy = max(0, lane.busy - 1)
    _wake(lane)


def _wake(lane: _Lane) -> None:
    while lane.waiting and lane.busy < lane.slots:
        nxt = lane.waiting.pop(0)
        if not nxt.done():
            lane.busy += 1
            nxt.set_result(True)


def queue_size() -> dict:
    return {k: {"writing": l.busy, "waiting": len(l.waiting), "slots": l.slots} for k, l in _lanes.items()}


# ---- one answer at a time per person ----
_writing: set[int] = set()


def busy(user_id: int) -> bool:
    return user_id in _writing


def start(user_id: int) -> None:
    _writing.add(user_id)


def finish(user_id: int) -> None:
    _writing.discard(user_id)


ONE_AT_A_TIME = "Your last question is still being answered. Wait for it to finish, then ask again."


def hourly_limit_message(limit: int) -> str:
    return (f"You have asked {limit} questions in the last hour, the most allowed so everyone gets a turn. "
            "Please try again a little later.")


# ---- answers already written ----
_TTL = 24 * 3600
_MAX = 3000
_answers: "OrderedDict[str, tuple[float, str]]" = OrderedDict()


def key(question: str, model: str, group: str) -> str | None:
    words = re.sub(r"[^a-z0-9 ]+", " ", question.lower())
    words = re.sub(r"\s+", " ", words).strip()
    if len(words) < 6 or len(words) > 300:
        return None
    return f"{model}|{group}|{words}"


def saved(k: str | None) -> str | None:
    if not k:
        return None
    hit = _answers.get(k)
    if hit is None:
        return None
    if time.time() - hit[0] > _TTL:
        _answers.pop(k, None)
        return None
    _answers.move_to_end(k)
    return hit[1]


def save(k: str | None, answer: str) -> None:
    if not k or not answer.strip():
        return
    _answers[k] = (time.time(), answer)
    _answers.move_to_end(k)
    while len(_answers) > _MAX:
        _answers.popitem(last=False)


def clear() -> None:
    _answers.clear()
    _writing.clear()
    _lanes.clear()
