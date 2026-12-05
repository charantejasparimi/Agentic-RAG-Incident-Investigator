"""SQLite store: stdlib sqlite3 + numpy cosine + BM25. Used for tests, offline eval and small installs."""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from ..kb.bm25 import BM25

SCHEMA = """
CREATE TABLE IF NOT EXISTS kb_meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS documents(id TEXT PRIMARY KEY, kind TEXT CHECK (kind IN ('runbook','incident')),
  source_path TEXT UNIQUE, title TEXT, sha256 TEXT, metadata TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY AUTOINCREMENT, document_id TEXT REFERENCES documents(id) ON DELETE CASCADE,
  ord INTEGER, heading TEXT, content TEXT, embedding BLOB);
CREATE TABLE IF NOT EXISTS incidents(id TEXT PRIMARY KEY, source TEXT, dedupe_key TEXT UNIQUE, title TEXT,
  payload TEXT, signal TEXT, received_at TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS investigations(id TEXT PRIMARY KEY, incident_id TEXT REFERENCES incidents(id), mode TEXT,
  provider TEXT, model TEXT, started_at TEXT, finished_at TEXT, iterations INTEGER, tool_calls INTEGER,
  prompt_tokens INTEGER, completion_tokens INTEGER, cost_usd REAL, status TEXT, error TEXT, trace TEXT);
CREATE TABLE IF NOT EXISTS evidence(id INTEGER PRIMARY KEY AUTOINCREMENT, investigation_id TEXT REFERENCES investigations(id),
  ref TEXT, kind TEXT, source TEXT, args TEXT, content TEXT, status TEXT, flags TEXT, created_at TEXT,
  UNIQUE(investigation_id, ref));
CREATE TABLE IF NOT EXISTS reports(id TEXT PRIMARY KEY, investigation_id TEXT UNIQUE REFERENCES investigations(id),
  category TEXT, confidence REAL, is_unknown INTEGER, body TEXT, markdown TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS feedback(id INTEGER PRIMARY KEY AUTOINCREMENT, report_id TEXT REFERENCES reports(id),
  correct INTEGER, true_category TEXT, note TEXT, created_at TEXT);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class SqliteStore:
    def __init__(self, path: str = ":memory:") -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.lock = threading.RLock()
        self._bm25_cache: tuple[int, list, BM25] | None = None
        self.init_schema()

    def _x(self, sql: str, params: tuple | list = ()) -> sqlite3.Cursor:
        with self.lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur

    def init_schema(self) -> None:
        with self.lock:
            self.conn.executescript(SCHEMA)

    # --- KB ------------------------------------------------------------------
    def get_meta(self, key: str) -> str | None:
        r = self._x("SELECT value FROM kb_meta WHERE key=?", (key,)).fetchone()
        return r["value"] if r else None

    def set_meta(self, key: str, value: str) -> None:
        self._x("INSERT INTO kb_meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    def upsert_document(self, kind: str, source_path: str, title: str, sha: str, metadata: dict) -> tuple[str, bool]:
        r = self._x("SELECT id, sha256 FROM documents WHERE source_path=?", (source_path,)).fetchone()
        if r and r["sha256"] == sha:
            return r["id"], False
        if r:
            self._x("UPDATE documents SET kind=?, title=?, sha256=?, metadata=? WHERE id=?", (kind, title, sha, json.dumps(metadata), r["id"]))
            return r["id"], True
        doc_id = str(uuid.uuid4())
        self._x("INSERT INTO documents VALUES(?,?,?,?,?,?,?)", (doc_id, kind, source_path, title, sha, json.dumps(metadata), now()))
        return doc_id, True

    def replace_chunks(self, doc_id: str, chunks: list[tuple[int, str, str, np.ndarray]]) -> None:
        with self.lock:
            self.conn.execute("DELETE FROM chunks WHERE document_id=?", (doc_id,))
            self.conn.executemany(
                "INSERT INTO chunks(document_id, ord, heading, content, embedding) VALUES(?,?,?,?,?)",
                [(doc_id, o, h, c, np.asarray(e, dtype=np.float32).tobytes()) for o, h, c, e in chunks],
            )
            self.conn.commit()
        self._bm25_cache = None

    def delete_missing_documents(self, keep_paths: set[str], kind: str) -> int:
        rows = self._x("SELECT id, source_path FROM documents WHERE kind=?", (kind,)).fetchall()
        gone = [r["id"] for r in rows if r["source_path"] not in keep_paths]
        for g in gone:
            self._x("DELETE FROM documents WHERE id=?", (g,))
        if gone:
            self._bm25_cache = None
        return len(gone)

    def _all_chunks(self, kinds: list[str] | None):
        q = "SELECT c.id, c.heading, c.content, c.embedding, d.kind, d.title, d.source_path FROM chunks c JOIN documents d ON d.id=c.document_id"
        rows = self._x(q).fetchall()
        return [r for r in rows if not kinds or r["kind"] in kinds]

    def vector_search(self, qvec: np.ndarray, k: int, kinds: list[str] | None = None) -> list[tuple[int, float]]:
        rows = self._all_chunks(kinds)
        if not rows:
            return []
        mat = np.stack([np.frombuffer(r["embedding"], dtype=np.float32) for r in rows])
        sims = mat @ np.asarray(qvec, dtype=np.float32)
        idx = np.argsort(-sims)[:k]
        return [(rows[i]["id"], float(sims[i])) for i in idx]

    def keyword_search(self, query: str, k: int, kinds: list[str] | None = None) -> list[tuple[int, float]]:
        rows = self._all_chunks(None)
        if not rows:
            return []
        if self._bm25_cache is None or self._bm25_cache[0] != len(rows):
            self._bm25_cache = (len(rows), rows, BM25([f"{r['heading']} {r['content']}" for r in rows]))
        _, rows, bm = self._bm25_cache
        scores = bm.scores(query)
        ranked = sorted(range(len(rows)), key=lambda i: -scores[i])
        out = [(rows[i]["id"], scores[i]) for i in ranked if scores[i] > 0 and (not kinds or rows[i]["kind"] in kinds)]
        return out[:k]

    def get_chunks(self, ids: list[int]) -> dict[int, dict]:
        if not ids:
            return {}
        q = ("SELECT c.id, c.heading, c.content, d.kind, d.title, d.source_path FROM chunks c JOIN documents d ON d.id=c.document_id "
             f"WHERE c.id IN ({','.join('?' * len(ids))})")
        return {r["id"]: dict(r) for r in self._x(q, ids).fetchall()}

    def count_chunks(self) -> int:
        return self._x("SELECT COUNT(*) AS n FROM chunks").fetchone()["n"]

    # --- incidents / investigations -------------------------------------------
    def create_incident(self, source: str, dedupe_key: str, title: str, payload: dict, signal: dict) -> tuple[str, bool]:
        r = self._x("SELECT id FROM incidents WHERE dedupe_key=?", (dedupe_key,)).fetchone()
        if r:
            return r["id"], False
        iid = str(uuid.uuid4())
        self._x("INSERT INTO incidents VALUES(?,?,?,?,?,?,?,?)",
                (iid, source, dedupe_key, title, json.dumps(payload, default=str), json.dumps(signal, default=str), now(), "queued"))
        return iid, True

    def get_incident(self, incident_id: str) -> dict | None:
        r = self._x("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["payload"], d["signal"] = json.loads(d["payload"]), json.loads(d["signal"])
        return d

    def set_incident_status(self, incident_id: str, status: str) -> None:
        self._x("UPDATE incidents SET status=? WHERE id=?", (status, incident_id))

    def create_investigation(self, incident_id: str | None, mode: str, provider: str, model: str) -> str:
        inv = str(uuid.uuid4())
        self._x("INSERT INTO investigations(id, incident_id, mode, provider, model, started_at, status) VALUES(?,?,?,?,?,?,?)",
                (inv, incident_id, mode, provider, model, now(), "running"))
        return inv

    def finish_investigation(self, inv: str, *, status: str, iterations: int = 0, tool_calls: int = 0, prompt_tokens: int = 0,
                             completion_tokens: int = 0, cost_usd: float = 0.0, error: str | None = None, trace: Any = None) -> None:
        self._x("UPDATE investigations SET finished_at=?, status=?, iterations=?, tool_calls=?, prompt_tokens=?, completion_tokens=?, "
                "cost_usd=?, error=?, trace=? WHERE id=?",
                (now(), status, iterations, tool_calls, prompt_tokens, completion_tokens, cost_usd, error, json.dumps(trace, default=str), inv))

    def add_evidence(self, inv: str, ref: str, kind: str, source: str, args: dict, content: str, status: str, flags: list[str]) -> None:
        self._x("INSERT OR REPLACE INTO evidence(investigation_id, ref, kind, source, args, content, status, flags, created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (inv, ref, kind, source, json.dumps(args, default=str), content, status, json.dumps(flags), now()))

    def list_evidence(self, inv: str) -> list[dict]:
        rows = self._x("SELECT * FROM evidence WHERE investigation_id=? ORDER BY id", (inv,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["args"], d["flags"] = json.loads(d["args"]), json.loads(d["flags"])
            out.append(d)
        return out

    def save_report(self, inv: str, category: str, confidence: float, is_unknown: bool, body: dict, markdown: str) -> str:
        rid = str(uuid.uuid4())
        self._x("INSERT INTO reports VALUES(?,?,?,?,?,?,?,?)", (rid, inv, category, confidence, int(is_unknown), json.dumps(body, default=str), markdown, now()))
        return rid

    def get_report(self, report_id: str) -> dict | None:
        r = self._x(
            "SELECT r.*, i.mode, i.model, i.provider, i.incident_id, i.iterations, i.tool_calls, i.prompt_tokens, i.completion_tokens, "
            "i.cost_usd, i.started_at, i.finished_at, i.trace FROM reports r JOIN investigations i ON i.id=r.investigation_id WHERE r.id=?",
            (report_id,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["body"] = json.loads(d["body"])
        d["trace"] = json.loads(d["trace"]) if d["trace"] else None
        return d

    def list_reports(self, limit: int = 50) -> list[dict]:
        rows = self._x(
            "SELECT r.id, r.category, r.confidence, r.is_unknown, r.created_at, r.body, i.mode, inc.title, inc.source "
            "FROM reports r JOIN investigations i ON i.id=r.investigation_id LEFT JOIN incidents inc ON inc.id=i.incident_id "
            "ORDER BY r.created_at DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["title"] = d["title"] or json.loads(d["body"]).get("title")
            d.pop("body")
            out.append(d)
        return out

    def report_for_incident(self, incident_id: str) -> str | None:
        r = self._x("SELECT r.id FROM reports r JOIN investigations i ON i.id=r.investigation_id WHERE i.incident_id=? ORDER BY r.created_at DESC LIMIT 1",
                    (incident_id,)).fetchone()
        return r["id"] if r else None

    def add_feedback(self, report_id: str, correct: bool, true_category: str | None, note: str | None) -> None:
        self._x("INSERT INTO feedback(report_id, correct, true_category, note, created_at) VALUES(?,?,?,?,?)",
                (report_id, int(correct), true_category, note, now()))
