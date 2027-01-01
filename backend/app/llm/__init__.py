"""Language engine.

Everything else in the app talks to `get_llm()`, never to a specific server,
so the local CPU model used in development can be replaced by a bigger model
on the AI VM (llama.cpp or vLLM) by changing LLM_BASE_URL only.
"""

import json
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx

from ..config import get_settings


class LLMUnavailable(Exception):
    """The model server is not running or not answering."""


@dataclass
class ChatMessage:
    role: str  # "system" | "user" | "assistant"
    content: str | list  # a list of parts when there is a picture (ai/eyes.py)


class OpenAICompatibleLLM:
    def __init__(self, base_url: str, model: str, timeout: float, max_tokens: int) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.max_tokens = max_tokens

    async def status(self) -> dict:
        try:
            async with httpx.AsyncClient(timeout=3) as client:
                r = await client.get(f"{self.base_url}/v1/models")
                r.raise_for_status()
                data = r.json().get("data") or []
                name = data[0].get("id") if data else None
                return {"online": True, "model": name}
        except (httpx.HTTPError, ValueError):
            return {"online": False, "model": None}

    async def complete_json(self, messages: list[ChatMessage], schema: dict, max_tokens: int = 800,
                            timeout: float | None = None, temperature: float = 0.2) -> dict:
        """One answer forced to match a JSON schema (llama.cpp grammar), so
        the result always parses. Used for structured things like charts."""
        body = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_schema", "json_schema": {"name": "result", "schema": schema}},
            **NO_THINKING,
            **STRAIGHT_TO_JSON,
        }
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(timeout or self.timeout, connect=5)) as client:
                r = await client.post(f"{self.base_url}/v1/chat/completions", json=body)
        except httpx.HTTPError as e:
            raise LLMUnavailable(str(e) or e.__class__.__name__) from e
        if r.status_code != 200:
            raise LLMUnavailable(f"Model server answered {r.status_code}")
        try:
            return json.loads(strip_thinking(r.json()["choices"][0]["message"]["content"]))
        except (ValueError, KeyError, IndexError) as e:
            raise LLMUnavailable("The model returned an unreadable answer") from e

    def stream_json(self, messages: list[ChatMessage], schema: dict, max_tokens: int = 800,
                    timeout: float | None = None) -> AsyncIterator[str]:
        """Like complete_json, but the JSON text arrives piece by piece as the model writes it."""
        return self.stream_chat(messages, temperature=0.2, max_tokens=max_tokens, timeout=timeout,
                                response_format={"type": "json_schema", "json_schema": {"name": "result", "schema": schema}})

    async def stream_chat(
        self, messages: list[ChatMessage], temperature: float = 0.4, max_tokens: int | None = None,
        timeout: float | None = None, response_format: dict | None = None,
    ) -> AsyncIterator[str]:
        body = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": True,
            "temperature": temperature,
            "max_tokens": max_tokens or self.max_tokens,
            **NO_THINKING,
            **({"response_format": response_format, **STRAIGHT_TO_JSON} if response_format else {}),
        }
        gate = ThinkingGate()
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(timeout or self.timeout, connect=5)) as client:
                async with client.stream("POST", f"{self.base_url}/v1/chat/completions", json=body) as r:
                    if r.status_code != 200:
                        await r.aread()
                        raise LLMUnavailable(f"Model server answered {r.status_code}")
                    async for line in r.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            delta = json.loads(data)["choices"][0].get("delta", {}).get("content")
                        except (ValueError, KeyError, IndexError):
                            continue
                        delta = gate.feed(delta) if delta else ""
                        if delta:
                            yield delta
        except httpx.HTTPError as e:
            raise LLMUnavailable(str(e) or e.__class__.__name__) from e


# Qwen 3 can "think" (write its reasoning in <think>...</think>) before answering. Tusome's
# answers are short and spoken as they are written, so thinking is switched off (llama-server
# passes this to the model's chat template; other models ignore it). Any empty think block the
# model still writes is dropped.
NO_THINKING = {"chat_template_kwargs": {"enable_thinking": False}}
# With a JSON schema llama-server still lets the model write its reasoning first, apart from the
# answer, where nobody sees it. Read as plain text, the schema holds from the first word: an answer
# marked in 17 seconds instead of 98.
STRAIGHT_TO_JSON = {"reasoning_format": "none"}
_THINK = re.compile(r"^\s*<think>.*?</think>\s*", re.S)


def strip_thinking(text: str) -> str:
    return _THINK.sub("", text, count=1)


class ThinkingGate:
    """Drops a <think>...</think> block at the start of a streamed answer."""

    def __init__(self) -> None:
        self.buf = ""
        self.open = False  # passing text through

    def feed(self, piece: str) -> str:
        if self.open:
            return piece
        self.buf += piece
        head = self.buf.lstrip()
        if not head:
            return ""
        if "<think>".startswith(head[:7]) and len(head) < 7:
            return ""  # might still become <think>
        if head.startswith("<think>"):
            end = head.find("</think>")
            if end < 0:
                return ""
            rest = head[end + len("</think>"):].lstrip()
            self.open = True
            self.buf = ""
            return rest
        self.open = True
        out, self.buf = self.buf, ""
        return out


_llm: OpenAICompatibleLLM | None = None


def get_llm() -> OpenAICompatibleLLM:
    global _llm
    if _llm is None:
        s = get_settings()
        _llm = OpenAICompatibleLLM(s.llm_base_url, s.llm_model_name, s.llm_timeout_seconds, s.llm_max_tokens)
    return _llm


def set_llm(llm) -> None:
    """Tests swap in a fake model here."""
    global _llm
    _llm = llm
