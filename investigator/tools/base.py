"""Tool specs and argument validation. Every tool is read-only."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field, ValidationError, field_validator

_NAME = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$")
_JOB = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.\-/ ]{0,127}$")


class JenkinsArgs(BaseModel):
    job: str
    build: int = Field(ge=1)
    tail_lines: int = Field(default=400, ge=10, le=800)

    @field_validator("job")
    @classmethod
    def _job(cls, v: str) -> str:
        if not _JOB.match(v) or ".." in v:
            raise ValueError("invalid job name")
        return v


class JenkinsInfoArgs(BaseModel):
    job: str
    build: int = Field(ge=1)

    @field_validator("job")
    @classmethod
    def _job(cls, v: str) -> str:
        return JenkinsArgs._job(v)


class ContainerArgs(BaseModel):
    name: str

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not _NAME.match(v):
            raise ValueError("invalid container name")
        return v


class ContainerLogsArgs(ContainerArgs):
    since_min: int = Field(default=60, ge=1, le=360)
    tail: int = Field(default=300, ge=10, le=1000)


class LokiArgs(BaseModel):
    logql: str = Field(max_length=500)
    minutes: int = Field(default=60, ge=1, le=360)
    limit: int = Field(default=200, ge=1, le=1000)


class PromArgs(BaseModel):
    promql: str = Field(max_length=500)
    minutes: int = Field(default=60, ge=5, le=360)
    step_s: int = Field(default=60, ge=15, le=900)


class GitCommitsArgs(BaseModel):
    repo_key: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,32}$")
    since_hours: int = Field(default=48, ge=1, le=336)
    n: int = Field(default=10, ge=1, le=20)


class GitShowArgs(BaseModel):
    repo_key: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,32}$")
    sha: str = Field(pattern=r"^[0-9a-f]{7,40}$")


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args: type[BaseModel]
    target: str  # which arg must be allowlisted: "job", "name" or ""


SPECS: dict[str, ToolSpec] = {s.name: s for s in [
    ToolSpec("jenkins_console", "Console log of a Jenkins build (tail + error windows).", JenkinsArgs, "job"),
    ToolSpec("jenkins_build_info", "Result, duration and commits (changeSets) of a Jenkins build.", JenkinsInfoArgs, "job"),
    ToolSpec("container_inspect", "Docker inspect summary: state, exit code, OOMKilled, restart count, health log, image.", ContainerArgs, "name"),
    ToolSpec("container_logs", "Recent stdout/stderr of a container.", ContainerLogsArgs, "name"),
    ToolSpec("loki_query", "LogQL range query over centralised logs (Loki).", LokiArgs, ""),
    ToolSpec("prom_query", "PromQL range query (Prometheus): returns min/max/last per series.", PromArgs, ""),
    ToolSpec("git_recent_commits", "Recent commits with changed files for a configured repo.", GitCommitsArgs, ""),
    ToolSpec("git_show", "Diff (truncated) of one commit in a configured repo.", GitShowArgs, ""),
]}


class ToolArgError(ValueError):
    pass


def validate_call(tool: str, args: dict[str, Any], job_allowlist: list[str], container_allowlist: list[str]) -> dict[str, Any]:
    spec = SPECS.get(tool)
    if not spec:
        raise ToolArgError(f"unknown tool {tool!r}")
    try:
        parsed = spec.args.model_validate(args or {}).model_dump()
    except ValidationError as e:
        raise ToolArgError(f"invalid args for {tool}: {e.errors()[0]['msg']}") from e
    if spec.target == "job" and job_allowlist and parsed["job"] not in job_allowlist:
        raise ToolArgError(f"job {parsed['job']!r} is not in JENKINS_JOB_ALLOWLIST")
    if spec.target == "name" and container_allowlist and parsed["name"] not in container_allowlist:
        raise ToolArgError(f"container {parsed['name']!r} is not in CONTAINER_ALLOWLIST")
    return parsed


def specs_text(names: list[str]) -> str:
    out = []
    for n in names:
        s = SPECS[n]
        props = {k: v.get("type", "any") for k, v in s.args.model_json_schema().get("properties", {}).items()}
        out.append(f"- {s.name}({', '.join(f'{k}: {t}' for k, t in props.items())}): {s.description}")
    return "\n".join(out)
