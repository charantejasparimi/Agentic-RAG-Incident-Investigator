"""Deterministic post-checks on a report. The LLM cannot talk its way past these."""
from __future__ import annotations

import re

from ..models import Claim, Evidence, KBHit, Report, confidence_label
from ..taxonomy import Category

_WS = re.compile(r"\s+")


def _norm(s: str) -> str:
    return _WS.sub(" ", s or "").strip().lower()


def _check_claim(c: Claim, valid: set[str], ev_by_ref: dict[str, Evidence]) -> Claim:
    refs = [r for r in c.evidence if r in valid]
    verified = False
    if c.quote and len(_norm(c.quote)) >= 8:
        q = _norm(c.quote)
        verified = any(r in ev_by_ref and ev_by_ref[r].status == "ok" and q in _norm(ev_by_ref[r].content) for r in refs)
    return Claim(text=c.text, evidence=refs, quote=c.quote, verified=verified)


def guard(report: Report, evidence: list[Evidence], kb_hits: list[KBHit]) -> tuple[Report, list[str]]:
    notes: list[str] = []
    ev_by_ref = {e.ref: e for e in evidence}
    valid = set(ev_by_ref) | {h.ref for h in kb_hits}
    r = report.model_copy(deep=True)

    r.root_cause = _check_claim(r.root_cause, valid, ev_by_ref)
    r.supporting = [_check_claim(c, valid, ev_by_ref) for c in r.supporting]
    r.ruled_out = [_check_claim(c, valid, ev_by_ref) for c in r.ruled_out]
    for c in [report.root_cause, *report.supporting]:
        bad = [x for x in c.evidence if x not in valid]
        if bad:
            notes.append(f"dropped unknown evidence refs {bad}")

    conf = max(0.0, min(1.0, r.confidence))
    if r.category != Category.UNKNOWN:
        if not r.root_cause.verified:
            notes.append("root cause quote not found verbatim in cited tool evidence -> unknown")
            r.unknowns.append(f"Suspected {r.category.value}, but no log line proving it could be verified.")
            r.category = Category.UNKNOWN
            conf = min(conf, 0.3)
        else:
            proof = {x for c in [r.root_cause, *r.supporting] if c.verified for x in c.evidence if x.startswith("E")}
            if len(proof) < 2 and conf > 0.5:
                notes.append("only one tool evidence supports the root cause -> confidence capped at 0.5")
                conf = 0.5
    else:
        conf = min(conf, 0.3)
    r.confidence = round(conf, 2)
    r.confidence_label = confidence_label(r.confidence)
    flags = sorted({f"{e.ref}: {f}" for e in evidence for f in e.flags})
    r.injection_flags = sorted(set(r.injection_flags) | set(flags))
    if flags:
        notes.append("possible prompt injection found in evidence; treated as data")
    return r, notes
