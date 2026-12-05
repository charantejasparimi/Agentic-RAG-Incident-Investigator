from __future__ import annotations

import operator
from dataclasses import dataclass, field
from typing import Annotated, Any, Callable, TypedDict

from ..models import Budget, Evidence, Grade, KBHit, Report, Signal, ToolCall, Triage, Usage


class InvestigationState(TypedDict, total=False):
    signal: Signal
    triage: Triage
    kb_hits: list[KBHit]
    kb_chunk_ids: list[int]
    evidence: Annotated[list[Evidence], operator.add]
    tool_calls: Annotated[list[ToolCall], operator.add]
    pending_calls: list[ToolCall]
    grade: Grade
    iteration: int
    new_evidence: int
    budget: Budget
    usage: Annotated[list[Usage], operator.add]
    trace: Annotated[list[dict], operator.add]
    report: Report | None
    force_unknown: bool


@dataclass
class Deps:
    llm: Any
    retriever: Any
    tools: Any  # LiveToolset | FixtureToolset
    redactor: Any
    job_allowlist: list[str] = field(default_factory=list)
    container_allowlist: list[str] = field(default_factory=list)
    kb_kinds: list[str] = field(default_factory=lambda: ["runbook", "incident"])
    on_event: Callable[[str, dict], None] | None = None

    def emit(self, node: str, info: dict) -> None:
        if self.on_event:
            self.on_event(node, info)


def tokens_used(state: InvestigationState) -> int:
    return sum(u.prompt_tokens + u.completion_tokens for u in state.get("usage", []))
