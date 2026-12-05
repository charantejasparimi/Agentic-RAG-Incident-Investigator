"""Build the shared objects (store, embedder, retriever, LLM, tools) from Settings."""
from __future__ import annotations

from dataclasses import dataclass

from .agent.state import Deps
from .config import Settings
from .kb.embed import build_embedder
from .kb.ingest import ingest_dir
from .kb.retrieve import Retriever
from .llm.base import build_llm
from .models import Budget
from .redact import Redactor
from .store import build_store


@dataclass
class Runtime:
    settings: Settings
    store: object
    embedder: object
    retriever: Retriever
    llm: object

    def budget(self) -> Budget:
        s = self.settings
        return Budget(max_iterations=s.max_iterations, max_tool_calls=s.max_tool_calls, max_tokens=s.max_tokens)

    def deps(self, tools=None, on_event=None, kb_kinds: list[str] | None = None) -> Deps:
        if tools is None:
            from .tools.live import LiveToolset

            tools = LiveToolset(self.settings)
        s = self.settings
        return Deps(llm=self.llm, retriever=self.retriever, tools=tools, redactor=Redactor(),
                    job_allowlist=s.jenkins_job_allowlist, container_allowlist=s.container_allowlist,
                    kb_kinds=kb_kinds or ["runbook", "incident"], on_event=on_event)


def build_runtime(settings: Settings | None = None, ingest: bool = True, retriever_mode: str = "hybrid") -> Runtime:
    settings = settings or Settings.from_env()
    store = build_store(settings.store_url)
    embedder = build_embedder(settings.embedder)
    if ingest:
        ingest_dir(store, embedder, settings.kb_dir)
    return Runtime(settings, store, embedder, Retriever(store, embedder, retriever_mode), build_llm(settings))
