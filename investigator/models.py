"""Pydantic models shared across the pipeline."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from .taxonomy import Category

Kind = Literal["build", "deploy", "runtime", "perf"]


class Signal(BaseModel):
    """A normalised failure signal from Jenkins, Grafana or a manual trigger."""

    source: Literal["jenkins", "grafana", "manual"]
    title: str
    summary: str = ""
    kind_hint: Kind | None = None
    job: str | None = None
    build: int | None = None
    build_url: str | None = None
    stage: str | None = None
    service: str | None = None
    container: str | None = None
    commit: str | None = None
    branch: str | None = None
    image_tag: str | None = None
    alertname: str | None = None
    window_start: datetime | None = None
    window_end: datetime | None = None
    dedupe_key: str
    raw_excerpt: str = ""


class Hypothesis(BaseModel):
    category: Category
    rationale: str = ""


class Triage(BaseModel):
    kind: Kind = "runtime"
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    search_queries: list[str] = Field(default_factory=list)


class ToolCall(BaseModel):
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    why: str = ""

    def key(self) -> str:
        return f"{self.tool}:{sorted(self.args.items())}"


class Evidence(BaseModel):
    ref: str  # E1, E2 ...
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    content: str
    status: Literal["ok", "error", "empty"] = "ok"
    flags: list[str] = Field(default_factory=list)


class KBHit(BaseModel):
    ref: str  # K1, K2 ...
    doc_title: str
    kind: str
    source_path: str
    text: str
    score: float


class Assessment(BaseModel):
    category: Category
    support: list[str] = Field(default_factory=list)
    contradict: list[str] = Field(default_factory=list)
    score: float = 0.0


class Grade(BaseModel):
    assessments: list[Assessment] = Field(default_factory=list)
    best_category: Category = Category.UNKNOWN
    confidence: float = 0.0
    decision: Literal["conclude", "need_more"] = "need_more"
    missing: list[str] = Field(default_factory=list)
    new_queries: list[str] = Field(default_factory=list)


class Claim(BaseModel):
    text: str
    evidence: list[str] = Field(default_factory=list)
    quote: str | None = None
    verified: bool = False


class Fix(BaseModel):
    steps: list[str] = Field(default_factory=list)
    commands: list[str] = Field(default_factory=list)  # suggestions only, never executed
    risk: str = ""


class Report(BaseModel):
    category: Category = Category.UNKNOWN
    title: str = ""
    summary: str = ""
    root_cause: Claim = Field(default_factory=lambda: Claim(text="Unknown"))
    supporting: list[Claim] = Field(default_factory=list)
    ruled_out: list[Claim] = Field(default_factory=list)
    fix: Fix = Field(default_factory=Fix)
    confidence: float = 0.0
    confidence_label: Literal["high", "medium", "low"] = "low"
    unknowns: list[str] = Field(default_factory=list)
    injection_flags: list[str] = Field(default_factory=list)


class Usage(BaseModel):
    task: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    latency_s: float = 0.0


class Budget(BaseModel):
    max_iterations: int = 3
    max_tool_calls: int = 8
    max_tokens: int = 60_000


def confidence_label(c: float) -> Literal["high", "medium", "low"]:
    return "high" if c >= 0.75 else "medium" if c >= 0.5 else "low"


class PlanOut(BaseModel):
    calls: list[ToolCall] = Field(default_factory=list)
