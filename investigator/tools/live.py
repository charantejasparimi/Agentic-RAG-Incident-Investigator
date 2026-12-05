"""Real read-only adapters: Jenkins, Docker (through a socket proxy), Loki, Prometheus, git.

Every HTTP call goes through `_get`; there is no code path that sends POST/PUT/DELETE.
"""
from __future__ import annotations

import json
import struct
import subprocess
import time
from typing import Any

import httpx

from .base import SPECS


class LiveToolset:
    def __init__(self, settings, client: httpx.Client | None = None) -> None:
        self.s = settings
        self.http = client or httpx.Client(timeout=20, follow_redirects=False)

    # which tools are usable with the current configuration
    def available(self) -> list[str]:
        s = self.s
        enabled = {
            "jenkins_console": bool(s.jenkins_url), "jenkins_build_info": bool(s.jenkins_url),
            "container_inspect": bool(s.docker_proxy_url), "container_logs": bool(s.docker_proxy_url),
            "loki_query": bool(s.loki_url), "prom_query": bool(s.prometheus_url),
            "git_recent_commits": bool(s.git_repos), "git_show": bool(s.git_repos),
        }
        return [n for n in SPECS if enabled[n]]

    def _get(self, url: str, params: dict | None = None, auth: Any = None, headers: dict | None = None) -> httpx.Response:
        r = self.http.get(url, params=params, auth=auth, headers=headers)
        r.raise_for_status()
        return r

    def run(self, tool: str, args: dict[str, Any]) -> tuple[str, str]:
        """Return (content, status) where status is ok | empty."""
        fn = getattr(self, f"_{tool}")
        content = fn(**args)
        return (content, "ok") if content and content.strip() else ("no data returned", "empty")

    # --- Jenkins ---------------------------------------------------------------
    def _jauth(self):
        return (self.s.jenkins_user, self.s.jenkins_token) if self.s.jenkins_user else None

    def _job_path(self, job: str) -> str:
        return "/".join(f"job/{p}" for p in job.strip("/").split("/"))

    def _jenkins_console(self, job: str, build: int, tail_lines: int = 400) -> str:
        r = self._get(f"{self.s.jenkins_url}/{self._job_path(job)}/{build}/consoleText", auth=self._jauth())
        lines = r.text.splitlines()
        return "\n".join(lines[-tail_lines * 4:])  # postprocess keeps error windows + tail

    def _jenkins_build_info(self, job: str, build: int) -> str:
        tree = "result,duration,timestamp,changeSets[items[commitId,msg,author[fullName]]]"
        r = self._get(f"{self.s.jenkins_url}/{self._job_path(job)}/{build}/api/json", params={"tree": tree}, auth=self._jauth())
        return json.dumps(r.json(), indent=1)

    # --- Docker via docker-socket-proxy ------------------------------------------
    def _container_inspect(self, name: str) -> str:
        d = self._get(f"{self.s.docker_proxy_url}/containers/{name}/json").json()
        st = d.get("State", {})
        health = st.get("Health") or {}
        summary = {
            "Name": d.get("Name"), "Image": d.get("Config", {}).get("Image"),
            "State": {k: st.get(k) for k in ("Status", "Running", "Restarting", "OOMKilled", "ExitCode", "Error", "StartedAt", "FinishedAt")},
            "RestartCount": d.get("RestartCount"),
            "Health": {"Status": health.get("Status"), "FailingStreak": health.get("FailingStreak"),
                       "Log": [{"ExitCode": h.get("ExitCode"), "Output": (h.get("Output") or "")[:300]} for h in (health.get("Log") or [])[-3:]]},
            "Ports": d.get("HostConfig", {}).get("PortBindings"), "MemoryLimit": d.get("HostConfig", {}).get("Memory"),
        }
        return json.dumps(summary, indent=1)

    @staticmethod
    def demux(raw: bytes) -> str:
        """Docker multiplexed stream: 8-byte header (stream, 0,0,0, size uint32 BE) + payload."""
        out, i = [], 0
        if len(raw) >= 8 and raw[0] in (0, 1, 2) and raw[1:4] == b"\x00\x00\x00":
            while i + 8 <= len(raw):
                size = struct.unpack(">I", raw[i + 4 : i + 8])[0]
                out.append(raw[i + 8 : i + 8 + size])
                i += 8 + size
            return b"".join(out).decode("utf-8", "replace")
        return raw.decode("utf-8", "replace")  # TTY containers are not multiplexed

    def _container_logs(self, name: str, since_min: int = 60, tail: int = 300) -> str:
        params = {"stdout": 1, "stderr": 1, "timestamps": 1, "since": int(time.time()) - since_min * 60, "tail": tail}
        return self.demux(self._get(f"{self.s.docker_proxy_url}/containers/{name}/logs", params=params).content)

    # --- Grafana stack -----------------------------------------------------------
    def _ghead(self):
        return {"Authorization": f"Bearer {self.s.grafana_token}"} if self.s.grafana_token else None

    def _loki_query(self, logql: str, minutes: int = 60, limit: int = 200) -> str:
        end = time.time_ns()
        params = {"query": logql, "start": end - minutes * 60 * 10**9, "end": end, "limit": limit, "direction": "backward"}
        data = self._get(f"{self.s.loki_url}/loki/api/v1/query_range", params=params, headers=self._ghead()).json()
        lines = []
        for stream in data.get("data", {}).get("result", []):
            label = ",".join(f"{k}={v}" for k, v in stream.get("stream", {}).items() if k in ("container", "service", "job"))
            for ts, line in stream.get("values", []):
                lines.append((int(ts), f"[{label}] {line}"))
        return "\n".join(l for _, l in sorted(lines))

    def _prom_query(self, promql: str, minutes: int = 60, step_s: int = 60) -> str:
        end = time.time()
        params = {"query": promql, "start": end - minutes * 60, "end": end, "step": step_s}
        data = self._get(f"{self.s.prometheus_url}/api/v1/query_range", params=params, headers=self._ghead()).json()
        return format_prom(promql, data)

    # --- git ------------------------------------------------------------------
    def _git(self, repo_key: str, argv: list[str]) -> str:
        path = self.s.git_repos.get(repo_key)
        if not path:
            raise ValueError(f"unknown repo_key {repo_key!r}; configure GIT_REPOS")
        r = subprocess.run(["git", "-C", path, *argv], capture_output=True, text=True, timeout=20, shell=False)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip()[:500])
        return r.stdout

    def _git_recent_commits(self, repo_key: str, since_hours: int = 48, n: int = 10) -> str:
        return self._git(repo_key, ["log", f"--since={since_hours} hours ago", f"-n{n}", "--stat", "--date=iso",
                                    "--format=commit %h%nDate: %ad%nAuthor: %an%n%n    %s%n"])

    def _git_show(self, repo_key: str, sha: str) -> str:
        return self._git(repo_key, ["show", "--stat", "--patch", "--format=commit %h%nDate: %ad%n%n    %s%n", sha])[:8000]


def format_prom(promql: str, data: dict) -> str:
    res = data.get("data", {}).get("result", [])
    if not res:
        return ""
    out = [f"query: {promql}"]
    for s in res[:10]:
        vals = [float(v) for _, v in s.get("values", []) if v not in ("NaN", "+Inf", "-Inf")]
        if not vals:
            continue
        labels = ",".join(f"{k}={v}" for k, v in s.get("metric", {}).items())
        first_half, second_half = vals[: len(vals) // 2] or vals, vals[len(vals) // 2 :] or vals
        out.append(f"series {{{labels}}}: min={min(vals):.3f} max={max(vals):.3f} last={vals[-1]:.3f} "
                   f"avg_first_half={sum(first_half)/len(first_half):.3f} avg_second_half={sum(second_half)/len(second_half):.3f}")
    return "\n".join(out)
