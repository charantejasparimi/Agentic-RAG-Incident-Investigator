"""Postgres + pgvector store (HNSW vector index + GIN full-text index). Same interface as SqliteStore."""
from __future__ import annotations

import json
import uuid
from typing import Any

import numpy as np

SCHEMA = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS kb_meta(key text PRIMARY KEY, value text);
CREATE TABLE IF NOT EXISTS documents(id uuid PRIMARY KEY, kind text CHECK (kind IN ('runbook','incident')),
  source_path text UNIQUE, title text, sha256 text, metadata jsonb, created_at timestamptz DEFAULT now());
CREATE TABLE IF NOT EXISTS chunks(id bigserial PRIMARY KEY, document_id uuid REFERENCES documents ON DELETE CASCADE,
  ord int, heading text, content text, embedding vector(384),
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', coalesce(heading,'') || ' ' || content)) STORED);
CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS chunks_tsv_gin ON chunks USING gin (tsv);
CREATE TABLE IF NOT EXISTS incidents(id uuid PRIMARY KEY, source text, dedupe_key text UNIQUE, title text,
  payload jsonb, signal jsonb, received_at timestamptz DEFAULT now(), status text);
CREATE TABLE IF NOT EXISTS investigations(id uuid PRIMARY KEY, incident_id uuid REFERENCES incidents, mode text,
  provider text, model text, started_at timestamptz DEFAULT now(), finished_at timestamptz, iterations int, tool_calls int,
  prompt_tokens int, completion_tokens int, cost_usd numeric(10,6), status text, error text, trace jsonb);
CREATE TABLE IF NOT EXISTS evidence(id bigserial PRIMARY KEY, investigation_id uuid REFERENCES investigations, ref text,
  kind text, source text, args jsonb, content text, status text, flags jsonb, created_at timestamptz DEFAULT now(),
  UNIQUE(investigation_id, ref));
CREATE TABLE IF NOT EXISTS reports(id uuid PRIMARY KEY, investigation_id uuid UNIQUE REFERENCES investigations,
  category text, confidence real, is_unknown bool, body jsonb, markdown text, created_at timestamptz DEFAULT now());
CREATE TABLE IF NOT EXISTS feedback(id bigserial PRIMARY KEY, report_id uuid REFERENCES reports, correct bool,
  true_category text, note text, created_at timestamptz DEFAULT now());
"""


class PgStore:
    def __init__(self, dsn: str) -> None:
        import psycopg
        from psycopg.rows import dict_row

        self.conn = psycopg.connect(dsn, autocommit=True, row_factory=dict_row)
        self.init_schema()
        from pgvector.psycopg import register_vector

        register_vector(self.conn)

    def _x(self, sql: str, params: Any = None):
        return self.conn.execute(sql, params)

    def init_schema(self) -> None:
        self.conn.execute(SCHEMA)

    def get_meta(self, key):
        r = self._x("SELECT value FROM kb_meta WHERE key=%s", (key,)).fetchone()
        return r["value"] if r else None

    def set_meta(self, key, value):
        self._x("INSERT INTO kb_meta VALUES(%s,%s) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    def upsert_document(self, kind, source_path, title, sha, metadata):
        r = self._x("SELECT id, sha256 FROM documents WHERE source_path=%s", (source_path,)).fetchone()
        if r and r["sha256"] == sha:
            return str(r["id"]), False
        if r:
            self._x("UPDATE documents SET kind=%s, title=%s, sha256=%s, metadata=%s WHERE id=%s", (kind, title, sha, json.dumps(metadata), r["id"]))
            return str(r["id"]), True
        doc_id = str(uuid.uuid4())
        self._x("INSERT INTO documents(id, kind, source_path, title, sha256, metadata) VALUES(%s,%s,%s,%s,%s,%s)",
                (doc_id, kind, source_path, title, sha, json.dumps(metadata)))
        return doc_id, True

    def replace_chunks(self, doc_id, chunks):
        with self.conn.transaction():
            self._x("DELETE FROM chunks WHERE document_id=%s", (doc_id,))
            with self.conn.cursor() as cur:
                cur.executemany("INSERT INTO chunks(document_id, ord, heading, content, embedding) VALUES(%s,%s,%s,%s,%s)",
                                [(doc_id, o, h, c, np.asarray(e, dtype=np.float32)) for o, h, c, e in chunks])

    def delete_missing_documents(self, keep_paths, kind):
        rows = self._x("SELECT id, source_path FROM documents WHERE kind=%s", (kind,)).fetchall()
        gone = [r["id"] for r in rows if r["source_path"] not in keep_paths]
        for g in gone:
            self._x("DELETE FROM documents WHERE id=%s", (g,))
        return len(gone)

    def vector_search(self, qvec, k, kinds=None):
        rows = self._x(
            "SELECT c.id, 1 - (c.embedding <=> %s) AS score FROM chunks c JOIN documents d ON d.id=c.document_id "
            "WHERE (%s::text[] IS NULL OR d.kind = ANY(%s)) ORDER BY c.embedding <=> %s LIMIT %s",
            (np.asarray(qvec, dtype=np.float32), kinds, kinds, np.asarray(qvec, dtype=np.float32), k)).fetchall()
        return [(r["id"], float(r["score"])) for r in rows]

    def keyword_search(self, query, k, kinds=None):
        rows = self._x(
            "SELECT c.id, ts_rank_cd(c.tsv, q) AS score FROM chunks c JOIN documents d ON d.id=c.document_id, "
            "websearch_to_tsquery('english', %s) q WHERE c.tsv @@ q AND (%s::text[] IS NULL OR d.kind = ANY(%s)) "
            "ORDER BY score DESC LIMIT %s", (query, kinds, kinds, k)).fetchall()
        if not rows:  # websearch AND-semantics can be strict for long error lines; retry with OR
            terms = " or ".join(w for w in query.replace('"', " ").split() if w.isalnum())
            if terms:
                rows = self._x(
                    "SELECT c.id, ts_rank_cd(c.tsv, q) AS score FROM chunks c JOIN documents d ON d.id=c.document_id, "
                    "websearch_to_tsquery('english', %s) q WHERE c.tsv @@ q AND (%s::text[] IS NULL OR d.kind = ANY(%s)) "
                    "ORDER BY score DESC LIMIT %s", (terms, kinds, kinds, k)).fetchall()
        return [(r["id"], float(r["score"])) for r in rows]

    def get_chunks(self, ids):
        if not ids:
            return {}
        rows = self._x("SELECT c.id, c.heading, c.content, d.kind, d.title, d.source_path FROM chunks c "
                       "JOIN documents d ON d.id=c.document_id WHERE c.id = ANY(%s)", (list(ids),)).fetchall()
        return {r["id"]: dict(r) for r in rows}

    def count_chunks(self):
        return self._x("SELECT COUNT(*) AS n FROM chunks").fetchone()["n"]

    def create_incident(self, source, dedupe_key, title, payload, signal):
        r = self._x("SELECT id FROM incidents WHERE dedupe_key=%s", (dedupe_key,)).fetchone()
        if r:
            return str(r["id"]), False
        iid = str(uuid.uuid4())
        self._x("INSERT INTO incidents(id, source, dedupe_key, title, payload, signal, status) VALUES(%s,%s,%s,%s,%s,%s,'queued')",
                (iid, source, dedupe_key, title, json.dumps(payload, default=str), json.dumps(signal, default=str)))
        return iid, True

    def get_incident(self, incident_id):
        r = self._x("SELECT * FROM incidents WHERE id=%s", (incident_id,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["id"] = str(d["id"])
        return d

    def set_incident_status(self, incident_id, status):
        self._x("UPDATE incidents SET status=%s WHERE id=%s", (status, incident_id))

    def create_investigation(self, incident_id, mode, provider, model):
        inv = str(uuid.uuid4())
        self._x("INSERT INTO investigations(id, incident_id, mode, provider, model, status) VALUES(%s,%s,%s,%s,%s,'running')",
                (inv, incident_id, mode, provider, model))
        return inv

    def finish_investigation(self, inv, *, status, iterations=0, tool_calls=0, prompt_tokens=0, completion_tokens=0,
                             cost_usd=0.0, error=None, trace=None):
        self._x("UPDATE investigations SET finished_at=now(), status=%s, iterations=%s, tool_calls=%s, prompt_tokens=%s, "
                "completion_tokens=%s, cost_usd=%s, error=%s, trace=%s WHERE id=%s",
                (status, iterations, tool_calls, prompt_tokens, completion_tokens, cost_usd, error, json.dumps(trace, default=str), inv))

    def add_evidence(self, inv, ref, kind, source, args, content, status, flags):
        self._x("INSERT INTO evidence(investigation_id, ref, kind, source, args, content, status, flags) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) "
                "ON CONFLICT (investigation_id, ref) DO UPDATE SET content=excluded.content",
                (inv, ref, kind, source, json.dumps(args, default=str), content, status, json.dumps(flags)))

    def list_evidence(self, inv):
        return [dict(r) for r in self._x("SELECT * FROM evidence WHERE investigation_id=%s ORDER BY id", (inv,)).fetchall()]

    def save_report(self, inv, category, confidence, is_unknown, body, markdown):
        rid = str(uuid.uuid4())
        self._x("INSERT INTO reports(id, investigation_id, category, confidence, is_unknown, body, markdown) VALUES(%s,%s,%s,%s,%s,%s,%s)",
                (rid, inv, category, confidence, is_unknown, json.dumps(body, default=str), markdown))
        return rid

    def get_report(self, report_id):
        r = self._x(
            "SELECT r.*, i.mode, i.model, i.provider, i.incident_id, i.iterations, i.tool_calls, i.prompt_tokens, i.completion_tokens, "
            "i.cost_usd, i.started_at, i.finished_at, i.trace FROM reports r JOIN investigations i ON i.id=r.investigation_id WHERE r.id=%s",
            (report_id,)).fetchone()
        if not r:
            return None
        d = dict(r)
        for k in ("id", "investigation_id", "incident_id"):
            d[k] = str(d[k]) if d.get(k) else d.get(k)
        return d

    def list_reports(self, limit=50):
        rows = self._x(
            "SELECT r.id, r.category, r.confidence, r.is_unknown, r.created_at, coalesce(inc.title, r.body->>'title') AS title, i.mode, inc.source "
            "FROM reports r JOIN investigations i ON i.id=r.investigation_id LEFT JOIN incidents inc ON inc.id=i.incident_id "
            "ORDER BY r.created_at DESC LIMIT %s", (limit,)).fetchall()
        return [{**dict(r), "id": str(r["id"])} for r in rows]

    def report_for_incident(self, incident_id):
        r = self._x("SELECT r.id FROM reports r JOIN investigations i ON i.id=r.investigation_id WHERE i.incident_id=%s "
                    "ORDER BY r.created_at DESC LIMIT 1", (incident_id,)).fetchone()
        return str(r["id"]) if r else None

    def add_feedback(self, report_id, correct, true_category, note):
        self._x("INSERT INTO feedback(report_id, correct, true_category, note) VALUES(%s,%s,%s,%s)", (report_id, correct, true_category, note))
