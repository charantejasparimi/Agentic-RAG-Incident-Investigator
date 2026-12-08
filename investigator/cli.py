"""python -m investigator <command>"""
from __future__ import annotations

import argparse
import json
import sys

from .config import Settings


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="investigator", description="Agentic RAG incident investigator")
    sub = p.add_subparsers(dest="cmd", required=True)

    i = sub.add_parser("ingest", help="index kb/runbooks and kb/incidents")
    i.add_argument("--reindex", action="store_true")

    inv = sub.add_parser("investigate", help="investigate a scenario (offline) or a payload file (live tools)")
    inv.add_argument("--scenario", help="scenario id prefix, e.g. s05")
    inv.add_argument("--jenkins", help="Jenkins webhook JSON file")
    inv.add_argument("--grafana", help="Grafana webhook JSON file")
    inv.add_argument("--mode", default="agent", choices=["agent", "baseline"])
    inv.add_argument("--json", action="store_true", help="print the report as JSON")

    e = sub.add_parser("eval", help="run the evaluation harness")
    e.add_argument("--modes", default="agent,baseline")
    e.add_argument("--split", default="all", choices=["all", "dev", "holdout", "hard"])
    e.add_argument("--only", help="comma-separated scenario id prefixes")
    e.add_argument("--repeat", type=int, default=1)
    e.add_argument("--kb", default="all", choices=["all", "runbooks-only"])

    s = sub.add_parser("serve", help="run the API + UI")
    s.add_argument("--host", default="0.0.0.0")
    s.add_argument("--port", type=int, default=8000)

    sub.add_parser("worker", help="run the Celery worker (TASK_MODE=celery)")
    sub.add_parser("graph", help="print the LangGraph graph as mermaid")

    a = p.parse_args(argv)
    settings = Settings.from_env()

    if a.cmd == "ingest":
        from .kb.embed import build_embedder
        from .kb.ingest import ingest_dir
        from .store import build_store

        print(json.dumps(ingest_dir(build_store(settings.store_url), build_embedder(settings.embedder), settings.kb_dir, reindex=a.reindex)))
    elif a.cmd == "investigate":
        return _investigate(a, settings)
    elif a.cmd == "eval":
        from .evals.harness import run_eval

        out = run_eval(a.modes.split(","), a.split, settings, ids=a.only.split(",") if a.only else None,
                       kb_kinds=["runbook"] if a.kb == "runbooks-only" else None, repeat=a.repeat)
        print((out / "summary.md").read_text())
        print(f"results written to {out}")
    elif a.cmd == "serve":
        import uvicorn

        uvicorn.run("investigator.api.app:create_app", factory=True, host=a.host, port=a.port)
    elif a.cmd == "worker":
        from .worker import celery_app

        celery_app.worker_main(["worker", "--loglevel=INFO", "--concurrency=2"])
    elif a.cmd == "graph":
        from .agent.graph import mermaid

        print(mermaid())
    return 0


def _investigate(a, settings: Settings) -> int:
    from .agent.service import run_and_persist
    from .runtime import build_runtime
    from .signals import parse_grafana, parse_jenkins

    rt = build_runtime(settings)
    printer = (lambda node, info: print(f"  · {node:<12} {json.dumps(info, default=str)[:160]}", file=sys.stderr))
    if a.scenario:
        from .evals.harness import initial_evidence, load_scenarios

        sc = load_scenarios(ids=[a.scenario])
        if not sc:
            print(f"no scenario matching {a.scenario}", file=sys.stderr)
            return 2
        s = sc[0]
        deps = rt.deps(tools=s.tools(), on_event=printer)
        signal = s.signal()
        init = initial_evidence(s, deps.redactor) if a.mode == "baseline" else None
        print(f"scenario {s.id} (expected {s.category.value})", file=sys.stderr)
    else:
        payload = json.loads(open(a.jenkins or a.grafana).read())
        signal = parse_jenkins(payload) if a.jenkins else parse_grafana(payload)[0]
        deps = rt.deps(on_event=printer)
        init = None
    res = run_and_persist(rt.store, signal, deps, rt.budget(), mode=a.mode, initial_evidence=init)
    if a.json:
        print(res.report.model_dump_json(indent=2))
    else:
        print(rt.store.get_report(res.report_id)["markdown"])
        print(f"\n[{res.llm_calls} LLM calls, {res.tool_calls} tool calls, {res.iterations} iteration(s), "
              f"{res.prompt_tokens + res.completion_tokens} tokens, {res.latency_s}s]", file=sys.stderr)
    return 0
