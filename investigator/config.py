"""Settings read from environment variables (and an optional .env file)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip()
        if v[:1] in "\"'" and v[:1] and v.count(v[0]) >= 2:
            v = v[1 : v.index(v[0], 1)]
        else:
            v = v.split(" #", 1)[0].strip()
        os.environ.setdefault(k.strip(), v)


def _list(name: str) -> list[str]:
    raw = os.getenv(name, "").split(" #", 1)[0]
    return [x.strip() for x in raw.split(",") if x.strip() and not x.strip().startswith("#")]


def _f(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


@dataclass
class Settings:
    # LLM
    llm_provider: str = "fake"  # fake | openai_compat
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = "llama-3.3-70b-versatile"
    llm_json_mode: bool = True
    llm_extra_headers: dict = field(default_factory=dict)
    llm_reasoning_effort: str = ""
    llm_price_in_per_mtok: float = 0.0
    llm_price_out_per_mtok: float = 0.0
    # Retrieval / storage
    embedder: str = "hash"  # hash | fastembed
    store_url: str = "sqlite:///data/investigator.db"  # or postgresql://...
    kb_dir: Path = ROOT / "kb"
    # Execution
    task_mode: str = "inline"  # inline | celery
    redis_url: str = "redis://localhost:6379/0"
    webhook_token: str = ""
    # Tools (real adapters). Empty URL = tool disabled.
    tool_mode: str = "live"  # live | fixture
    jenkins_url: str = ""
    jenkins_user: str = ""
    jenkins_token: str = ""
    jenkins_job_allowlist: list[str] = field(default_factory=list)
    docker_proxy_url: str = ""
    docker_ssh_host: str = ""  # SSH alias; read-only `docker inspect` / `docker logs` only
    container_allowlist: list[str] = field(default_factory=list)
    loki_url: str = ""
    prometheus_url: str = ""
    grafana_token: str = ""
    git_repos: dict[str, str] = field(default_factory=dict)  # key -> path
    # Budgets
    max_iterations: int = 3
    max_tool_calls: int = 8
    max_tokens: int = 60_000
    # Notifications
    slack_webhook_url: str = ""
    public_base_url: str = "http://localhost:8000"

    @classmethod
    def from_env(cls) -> "Settings":
        _load_dotenv(Path(os.getenv("INVESTIGATOR_ENV_FILE", ROOT / ".env")))
        repos = {}
        for item in _list("GIT_REPOS"):  # key=path,key2=path2
            if "=" in item:
                k, v = item.split("=", 1)
                repos[k.strip()] = v.strip()
        return cls(
            llm_provider=os.getenv("LLM_PROVIDER", "fake"),
            llm_base_url=os.getenv("LLM_BASE_URL", ""),
            llm_api_key=os.getenv("LLM_API_KEY", ""),
            llm_model=os.getenv("LLM_MODEL", cls.llm_model),
            llm_json_mode=os.getenv("LLM_JSON_MODE", "true").lower() != "false",
            llm_extra_headers=dict(x.split("=", 1) for x in _list("LLM_EXTRA_HEADERS") if "=" in x),
            llm_reasoning_effort=os.getenv("LLM_REASONING_EFFORT", ""),
            llm_price_in_per_mtok=_f("LLM_PRICE_IN_PER_MTOK", 0.0),
            llm_price_out_per_mtok=_f("LLM_PRICE_OUT_PER_MTOK", 0.0),
            embedder=os.getenv("EMBEDDER", "hash"),
            store_url=os.getenv("STORE_URL", cls.store_url),
            kb_dir=Path(os.getenv("KB_DIR", ROOT / "kb")),
            task_mode=os.getenv("TASK_MODE", "inline"),
            redis_url=os.getenv("REDIS_URL", cls.redis_url),
            webhook_token=os.getenv("INVESTIGATOR_TOKEN", ""),
            tool_mode=os.getenv("TOOL_MODE", "live"),
            jenkins_url=os.getenv("JENKINS_URL", "").rstrip("/"),
            jenkins_user=os.getenv("JENKINS_USER", ""),
            jenkins_token=os.getenv("JENKINS_TOKEN", ""),
            jenkins_job_allowlist=_list("JENKINS_JOB_ALLOWLIST"),
            docker_proxy_url=os.getenv("DOCKER_PROXY_URL", "").rstrip("/"),
            docker_ssh_host=os.getenv("DOCKER_SSH_HOST", ""),
            container_allowlist=_list("CONTAINER_ALLOWLIST"),
            loki_url=os.getenv("LOKI_URL", "").rstrip("/"),
            prometheus_url=os.getenv("PROMETHEUS_URL", "").rstrip("/"),
            grafana_token=os.getenv("GRAFANA_TOKEN", ""),
            git_repos=repos,
            max_iterations=int(os.getenv("MAX_ITERATIONS", 3)),
            max_tool_calls=int(os.getenv("MAX_TOOL_CALLS", 8)),
            max_tokens=int(os.getenv("MAX_TOKENS", 60_000)),
            slack_webhook_url=os.getenv("SLACK_WEBHOOK_URL", ""),
            public_base_url=os.getenv("PUBLIC_BASE_URL", cls.public_base_url).rstrip("/"),
        )
