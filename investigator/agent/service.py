"""Run an investigation (agent or baseline), persist everything, return the report."""
from __future__ import annotations

import time
from dataclasses import dataclass

from ..models import Budget, Evidence, Report, Signal
from ..notify import render_markdown
from ..taxonomy import Category
from .baseline import run_baseline
from .graph import build_graph
from .state import Deps


@dataclass
class RunResult:
    report: Report
    report_id: str | None
    investigation_id: str | None
    state: dict
    latency_s: float
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    llm_calls: int
    tool_calls: int
    iterations: int


def investigate(signal: Signal, deps: Deps, budget: Budget, mode: str = "agent",
                initial_evidence: list[Evidence] | None = None) -> dict:
    if mode == "baseline":
        return run_baseline(signal, initial_evidence or [], deps)
    graph = build_graph(deps)
    init = {"signal": signal, "budget": budget, "iteration": 0, "evidence": [], "tool_calls": [], "usage": [], "trace": []}
    return graph.invoke(init, {"recursion_limit": 6 * budget.max_iterations + 10})


def run_and_persist(store, signal: Signal, deps: Deps, budget: Budget, *, mode: str = "agent", incident_id: str | None = None,
                    initial_evidence: list[Evidence] | None = None, persist: bool = True) -> RunResult:
    inv = store.create_investigation(incident_id, mode, deps.llm.name, deps.llm.model) if persist else None
    t0 = time.time()
    try:
        state = investigate(signal, deps, budget, mode=mode, initial_evidence=initial_evidence)
    except Exception as e:
        if persist:
            store.finish_investigation(inv, status="failed", error=f"{type(e).__name__}: {e}")
        raise
    latency = time.time() - t0
    report: Report = state["report"]
    usage = state.get("usage", [])
    pt = sum(u.prompt_tokens for u in usage)
    ct = sum(u.completion_tokens for u in usage)
    cost = round(sum(u.cost_usd for u in usage), 6)
    iterations = state.get("iteration", 0) + (1 if mode == "agent" else 0)
    rid = None
    if persist:
        for e in state.get("evidence", []):
            store.add_evidence(inv, e.ref, "tool", e.tool, e.args, e.content, e.status, e.flags)
        for h in state.get("kb_hits", []):
            store.add_evidence(inv, h.ref, "kb", h.source_path, {"title": h.doc_title, "score": h.score}, h.text, "ok", [])
        store.finish_investigation(inv, status="done", iterations=iterations, tool_calls=len(state.get("tool_calls", [])),
                                   prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, trace=state.get("trace", []))
        md = render_markdown(report, signal, state.get("evidence", []), state.get("kb_hits", []))
        rid = store.save_report(inv, report.category.value, report.confidence, report.category == Category.UNKNOWN,
                                report.model_dump(mode="json"), md)
    return RunResult(report=report, report_id=rid, investigation_id=inv, state=state, latency_s=round(latency, 3),
                     prompt_tokens=pt, completion_tokens=ct, cost_usd=cost, llm_calls=len(usage),
                     tool_calls=len(state.get("tool_calls", [])), iterations=iterations)


def process_incident(rt, incident_id: str, tools=None) -> str | None:
    """Worker entry point: load a queued incident, investigate it, persist + notify. Returns the report id."""
    from ..notify import notify

    inc = rt.store.get_incident(incident_id)
    if not inc:
        return None
    rt.store.set_incident_status(incident_id, "running")
    signal = Signal.model_validate(inc["signal"])
    try:
        res = run_and_persist(rt.store, signal, rt.deps(tools=tools), rt.budget(), incident_id=incident_id)
    except Exception:
        rt.store.set_incident_status(incident_id, "failed")
        raise
    rt.store.set_incident_status(incident_id, "done")
    notify(rt.settings, res.report, signal, res.report_id)
    return res.report_id
