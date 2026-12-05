#!/usr/bin/env python3
"""Inject (and revert) realistic failures into the demo orders-api.

    python inject.py --list
    python inject.py oom --apply      # then redeploy:  IMAGE_TAG=... docker compose up -d
    python inject.py oom --revert

Only touches files inside demo_app/ and containers it starts itself. Never run against a real project.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
STATE = HERE / ".inject_state.json"
ENV = HERE / ".env"
OVERRIDE = HERE / "docker-compose.override.yml"

FAULTS: dict[str, dict] = {
    "missing_env":    {"category": "config.missing_env", "env_remove": ["DATABASE_URL"]},
    "bad_migration":  {"category": "db.migration_failed", "copy": {"faults/bad_migration/0002_customer_fk.sql": "migrations/0002_customer_fk.sql"}, "rebuild": True},
    "db_auth":        {"category": "db.auth_failed", "env_set": {"DATABASE_URL": "postgresql://orders:wrong-pass@orders-db:5432/orders"}},
    "redis_down":     {"category": "cache.redis_unreachable", "env_set": {"REDIS_URL": "redis://orders-cache:6379/0"}},
    "oom":            {"category": "resource.oom_killed", "env_set": {"LEAK_MB": "50"},
                       "override": "services:\n  api:\n    mem_limit: 96m\n", "note": "then call GET /orders a few times"},
    "port_conflict":  {"category": "deploy.port_conflict",
                       "apply_cmd": ["docker", "run", "-d", "--name", "port-blocker", "-p", "8000:80", "nginx:alpine"],
                       "revert_cmd": ["docker", "rm", "-f", "port-blocker"], "note": "then run the Jenkins deploy"},
    "bad_tag":        {"category": "deploy.image_pull_failed", "note": "deploy with IMAGE_TAG=does-not-exist (or skip the Push stage)"},
    "dep_conflict":   {"category": "build.dependency_conflict", "append": {"requirements.txt": "pydantic==1.9.0\n"}, "rebuild": True},
    "test_fail":      {"category": "build.test_failure", "copy": {"faults/test_fail/pricing.py": "app/pricing.py"}, "rebuild": True},
    "syntax_error":   {"category": "app.syntax_error", "copy": {"faults/syntax_error/reports.py": "app/reports.py"}, "rebuild": True},
    "crashloop":      {"category": "app.healthcheck_crashloop", "env_set": {"STARTUP_SLEEP": "60"}},
    "slow_endpoint":  {"category": "perf.latency_regression", "env_set": {"SLOW_MS": "2500"}, "note": "then load GET /orders"},
}


def read_env() -> list[str]:
    if not ENV.exists():
        shutil.copy(HERE / ".env.example", ENV)
    return ENV.read_text().splitlines()


def write_env(lines: list[str]) -> None:
    ENV.write_text("\n".join(lines) + "\n")


def apply(name: str) -> None:
    f = FAULTS[name]
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    if name in state:
        sys.exit(f"{name} is already applied; revert it first")
    backup: dict = {"env": ENV.read_text() if ENV.exists() else None, "files": {}, "created": []}
    lines = read_env()
    if f.get("env_remove"):
        lines = [l for l in lines if l.split("=", 1)[0] not in f["env_remove"]]
    for k, v in f.get("env_set", {}).items():
        lines = [l for l in lines if not l.startswith(k + "=")] + [f"{k}={v}"]
    write_env(lines)
    for src, dst in {**f.get("copy", {})}.items():
        d = HERE / dst
        if d.exists():
            backup["files"][dst] = d.read_text()
        else:
            backup["created"].append(dst)
        shutil.copy(HERE / src, d)
    for dst, text in f.get("append", {}).items():
        backup["files"][dst] = (HERE / dst).read_text()
        (HERE / dst).write_text(backup["files"][dst] + text)
    if f.get("override"):
        backup["created"].append(OVERRIDE.name)
        OVERRIDE.write_text(f["override"])
    if f.get("apply_cmd"):
        subprocess.run(f["apply_cmd"], check=False)
    state[name] = backup
    STATE.write_text(json.dumps(state, indent=1))
    print(f"applied {name} (true cause: {f['category']}).", "Rebuild the image." if f.get("rebuild") else "Redeploy.", f.get("note", ""))


def revert(name: str) -> None:
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    b = state.pop(name, None)
    if b is None:
        sys.exit(f"{name} is not applied")
    if b["env"] is not None:
        ENV.write_text(b["env"])
    for dst, text in b["files"].items():
        (HERE / dst).write_text(text)
    for dst in b["created"]:
        (HERE / dst).unlink(missing_ok=True)
    if FAULTS[name].get("revert_cmd"):
        subprocess.run(FAULTS[name]["revert_cmd"], check=False)
    STATE.write_text(json.dumps(state, indent=1))
    print(f"reverted {name}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("fault", nargs="?")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--apply", action="store_true")
    g.add_argument("--revert", action="store_true")
    g.add_argument("--list", action="store_true")
    a = p.parse_args()
    if a.list or not a.fault:
        for k, v in FAULTS.items():
            print(f"{k:<15} -> {v['category']}")
    elif a.fault not in FAULTS:
        sys.exit(f"unknown fault {a.fault}; use --list")
    elif a.revert:
        revert(a.fault)
    else:
        apply(a.fault)
