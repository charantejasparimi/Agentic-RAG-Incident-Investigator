"""Any OpenAI-compatible chat API: Groq, DeepSeek, OpenAI, Together, Ollama..."""
from __future__ import annotations

import json
import time
from typing import Any

from pydantic import ValidationError

from ..models import Usage
from .base import T, extract_json


class OpenAICompatLLM:
    name = "openai_compat"

    def __init__(self, settings) -> None:
        from openai import OpenAI

        if not settings.llm_api_key:
            raise RuntimeError("LLM_PROVIDER=openai_compat needs LLM_API_KEY")
        self.client = OpenAI(base_url=settings.llm_base_url or None, api_key=settings.llm_api_key, timeout=90,
                             default_headers=settings.llm_extra_headers or None)
        self.reasoning = settings.llm_reasoning_effort
        self.model = settings.llm_model
        self.json_mode = settings.llm_json_mode
        self.price_in = settings.llm_price_in_per_mtok
        self.price_out = settings.llm_price_out_per_mtok

    def _call(self, messages: list[dict]) -> tuple[str, int, int]:
        kwargs: dict[str, Any] = {"model": self.model, "messages": messages, "temperature": 0}
        if self.reasoning:
            kwargs["reasoning_effort"] = self.reasoning
        if self.json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        resp = self.client.chat.completions.create(**kwargs)
        u = resp.usage
        return resp.choices[0].message.content or "", getattr(u, "prompt_tokens", 0) or 0, getattr(u, "completion_tokens", 0) or 0

    def complete_json(self, task: str, messages: list[dict], schema: type[T], context: dict[str, Any]) -> tuple[T, Usage]:
        t0 = time.time()
        pt = ct = 0
        msgs = list(messages)
        last_err: Exception | None = None
        for _attempt in range(2):
            text, p, c = self._call(msgs)
            pt, ct = pt + p, ct + c
            try:
                obj = schema.model_validate(extract_json(text))
                return obj, self._usage(task, pt, ct, t0)
            except (ValueError, ValidationError, json.JSONDecodeError) as e:
                last_err = e
                msgs = msgs + [
                    {"role": "assistant", "content": text[:4000]},
                    {"role": "user", "content": f"That was not valid JSON for the schema: {str(e)[:800]}. Reply with only the corrected JSON object."},
                ]
        raise RuntimeError(f"LLM output invalid for task {task}: {last_err}")

    def _usage(self, task: str, pt: int, ct: int, t0: float) -> Usage:
        cost = pt / 1e6 * self.price_in + ct / 1e6 * self.price_out
        return Usage(task=task, prompt_tokens=pt, completion_tokens=ct, cost_usd=round(cost, 6), latency_s=round(time.time() - t0, 3))
