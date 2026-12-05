"""Plain single-shot RAG baseline: one retrieval + one LLM call on the signal and the initial log."""
from __future__ import annotations

from ..llm.signatures import match_lines
from ..models import Evidence, Report, Signal
from ..prompts import messages
from .guard import guard
from .nodes import _evidence_text


def run_baseline(signal: Signal, evidence: list[Evidence], deps) -> dict:
    first_lines = [ls[0] for e in evidence for ls in match_lines(e.content).values()][:2]
    queries = [signal.title, *first_lines]
    found = deps.retriever.search(queries, k=5, kinds=deps.kb_kinds)
    hits = [h for _, h in found]
    kb = "\n\n".join(f"[{h.ref}] ({h.kind}: {h.doc_title})\n{h.text[:1200]}" for h in hits) or "(none)"
    msgs = messages("baseline", signal=signal.model_dump_json(indent=1, exclude_none=True), kb=kb, evidence=_evidence_text(evidence))
    rep, usage = deps.llm.complete_json("baseline", msgs, Report, {"signal": signal, "evidence": evidence})
    rep, notes = guard(rep, evidence, hits)
    return {"report": rep, "usage": [usage], "evidence": evidence, "kb_hits": hits, "tool_calls": [],
            "iteration": 0, "trace": [{"node": "baseline", "kb": [h.doc_title for h in hits], "notes": notes}]}
