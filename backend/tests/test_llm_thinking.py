from app.llm import NO_THINKING, ThinkingGate, strip_thinking


def run(pieces):
    g = ThinkingGate()
    return "".join(g.feed(p) for p in pieces)


def test_think_block_is_dropped_from_a_stream():
    assert run(["<th", "ink>\n\n</th", "ink>\n\nHello", " world"]) == "Hello world"
    assert run(["<think>reasoning here", " more</think>", "Answer."]) == "Answer."


def test_ordinary_answers_pass_through():
    assert run(["Hel", "lo"]) == "Hello"
    assert run(["<", "b>bold</b>"]) == "<b>bold</b>"
    assert run(["$x<", "3$ holds"]) == "$x<3$ holds"


def test_json_answers_lose_the_think_block():
    assert strip_thinking('<think>\n\n</think>\n\n{"a": 1}') == '{"a": 1}'
    assert strip_thinking('{"a": 1}') == '{"a": 1}'
    assert NO_THINKING == {"chat_template_kwargs": {"enable_thinking": False}}
