"""Index markdown runbooks and past incidents. Idempotent (sha256 per file)."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .chunker import chunk_markdown


def _title(text: str, path: Path) -> str:
    m = re.search(r"^#\s+(.+)$", text, re.M)
    return m.group(1).strip() if m else path.stem.replace("-", " ")


def ingest_dir(store, embedder, kb_dir: Path, reindex: bool = False, only: list[str] | None = None) -> dict:
    current = store.get_meta("embedder")
    if current and current != embedder.name and not reindex:
        raise RuntimeError(f"KB was built with embedder {current!r}; run ingest with --reindex to switch to {embedder.name!r}")
    store.set_meta("embedder", embedder.name)
    stats = {"documents": 0, "updated": 0, "chunks": 0, "removed": 0}
    for kind, sub in (("runbook", "runbooks"), ("incident", "incidents")):
        if only and kind not in only:
            continue
        folder = Path(kb_dir) / sub
        paths = sorted(folder.glob("*.md")) if folder.exists() else []
        keep = set()
        for p in paths:
            text = p.read_text()
            rel = f"{sub}/{p.name}"
            keep.add(rel)
            sha = hashlib.sha256((embedder.name + text).encode()).hexdigest()
            doc_id, changed = store.upsert_document(kind, rel, _title(text, p), sha, {})
            stats["documents"] += 1
            if not changed and not reindex:
                continue
            chunks = chunk_markdown(text, _title(text, p))
            vecs = embedder.embed([f"{c.heading}\n{c.content}" for c in chunks])
            store.replace_chunks(doc_id, [(c.ord, c.heading, c.content, v) for c, v in zip(chunks, vecs)])
            stats["updated"] += 1
            stats["chunks"] += len(chunks)
        stats["removed"] += store.delete_missing_documents(keep, kind)
    return stats


def add_incident_document(store, embedder, kb_dir: Path, name: str, markdown: str) -> Path:
    """Write a confirmed incident (from feedback) into kb/incidents and index it."""
    folder = Path(kb_dir) / "incidents"
    folder.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")[:80] or "incident"
    path = folder / f"{safe}.md"
    path.write_text(markdown)
    ingest_dir(store, embedder, kb_dir, only=["incident"])
    return path
