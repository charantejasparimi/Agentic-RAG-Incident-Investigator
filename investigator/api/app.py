"""FastAPI app: webhooks (Jenkins, Grafana, manual), JSON API and a small HTML UI."""
from __future__ import annotations

import hmac
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape
from pydantic import BaseModel

from ..agent.service import process_incident, run_and_persist
from ..config import Settings
from ..kb.ingest import add_incident_document
from ..redact import Redactor
from ..runtime import Runtime, build_runtime
from ..signals import parse_grafana, parse_jenkins, parse_manual
from ..taxonomy import Category, parse_category

log = logging.getLogger("investigator.api")
_templates = Environment(loader=FileSystemLoader(Path(__file__).parent / "templates"), autoescape=select_autoescape(["html"]))
class Feedback(BaseModel):
    correct: bool
    true_category: str | None = None
    note: str | None = None


_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="investigate")


def create_app(settings: Settings | None = None, runtime: Runtime | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    rt = runtime or build_runtime(settings)
    app = FastAPI(title="Incident Investigator", version="0.1.0")
    app.state.rt = rt
    if not settings.webhook_token:
        log.warning("INVESTIGATOR_TOKEN is not set: webhooks accept requests from localhost only")

    def auth(request: Request) -> None:
        token = settings.webhook_token
        if not token:
            if request.client and request.client.host in {"127.0.0.1", "::1", "localhost", "testclient"}:
                return
            raise HTTPException(401, "set INVESTIGATOR_TOKEN to accept remote webhooks")
        given = request.headers.get("x-investigator-token") or request.headers.get("authorization", "").removeprefix("Bearer ").strip()
        if not hmac.compare_digest(given.encode(), token.encode()):
            raise HTTPException(401, "bad token")

    def dispatch(incident_id: str, background: BackgroundTasks) -> None:
        mode = settings.task_mode
        if mode == "celery":
            from ..worker import investigate_incident

            investigate_incident.delay(incident_id)
        elif mode == "sync":
            process_incident(rt, incident_id)
        else:
            background.add_task(lambda: _pool.submit(process_incident, rt, incident_id))

    def accept(signals, payload: dict, background: BackgroundTasks) -> JSONResponse:
        red = Redactor()
        out, status = [], 200
        for sig in signals:
            sig = sig.model_validate(red.redact_obj(sig.model_dump(mode="json")))
            iid, created = rt.store.create_incident(sig.source, sig.dedupe_key, sig.title, red.redact_obj(payload), sig.model_dump(mode="json"))
            out.append({"incident_id": iid, "duplicate": not created})
            if created:
                status = 202
                dispatch(iid, background)
        return JSONResponse({"incidents": out}, status_code=status)

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True, "kb_chunks": rt.store.count_chunks(), "llm": rt.llm.name, "task_mode": settings.task_mode}

    @app.post("/webhooks/jenkins", dependencies=[Depends(auth)])
    async def jenkins(request: Request, background: BackgroundTasks):
        payload = await request.json()
        if str(payload.get("result", "FAILURE")).upper() not in {"FAILURE", "UNSTABLE", "ABORTED"}:
            return JSONResponse({"ignored": "build did not fail"}, status_code=200)
        try:
            sig = parse_jenkins(payload)
        except Exception as e:
            raise HTTPException(422, f"bad Jenkins payload: {e}")
        return accept([sig], payload, background)

    @app.post("/webhooks/grafana", dependencies=[Depends(auth)])
    async def grafana(request: Request, background: BackgroundTasks):
        payload = await request.json()
        sigs = parse_grafana(payload)
        if not sigs:
            return JSONResponse({"ignored": "no firing alerts"}, status_code=200)
        return accept(sigs, payload, background)

    @app.post("/webhooks/manual", dependencies=[Depends(auth)])
    async def manual(request: Request, background: BackgroundTasks):
        payload = await request.json()
        return accept([parse_manual(payload)], payload, background)

    @app.get("/api/incidents/{incident_id}")
    def incident(incident_id: str) -> dict:
        inc = rt.store.get_incident(incident_id)
        if not inc:
            raise HTTPException(404)
        return {"id": inc["id"], "status": inc["status"], "title": inc["title"], "report_id": rt.store.report_for_incident(incident_id)}

    @app.get("/api/reports")
    def reports() -> list[dict]:
        return rt.store.list_reports()

    @app.get("/api/reports/{report_id}")
    def report(report_id: str) -> dict:
        r = rt.store.get_report(report_id)
        if not r:
            raise HTTPException(404)
        return {k: v for k, v in r.items() if k != "trace"} | {"trace": r.get("trace")}

    @app.post("/api/reports/{report_id}/feedback")
    def feedback(report_id: str, fb: Feedback) -> dict:
        r = rt.store.get_report(report_id)
        if not r:
            raise HTTPException(404)
        rt.store.add_feedback(report_id, fb.correct, fb.true_category, fb.note)
        cat = parse_category(fb.true_category) if fb.true_category else parse_category(r["category"])
        added = None
        if cat != Category.UNKNOWN and (fb.correct or fb.true_category):
            body = r["body"]
            md = (f"# Incident {date.today().isoformat()}: {body.get('title', '')}\n- category: {cat.value}\n"
                  f"- signature: `{(body.get('root_cause') or {}).get('quote') or ''}`\n- cause: {(body.get('root_cause') or {}).get('text', '')}\n"
                  f"- fix: {'; '.join((body.get('fix') or {}).get('steps', []))}\n" + (f"- note: {fb.note}\n" if fb.note else ""))
            added = str(add_incident_document(rt.store, rt.embedder, settings.kb_dir, f"{date.today()}-{cat.value}-{report_id[:8]}", md))
        return {"ok": True, "kb_document": added}

    @app.post("/api/scenarios/{scenario_id}/run")
    def run_scenario(scenario_id: str, mode: str = "agent") -> dict:
        """Demo: run a recorded scenario (fixture tools) through the full pipeline and store the report."""
        from ..evals.harness import initial_evidence, load_scenarios

        sc = load_scenarios(ids=[scenario_id])
        if not sc:
            raise HTTPException(404, "unknown scenario")
        s = sc[0]
        deps = rt.deps(tools=s.tools())
        init = initial_evidence(s, deps.redactor) if mode == "baseline" else None
        res = run_and_persist(rt.store, s.signal(), deps, rt.budget(), mode=mode, initial_evidence=init)
        return {"report_id": res.report_id, "category": res.report.category.value, "expected": s.category.value}

    # --- UI --------------------------------------------------------------------
    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse("/ui")

    @app.get("/ui", response_class=HTMLResponse, include_in_schema=False)
    def ui_list() -> str:
        from ..evals.harness import load_scenarios

        return _templates.get_template("list.html").render(reports=rt.store.list_reports(), scenarios=load_scenarios(),
                                                           llm=f"{rt.llm.name}/{rt.llm.model}")

    @app.get("/ui/reports/{report_id}", response_class=HTMLResponse, include_in_schema=False)
    def ui_report(report_id: str) -> str:
        r = rt.store.get_report(report_id)
        if not r:
            raise HTTPException(404)
        ev = rt.store.list_evidence(r["investigation_id"])
        return _templates.get_template("report.html").render(r=r, b=r["body"], evidence=ev, categories=[c.value for c in Category])

    return app
