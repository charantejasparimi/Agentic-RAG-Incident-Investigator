"""Known log signatures per category.

Used as *hints* in the triage prompt for a real LLM, and as the whole brain of the
offline FakeLLM. Order matters: earlier categories are more specific root causes;
the last ones (crashloop, latency, test failure) are often symptoms of something else.
"""
from __future__ import annotations

import re

from ..taxonomy import Category as C

SIGNATURES: list[tuple[C, list[str]]] = [
    (C.DB_AUTH_FAILED, [r"password authentication failed for user", r'FATAL:\s+role "[^"]+" does not exist', r"Access denied for user"]),
    (C.DB_MIGRATION_FAILED, [r"alembic\S*.*(?:error|failed)", r'relation "[^"]+" does not exist', r"UndefinedTable", r"Can't locate revision", r"migration \S+ failed"]),
    (C.CONFIG_MISSING_ENV, [r"KeyError: '[A-Z][A-Z0-9_]+'", r"environment variable \S+ (?:is )?(?:not set|missing|required)", r"Field required \[type=missing", r"missing required (?:env|environment|config)"]),
    (C.CACHE_REDIS_UNREACHABLE, [r"Error \d+ connecting to \S+:6379", r"redis\.exceptions\.ConnectionError", r"ECONNREFUSED \S*:6379", r"Could not connect to Redis"]),
    (C.RESOURCE_OOM_KILLED, [r'"OOMKilled":\s*true', r"OOMKilled:\s*true", r"Out of memory: Killed process", r'"ExitCode":\s*137', r"exited with code 137"]),
    (C.RESOURCE_DISK_FULL, [r"no space left on device"]),
    (C.DEPLOY_PORT_CONFLICT, [r"port is already allocated", r"address already in use"]),
    (C.DEPLOY_IMAGE_PULL_FAILED, [r"manifest unknown", r"pull access denied", r"manifest for \S+ not found"]),
    (C.BUILD_DEPENDENCY_CONFLICT, [r"ResolutionImpossible", r"conflicting dependencies", r"ERESOLVE unable to resolve"]),
    (C.APP_SYNTAX_ERROR, [r"\bSyntaxError:", r"\bIndentationError:", r"\bModuleNotFoundError:", r"\bImportError:"]),
    (C.BUILD_TEST_FAILURE, [r"=+ \d+ failed", r"^FAILED tests/", r"Tests run: \d+, Failures: [1-9]"]),
    (C.PERF_LATENCY_REGRESSION, [r"slow request .* took \d{4,}ms", r"p95 latency \S+ (?:above|exceeds)", r"SLOW_MS"]),
    (C.APP_HEALTHCHECK_CRASHLOOP, [r'"Status":\s*"unhealthy"', r"health ?check (?:failed|timed out)", r"Health check exceeded timeout", r"is restarting"]),
]

_COMPILED = [(cat, [re.compile(p, re.I | re.M) for p in pats]) for cat, pats in SIGNATURES]
PRIORITY = {cat: i for i, (cat, _) in enumerate(SIGNATURES)}


def match_lines(text: str) -> dict[C, list[str]]:
    """Return {category: [matching full lines]} for a text."""
    out: dict[C, list[str]] = {}
    for cat, rxs in _COMPILED:
        for rx in rxs:
            for m in rx.finditer(text or ""):
                s = text.rfind("\n", 0, m.start()) + 1
                e = text.find("\n", m.end())
                line = text[s : e if e >= 0 else len(text)].strip()
                if line and line not in out.setdefault(cat, []):
                    out[cat].append(line)
    return {k: v for k, v in out.items() if v}


FIXES: dict[C, tuple[list[str], list[str]]] = {
    C.CONFIG_MISSING_ENV: (["Add the missing variable to the service's .env / secret store", "Redeploy and confirm the container starts", "Add a startup check that lists required variables"], ["docker compose config | grep <VAR>", "docker compose up -d <service>"]),
    C.DB_MIGRATION_FAILED: (["Inspect the failing migration revision", "Fix the migration (missing table/order) or roll back to the previous image", "Run migrations in a separate pre-deploy step"], ["alembic history | tail", "alembic downgrade -1"]),
    C.DB_AUTH_FAILED: (["Make the app's DB password in .env match the database user's password", "Restart the app container"], ["docker compose exec db psql -U <user> -c '\\du'"]),
    C.CACHE_REDIS_UNREACHABLE: (["Check REDIS_URL host/port and that the redis container is on the same network", "Restart the worker after Redis is reachable"], ["docker network inspect <network>", "docker compose exec api redis-cli -u $REDIS_URL ping"]),
    C.RESOURCE_OOM_KILLED: (["Raise mem_limit or fix the memory growth", "Look for the commit that increased memory use"], ["docker stats --no-stream", "docker inspect <container> --format '{{.State.OOMKilled}}'"]),
    C.RESOURCE_DISK_FULL: (["Free space on the build agent (old images, build cache, workspaces)", "Add a disk-usage alert"], ["df -h", "docker system df", "docker builder prune -f"]),
    C.DEPLOY_PORT_CONFLICT: (["Find and stop the process/container holding the port, or change the host port", "Make deploy remove the old container before starting the new one"], ["docker ps --format '{{.Names}} {{.Ports}}'", "sudo ss -ltnp | grep :<port>"]),
    C.DEPLOY_IMAGE_PULL_FAILED: (["Check that the image tag was pushed and the registry login works", "Redeploy with an existing tag"], ["docker manifest inspect <image>:<tag>"]),
    C.BUILD_DEPENDENCY_CONFLICT: (["Relax or align the conflicting version pins in requirements", "Rebuild with a lock file"], ["pip install -r requirements.txt --dry-run"]),
    C.BUILD_TEST_FAILURE: (["Read the failing test and the commit that changed it", "Fix the code or the test, then re-run the pipeline"], ["pytest -x <failing test>"]),
    C.APP_SYNTAX_ERROR: (["Fix the syntax/import error in the file named in the traceback", "Make CI import every module (python -m compileall) so this fails in CI, not prod"], ["python -m compileall app"]),
    C.APP_HEALTHCHECK_CRASHLOOP: (["Increase healthcheck start_period/timeout or fix the slow startup", "Check why startup is slow (migrations, external calls)"], ["docker inspect <container> --format '{{json .State.Health}}'"]),
    C.PERF_LATENCY_REGRESSION: (["Identify the commit that added the slow path and revert or optimise it", "Add a latency check to CI"], ["git revert <sha>"]),
    C.UNKNOWN: (["Check the service logs and metrics manually around the alert time"], []),
}
