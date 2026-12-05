"""LLM client protocol + JSON helpers."""
from __future__ import annotations

import json
import re
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

from ..models import Usage

T = TypeVar("T", bound=BaseModel)


class LLMClient(Protocol):
    name: str
    model: str

    def complete_json(
        self, task: str, messages: list[dict], schema: type[T], context: dict[str, Any]
    ) -> tuple[T, Usage]:
        """Return a validated `schema` object for `task`.

        `messages` is what a real model sees. `context` carries the same information as
        Python objects; only the offline FakeLLM reads it.
        """


_FENCE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.I)


def extract_json(text: str) -> Any:
    text = (text or "").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    m = _FENCE.search(text)
    if m:
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            pass
    start = text.find("{")
    if start >= 0:
        depth, in_str, esc = 0, False, False
        for i, ch in enumerate(text[start:], start):
            if in_str:
                esc = (ch == "\\") and not esc
                if ch == '"' and not esc:
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return json.loads(text[start : i + 1])
    raise ValueError("no JSON object found in model output")


def build_llm(settings) -> LLMClient:
    if settings.llm_provider == "openai_compat":
        from .openai_compat import OpenAICompatLLM

        return OpenAICompatLLM(settings)
    from .fake import FakeLLM

    return FakeLLM()
