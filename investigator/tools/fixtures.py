"""Offline toolset that answers tool calls from a scenario's recorded evidence files.

evidence_map in scenario.yaml:
  jenkins_console: evidence/console.txt                       # any args -> this file
  container_logs: {orders-api: evidence/api.log}              # keyed by the main arg (name / job)
  prom_query: {"http_request_duration": evidence/p95.txt, default: evidence/empty.txt}   # substring of query
Unmapped calls return status "empty" - like a real system with no data.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .base import SPECS

_MAIN_ARG = {"jenkins_console": "job", "jenkins_build_info": "job", "container_inspect": "name", "container_logs": "name",
             "loki_query": "logql", "prom_query": "promql", "git_recent_commits": "repo_key", "git_show": "sha"}


class FixtureToolset:
    def __init__(self, scenario_dir: Path, evidence_map: dict[str, Any]) -> None:
        self.dir = Path(scenario_dir)
        self.map = evidence_map or {}

    def available(self) -> list[str]:
        return list(SPECS)

    def _resolve(self, tool: str, args: dict[str, Any]) -> str | None:
        entry = self.map.get(tool)
        if entry is None:
            return None
        if isinstance(entry, str):
            return entry
        main = str(args.get(_MAIN_ARG.get(tool, ""), ""))
        if main in entry:
            return entry[main]
        for key, path in entry.items():
            if key != "default" and key in main:
                return path
        return entry.get("default")

    def run(self, tool: str, args: dict[str, Any]) -> tuple[str, str]:
        rel = self._resolve(tool, args)
        if not rel:
            return "no data returned", "empty"
        path = (self.dir / rel).resolve()
        if self.dir.resolve() not in path.parents:
            raise ValueError("fixture path escapes the scenario folder")
        text = path.read_text()
        return (text, "ok") if text.strip() else ("no data returned", "empty")
