"""Turn webhook payloads into normalised Signals."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from pydantic import BaseModel

from .models import Signal


class JenkinsPayload(BaseModel):
    job: str
    build: int
    build_url: str | None = None
    result: str = "FAILURE"
    stage: str | None = None
    commit: str | None = None
    branch: str | None = None
    image_tag: str | None = None
    service: str | None = None
    container: str | None = None
    log_tail: str | None = None  # optional: last lines of the console


def parse_jenkins(p: dict[str, Any]) -> Signal:
    j = JenkinsPayload.model_validate(p)
    stage = j.stage or "unknown"
    kind = "deploy" if "deploy" in stage.lower() else "build"
    return Signal(
        source="jenkins", title=f"Jenkins {j.job} #{j.build} failed in stage '{stage}'",
        summary=f"result={j.result} branch={j.branch or '-'} commit={j.commit or '-'} image_tag={j.image_tag or '-'}",
        kind_hint=kind, job=j.job, build=j.build, build_url=j.build_url, stage=stage, service=j.service,
        container=j.container or j.service, commit=j.commit, branch=j.branch, image_tag=j.image_tag,
        dedupe_key=f"jenkins:{j.job}:{j.build}", raw_excerpt=(j.log_tail or "")[-3000:],
    )


def _ts(s: str | None) -> datetime:
    try:
        return datetime.fromisoformat((s or "").replace("Z", "+00:00"))
    except ValueError:
        return datetime.now(timezone.utc)


def parse_grafana(p: dict[str, Any]) -> list[Signal]:
    """One Signal per *firing* alert. Resolved notifications are ignored."""
    out = []
    common = p.get("commonLabels") or {}
    for a in p.get("alerts") or []:
        if a.get("status", p.get("status")) != "firing":
            continue
        labels = {**common, **(a.get("labels") or {})}
        ann = a.get("annotations") or {}
        start = _ts(a.get("startsAt"))
        name = labels.get("alertname", "alert")
        service = labels.get("service") or labels.get("job")
        text = f"{name} {ann.get('summary', '')}".lower()
        kind = "perf" if any(w in text for w in ("latency", "p95", "slow", "duration")) else "runtime"
        out.append(Signal(
            source="grafana", title=f"Grafana alert {name}" + (f" on {service}" if service else ""),
            summary=f"{ann.get('summary', '')} {ann.get('description', '')}".strip(), kind_hint=kind,
            service=service, container=labels.get("container") or service, alertname=name,
            window_start=start - timedelta(minutes=30), window_end=start + timedelta(minutes=5),
            dedupe_key=f"grafana:{a.get('fingerprint') or name}:{a.get('startsAt', '')}",
            raw_excerpt=str(a.get("valueString") or a.get("values") or "")[:1000],
        ))
    return out


def parse_manual(p: dict[str, Any]) -> Signal:
    p = dict(p)
    p.setdefault("source", "manual")
    p.setdefault("dedupe_key", f"manual:{datetime.now(timezone.utc).isoformat()}")
    return Signal.model_validate(p)
