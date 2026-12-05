"""Graph nodes. Each is a plain function (state, deps) -> partial state update, so it can be unit-tested."""
from __future__ import annotations

import json

from ..injection import detect_injection, wrap_evidence
from ..llm.fake import PLAYBOOK, default_args
from ..llm.signatures import match_lines
from ..models import Evidence, Grade, PlanOut, Report, ToolCall, Triage
from ..prompts import messages
from ..taxonomy import Category
from ..tools.base import ToolArgError, specs_text, validate_call
from ..tools.postprocess import shrink
from .state import Deps, InvestigationState


def _signal_text(state: InvestigationState) -> str:
    return state["signal"].model_dump_json(indent=1, exclude_none=True)


def _kb_text(state: InvestigationState) -> str:
    hits = state.get("kb_hits") or []
    return "\n\n".join(f"[{h.ref}] ({h.kind}: {h.doc_title})\n{h.text[:1200]}" for h in hits) or "(none)"


def _evidence_text(evs: list[Evidence]) -> str:
    return "\n\n".join(wrap_evidence(e.ref, f"{e.tool} {json.dumps(e.args)} status={e.status}", e.content) for e in evs) or "(none yet)"


def _hyp_text(t: Triage) -> str:
    return "\n".join(f"- {h.category.value}: {h.rationale}" for h in t.hypotheses) or "- (no hypothesis yet)"


# --- nodes -------------------------------------------------------------------------
def triage(state: InvestigationState, deps: Deps) -> dict:
    sig = state["signal"]
    hints = match_lines(f"{sig.title}\n{sig.summary}\n{sig.raw_excerpt}")
    hint_text = "\n".join(f"- {c.value}: {ls[0][:160]}" for c, ls in hints.items()) or "(none)"
    msgs = messages("triage", signal=_signal_text(state), hints=hint_text)
    out, usage = deps.llm.complete_json("triage", msgs, Triage, {"signal": sig})
    if not out.search_queries:
        out.search_queries = [sig.title]
    deps.emit("triage", {"kind": out.kind, "hypotheses": [h.category.value for h in out.hypotheses]})
    return {"triage": out, "usage": [usage], "iteration": 0,
            "trace": [{"node": "triage", "kind": out.kind, "hypotheses": [h.category.value for h in out.hypotheses],
                       "queries": out.search_queries}]}


def _retrieve(state: InvestigationState, deps: Deps, queries: list[str], node: str) -> dict:
    existing = list(state.get("kb_hits") or [])
    seen = set(state.get("kb_chunk_ids") or [])
    found = deps.retriever.search(queries, k=5 if not existing else 3, kinds=deps.kb_kinds, start_ref=len(existing) + 1, exclude=seen,
                                  exclude_docs={h.source_path for h in existing})
    hits = existing + [h for _, h in found]
    deps.emit(node, {"new_kb": [h.doc_title for _, h in found]})
    return {"kb_hits": hits, "kb_chunk_ids": list(seen | {cid for cid, _ in found}),
            "trace": [{"node": node, "queries": queries, "kb": [f"{h.ref} {h.doc_title}" for _, h in found]}]}


def retrieve(state: InvestigationState, deps: Deps) -> dict:
    return _retrieve(state, deps, state["triage"].search_queries, "retrieve")


def refine(state: InvestigationState, deps: Deps) -> dict:
    g = state.get("grade")
    queries = (g.new_queries if g and g.new_queries else []) or state["triage"].search_queries[:1]
    out = _retrieve(state, deps, queries, "refine")
    # newly suspected categories (from grading) become hypotheses for the next planning round
    t = state["triage"].model_copy(deep=True)
    known = {h.category for h in t.hypotheses}
    for a in (g.assessments if g else []):
        if a.support and a.category not in known:
            from ..models import Hypothesis
            t.hypotheses.append(Hypothesis(category=a.category, rationale="suggested by collected evidence"))
    out.update({"iteration": state.get("iteration", 0) + 1, "triage": t})
    return out


def plan_tools(state: InvestigationState, deps: Deps) -> dict:
    t: Triage = state["triage"]
    done = {c.key() for c in state.get("tool_calls", [])}
    budget = state["budget"]
    room = max(0, budget.max_tool_calls - len(state.get("tool_calls", [])))
    available = deps.tools.available()
    summary = "\n".join(f"- {e.ref} {e.tool} {json.dumps(e.args)} status={e.status} ({len(e.content)} chars)" for e in state.get("evidence", [])) or "(none)"
    msgs = messages("plan", signal=_signal_text(state), hypotheses=_hyp_text(t), kb=_kb_text(state),
                    evidence_summary=summary, done=", ".join(sorted(done)) or "(none)", tools=specs_text(available))
    out, usage = deps.llm.complete_json("plan", msgs, PlanOut, {"signal": state["signal"], "triage": t, "done": done, "tools": available})

    accepted, rejected = [], []
    for c in out.calls:
        if c.tool not in available:
            rejected.append({"tool": c.tool, "reason": "tool not available"})
            continue
        try:
            args = validate_call(c.tool, c.args, deps.job_allowlist, deps.container_allowlist)
        except ToolArgError as e:
            rejected.append({"tool": c.tool, "reason": str(e)})
            continue
        call = ToolCall(tool=c.tool, args=args, why=c.why)
        if call.key() in done or call.key() in {a.key() for a in accepted}:
            continue
        accepted.append(call)
    if not accepted:  # model asked for nothing usable and we still have no proof: fall back to the playbook
        for tool in PLAYBOOK.get(t.kind, PLAYBOOK["runtime"]):
            a = default_args(tool, state["signal"])
            if tool in available and a is not None:
                try:
                    call = ToolCall(tool=tool, args=validate_call(tool, a, deps.job_allowlist, deps.container_allowlist), why="fallback playbook")
                except ToolArgError:
                    continue
                if call.key() not in done:  # never repeat a call that already ran
                    accepted.append(call)
            if len(accepted) == 3:
                break
    accepted = accepted[: min(3, room)]
    deps.emit("plan_tools", {"calls": [f"{c.tool} {c.args}" for c in accepted]})
    return {"pending_calls": accepted, "usage": [usage],
            "trace": [{"node": "plan_tools", "calls": [c.model_dump() for c in accepted], "rejected": rejected}]}


def run_tools(state: InvestigationState, deps: Deps) -> dict:
    start = len(state.get("evidence", [])) + 1
    new: list[Evidence] = []
    for i, call in enumerate(state.get("pending_calls") or []):
        ref = f"E{start + i}"
        try:
            raw, status = deps.tools.run(call.tool, call.args)
            content = deps.redactor.redact(shrink(raw))
        except Exception as e:  # a broken tool must never crash the investigation
            content, status = f"tool error: {type(e).__name__}: {str(e)[:300]}", "error"
            content = deps.redactor.redact(content)
        new.append(Evidence(ref=ref, tool=call.tool, args=call.args, content=content, status=status, flags=detect_injection(content)))
    deps.emit("run_tools", {"evidence": [f"{e.ref} {e.tool} {e.status}" for e in new]})
    return {"evidence": new, "tool_calls": list(state.get("pending_calls") or []), "pending_calls": [], "new_evidence": len(new),
            "trace": [{"node": "run_tools", "evidence": [{"ref": e.ref, "tool": e.tool, "status": e.status, "flags": e.flags} for e in new]}]}


def grade(state: InvestigationState, deps: Deps) -> dict:
    evs = state.get("evidence", [])
    msgs = messages("grade", hypotheses=_hyp_text(state["triage"]), evidence=_evidence_text(evs))
    g, usage = deps.llm.complete_json("grade", msgs, Grade, {"triage": state["triage"], "evidence": evs})
    # Deterministic override: conclude only with >=1 supporting tool evidence that actually returned data.
    ok_refs = {e.ref for e in evs if e.status == "ok"}
    best = next((a for a in g.assessments if a.category == g.best_category), None)
    supported = bool(best and ok_refs.intersection(best.support))
    if g.decision == "conclude" and (g.confidence < 0.6 or not supported or g.best_category == Category.UNKNOWN):
        g.decision = "need_more"
    deps.emit("grade", {"best": g.best_category.value, "confidence": g.confidence, "decision": g.decision})
    return {"grade": g, "usage": [usage],
            "trace": [{"node": "grade", "best": g.best_category.value, "confidence": g.confidence, "decision": g.decision,
                       "missing": g.missing}]}


def write_report(state: InvestigationState, deps: Deps) -> dict:
    g: Grade = state["grade"]
    force_unknown = g.decision != "conclude" and (g.confidence < 0.5 or g.best_category == Category.UNKNOWN)
    instruction = ("The evidence was NOT sufficient. Set category to \"unknown\", explain what is missing, "
                   "list partial hypotheses under ruled_out and what a human should check next." if force_unknown else "")
    msgs = messages("report", signal=_signal_text(state), grade=g.model_dump_json(indent=1), kb=_kb_text(state),
                    evidence=_evidence_text(state.get("evidence", [])), unknown_instruction=instruction)
    rep, usage = deps.llm.complete_json("report", msgs, Report, {"signal": state["signal"], "grade": g,
                                                                 "evidence": state.get("evidence", []), "force_unknown": force_unknown})
    if force_unknown:
        rep.category = Category.UNKNOWN
    deps.emit("write_report", {"category": rep.category.value})
    return {"report": rep, "usage": [usage], "force_unknown": force_unknown,
            "trace": [{"node": "write_report", "category": rep.category.value, "force_unknown": force_unknown}]}
