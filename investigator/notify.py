"""Render reports (markdown, Slack) and send them."""
from __future__ import annotations

import logging
import re

import httpx

from .models import Claim, Evidence, KBHit, Report, Signal

log = logging.getLogger("investigator.notify")


def _claim_md(c: Claim) -> str:
    refs = ", ".join(c.evidence) or "no evidence"
    mark = "✅ verified" if c.verified else "⚠️ unverified"
    q = f"\n  > `{c.quote.strip()[:300]}`" if c.quote else ""
    return f"- {c.text} [{refs}] {mark if c.quote else ''}{q}"


def render_markdown(r: Report, signal: Signal, evidence: list[Evidence], kb: list[KBHit]) -> str:
    lines = [f"# {r.title or signal.title}", "",
             f"**Category:** `{r.category.value}` · **Confidence:** {r.confidence:.2f} ({r.confidence_label}) · **Source:** {signal.source}",
             "", r.summary, "", "## Root cause", _claim_md(r.root_cause)]
    if r.supporting:
        lines += ["", "## Supporting evidence", *[_claim_md(c) for c in r.supporting]]
    if r.ruled_out:
        lines += ["", "## Ruled out / weaker hypotheses", *[_claim_md(c) for c in r.ruled_out]]
    lines += ["", "## Suggested fix (not executed)", *[f"{i}. {s}" for i, s in enumerate(r.fix.steps, 1)]]
    if r.fix.commands:
        lines += ["", "```bash", *r.fix.commands, "```"]
    if r.unknowns:
        lines += ["", "## Unknowns", *[f"- {u}" for u in r.unknowns]]
    if r.injection_flags:
        lines += ["", "## ⚠️ Suspicious content in logs", *[f"- {f}" for f in r.injection_flags]]
    lines += ["", "## Evidence"]
    lines += [f"- **{e.ref}** `{e.tool}` {e.args} — {e.status}" for e in evidence]
    lines += [f"- **{h.ref}** runbook/incident: {h.doc_title} ({h.source_path})" for h in kb]
    return "\n".join(lines)


_MENTION = re.compile(r"<!(channel|here|everyone)>|@(channel|here|everyone)", re.I)


def slack_escape(text: str) -> str:
    text = _MENTION.sub("[mention removed]", text or "")
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def slack_payload(r: Report, signal: Signal, report_url: str) -> dict:
    emoji = {"high": ":red_circle:", "medium": ":large_orange_circle:", "low": ":white_circle:"}[r.confidence_label]
    quote = slack_escape((r.root_cause.quote or "")[:280])
    text = (f"{emoji} *{slack_escape(r.title or signal.title)}*\n"
            f"*Cause:* `{r.category.value}` (confidence {r.confidence:.2f})\n"
            f"{slack_escape(r.root_cause.text[:300])}\n" + (f"> {quote}\n" if quote else "") +
            "*Fix:* " + slack_escape("; ".join(r.fix.steps[:2])) + f"\n<{report_url}|Full report>")
    if r.injection_flags:
        text += "\n:warning: suspicious instructions found in logs (ignored)"
    return {"text": text}


def notify(settings, r: Report, signal: Signal, report_id: str) -> None:
    url = f"{settings.public_base_url}/ui/reports/{report_id}"
    log.info("report %s: %s (%.2f) %s", report_id, r.category.value, r.confidence, url)
    if settings.slack_webhook_url:
        try:
            httpx.post(settings.slack_webhook_url, json=slack_payload(r, signal, url), timeout=10)
        except httpx.HTTPError as e:
            log.warning("slack notify failed: %s", e)
