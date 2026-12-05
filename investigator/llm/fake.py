"""Deterministic offline 'LLM'.

It reads the structured `context` (not the prompt text) and applies the log signatures in
signatures.py. This lets the whole graph, API and eval run with no API key, and makes tests
deterministic. Its accuracy measures the plumbing and the value of gathering more evidence,
not model intelligence.
"""
from __future__ import annotations

from typing import Any

from ..models import (
    Assessment, Claim, Evidence, Fix, Grade, Hypothesis, PlanOut, Report, Signal, ToolCall, Triage, Usage,
)
from ..taxonomy import DESCRIPTIONS, Category
from .base import T
from .signatures import FIXES, PRIORITY, match_lines

PLAYBOOK: dict[str, list[str]] = {
    "build": ["jenkins_console", "git_recent_commits", "jenkins_build_info"],
    "deploy": ["jenkins_console", "container_inspect", "container_logs", "git_recent_commits"],
    "runtime": ["container_inspect", "container_logs", "loki_query", "git_recent_commits", "prom_query"],
    "perf": ["prom_query", "container_logs", "git_recent_commits", "loki_query"],
}


def default_args(tool: str, signal: Signal) -> dict[str, Any] | None:
    """Args for a playbook tool derived from the signal; None if the signal lacks what is needed."""
    container = signal.container or signal.service
    if tool in ("jenkins_console", "jenkins_build_info"):
        return {"job": signal.job, "build": signal.build} if signal.job and signal.build else None
    if tool in ("container_inspect", "container_logs"):
        return {"name": container} if container else None
    if tool == "loki_query":
        return {"logql": f'{{container="{container}"}} |~ "(?i)error|fatal|exception"'} if container else None
    if tool == "prom_query":
        svc = signal.service or container or ".*"
        return {"promql": f'histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{{service="{svc}"}}[5m])))'}
    if tool == "git_recent_commits":
        return {"repo_key": "app", "since_hours": 48}
    return {}


def infer_kind(signal: Signal) -> str:
    if signal.kind_hint:
        return signal.kind_hint
    stage = (signal.stage or "").lower()
    if signal.source == "jenkins":
        if "deploy" in stage:
            return "deploy"
        return "build"
    text = f"{signal.title} {signal.alertname or ''} {signal.summary}".lower()
    if any(w in text for w in ("latency", "p95", "slow", "duration")):
        return "perf"
    return "runtime"


def _rank(hits: dict[Category, list[str]]) -> list[Category]:
    return sorted(hits, key=lambda c: (-len(hits[c]), PRIORITY.get(c, 99)))


class FakeLLM:
    name = "fake"
    model = "fake-heuristic-v1"

    def complete_json(self, task: str, messages: list[dict], schema: type[T], context: dict[str, Any]) -> tuple[T, Usage]:
        fn = getattr(self, f"_{task}")
        out = fn(**context)
        prompt_chars = sum(len(m.get("content", "")) for m in messages)
        usage = Usage(task=task, prompt_tokens=prompt_chars // 4, completion_tokens=len(out.model_dump_json()) // 4)
        return schema.model_validate(out.model_dump()), usage

    # --- tasks -------------------------------------------------------------
    def _triage(self, signal: Signal, **_) -> Triage:
        text = f"{signal.title}\n{signal.summary}\n{signal.raw_excerpt}"
        hits = match_lines(text)
        kind = infer_kind(signal)
        hyps = [Hypothesis(category=c, rationale=f"signal matches: {hits[c][0][:120]}") for c in _rank(hits)[:3]]
        queries = [f"{signal.title} {signal.summary}".strip()] + [hits[c][0][:120] for c in _rank(hits)[:2]]
        if signal.stage:
            queries.append(f"jenkins {signal.stage} stage failure")
        return Triage(kind=kind, hypotheses=hyps, search_queries=queries[:4])

    def _plan(self, signal: Signal, triage: Triage, done: set[str], tools: list[str], **_) -> PlanOut:
        calls: list[ToolCall] = []
        for tool in PLAYBOOK.get(triage.kind, PLAYBOOK["runtime"]):
            if tool not in tools:
                continue
            args = default_args(tool, signal)
            if args is None:
                continue
            call = ToolCall(tool=tool, args=args, why=f"playbook step for a {triage.kind} failure")
            if call.key() in done:
                continue
            calls.append(call)
            if len(calls) == 3:
                break
        return PlanOut(calls=calls)

    def _grade(self, triage: Triage, evidence: list[Evidence], **_) -> Grade:
        support: dict[Category, list[str]] = {}
        lines: dict[Category, list[str]] = {}
        for ev in evidence:
            if ev.status != "ok":
                continue
            for cat, ls in match_lines(ev.content).items():
                support.setdefault(cat, []).append(ev.ref)
                lines.setdefault(cat, []).extend(ls)
        cats = {h.category for h in triage.hypotheses} | set(support)
        assessments = []
        for c in cats:
            n = len(support.get(c, []))
            assessments.append(Assessment(category=c, support=support.get(c, []), score=min(0.9, 0.35 + 0.2 * n) if n else 0.0))
        if not support:
            return Grade(assessments=assessments, best_category=Category.UNKNOWN, confidence=0.0, decision="need_more",
                         missing=["no evidence line matches a known failure signature"],
                         new_queries=[q for q in triage.search_queries[:1]])
        best = sorted(support, key=lambda c: (-len(support[c]), PRIORITY.get(c, 99)))[0]
        conf = min(0.9, 0.35 + 0.2 * len(support[best]))
        decision = "conclude" if conf >= 0.6 else "need_more"
        return Grade(assessments=assessments, best_category=best, confidence=conf, decision=decision,
                     missing=[] if decision == "conclude" else [f"a second independent source confirming {best.value}"],
                     new_queries=[lines[best][0][:120]])

    def _report(self, signal: Signal, grade: Grade, evidence: list[Evidence], force_unknown: bool = False, **_) -> Report:
        best = grade.best_category
        if force_unknown or best == Category.UNKNOWN:
            steps, cmds = FIXES[Category.UNKNOWN]
            partial = [a for a in grade.assessments if a.support]
            return Report(
                category=Category.UNKNOWN, title=f"Unknown cause: {signal.title}",
                summary="The collected evidence does not clearly support any known failure cause.",
                root_cause=Claim(text="Not determined from the available evidence."),
                ruled_out=[Claim(text=f"{a.category.value} (weak support)", evidence=a.support) for a in partial],
                fix=Fix(steps=steps, commands=cmds, risk="none"), confidence=0.1,
                unknowns=grade.missing or ["root cause"],
            )
        by_ref = {e.ref: e for e in evidence}
        refs = next((a.support for a in grade.assessments if a.category == best), [])
        claims = []
        for ref in refs:
            ls = match_lines(by_ref[ref].content).get(best, [])
            if ls:
                claims.append(Claim(text=f"{by_ref[ref].tool} shows a {best.value} signature", evidence=[ref], quote=ls[0]))
        root = claims[0] if claims else Claim(text=best.value)
        root = Claim(text=DESCRIPTIONS[best], evidence=root.evidence, quote=root.quote)
        steps, cmds = FIXES[best]
        others = [a for a in grade.assessments if a.category != best]
        return Report(
            category=best, title=f"{best.value} — {signal.title}",
            summary=f"Most likely cause: {best.value}. Supported by {len(refs)} independent evidence item(s).",
            root_cause=root, supporting=claims[1:],
            ruled_out=[Claim(text=f"{a.category.value}: weaker or no support", evidence=a.support) for a in others],
            fix=Fix(steps=steps, commands=cmds, risk="low; review before running"),
            confidence=grade.confidence,
        )

    def _baseline(self, signal: Signal, evidence: list[Evidence], **_) -> Report:
        triage = self._triage(signal)
        grade = self._grade(triage, evidence)
        grade.decision = "conclude"
        return self._report(signal, grade, evidence, force_unknown=grade.best_category == Category.UNKNOWN)
