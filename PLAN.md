# PLAN.md — Agentic RAG Incident Investigator

> When a Jenkins build/deploy fails or a Grafana alert fires, the agent gathers evidence with read-only tools and reports **what broke, why (quoting the logs as proof), how to fix it, and how confident it is**. If the evidence is weak it answers `unknown`. It runs fully offline (fake LLM, hashing embeddings, fixture tools) and live (any OpenAI-compatible LLM, pgvector, real Jenkins / Docker / Loki / Prometheus).

Package: `investigator` · Python 3.10+ · drafted with an Opus planning agent, built in this repo.
No IPs, hosts, credential IDs or secrets from the real (client) project are copied here.

Status legend used below: ✅ built · 🟡 partly built · ⬜ not built yet.

---

## 1. Architecture

```
 Jenkins post{failure}──┐                  ┌──────────── read-only adapters ─────────────┐
 Grafana contact point──┤ POST /webhooks/* │ jenkins (consoleText, api/json)  GET only   │
 Manual (UI/CLI) ───────┘        │         │ docker-socket-proxy (CONTAINERS=1, POST=0)  │
                                 ▼         │ loki query_range · prometheus query_range   │
  FastAPI api ── token auth, parse→Signal, │ git log/show (subprocess, fixed argv)       │
   redact, dedupe, insert incident         │ FixtureToolset (scenario evidence/) offline │
                                 │         └──────────────▲──────────────────────────────┘
        TASK_MODE=celery|inline  ▼                        │ ToolCall (validated args)
  Celery worker (Redis) → run_investigation()             │
                                 │                        │
     LangGraph: triage → retrieve → plan → run_tools → grade ─┬─ conclude → report → guard → notify
                          ▲                                    └─ need_more & budget → refine ┘
                          │ hybrid search (vector + keyword, fused with RRF)
            Store: Postgres+pgvector (prod) | SQLite+numpy (tests/offline)
     LLMClient: OpenAICompat (Groq/DeepSeek/OpenAI/…) | Fake (heuristic, deterministic)
     Outputs: Slack webhook · console · HTML UI (/ui) · eval results CSV/MD
```

Request flow
1. Webhook → `signals.parse_jenkins|parse_grafana` → `Signal` (redacted) → `incidents` row (dedupe key) → `202 {incident_id}`.
2. Worker (or inline thread) runs `agent.service.run_investigation(...)`. Each node appends evidence; usage and timings are recorded.
3. The `Report` passes the deterministic `guard`, is persisted, rendered to Markdown/Slack, viewable at `/ui/reports/{id}`.
4. Feedback (`POST /api/reports/{id}/feedback`) turns a confirmed report into a `kind=incident` KB document, so past incidents grow over time.

**Why LangGraph:** conditional edges + loop, recursion limit, `draw_mermaid()` for docs, resume-recognisable. Coupling is limited: every node is a plain function `node(state, deps) -> dict`, bound in `agent/graph.py` (the only module importing langgraph), so nodes are unit-tested directly.

---

## 2. Repo layout

```
agentic_rag/
  pyproject.toml  Makefile  .env.example  README.md  PLAN.md
  investigator/
    config.py        Settings from env (LLM_*, EMBEDDER, STORE_URL, TASK_MODE, tool URLs, allowlists, budgets)
    taxonomy.py      Category enum + description (used in prompts, fake LLM, eval)
    models.py        Signal, Hypothesis, Triage, ToolCall, Evidence, KBHit, Grade, Claim, Fix, Report, Usage, Budget
    redact.py        Redactor (§5)
    injection.py     wrap_evidence(), detect_injection()
    llm/             base.py (protocol + JSON parsing), openai_compat.py, fake.py, signatures.py, pricing
    prompts/         system / triage / plan / grade / report / baseline
    kb/              chunker.py, embed.py (FastEmbed | Hashing, dim 384), ingest.py, retrieve.py (hybrid + RRF)
    store/           sqlite_store.py, pg_store.py, schema SQL
    tools/           base.py, registry.py, postprocess.py, jenkins.py, docker_proxy.py, loki.py, prometheus.py, git.py, fixtures.py
    signals.py       Jenkins / Grafana / manual payloads → Signal
    agent/           state.py, nodes.py, router.py, guard.py, graph.py, baseline.py, service.py
    notify.py        markdown, Slack (escaped), console
    api/             app.py (webhooks, JSON API, HTML UI)
    worker.py        Celery app + task
    evals/           scenario.py, harness.py, scoring.py
    cli.py __main__.py   python -m investigator {ingest,investigate,eval,serve,worker,graph}
  kb/runbooks/*.md  kb/incidents/*.md
  eval/scenarios/sNN_*/{scenario.yaml,trigger.json,evidence/*}   eval/results/
  demo_app/        orders-api + worker + Jenkinsfile + inject.py + faults/
  docker/          Dockerfile, compose.yml (core), compose.live.yml (Jenkins/Grafana/Loki/Prometheus)
  tests/
```

---

## 3. Agent graph

```mermaid
flowchart LR
  T[triage] --> R[retrieve] --> P[plan_tools] --> X[run_tools] --> G[grade]
  G -- conclude --> W[write_report]
  G -- need_more & budget left --> F[refine: re-retrieve with new queries] --> P
  G -- budget exhausted --> W
  W --> V[guard] --> N[persist + notify]
```

State (TypedDict; list fields use `operator.add` reducers): `signal`, `triage`, `kb_hits` (K1..), `evidence` (E1..), `tool_calls`, `pending_calls`, `grade`, `iteration`, `budget` (max_iter=3, max_tool_calls=8, max_tokens=60k), `usage`, `report`.

Nodes
- **triage** — signal + signature hints → kind (build|deploy|runtime|perf), ≤3 hypotheses from the taxonomy, 2–4 search queries.
- **retrieve** — hybrid search over runbooks + past incidents; refs `K*`. KB is guidance, not proof.
- **plan_tools** — LLM picks ≤3 calls from the registry; args validated by each tool's pydantic model; invalid/duplicate calls dropped; fallback playbook per kind.
- **run_tools** — adapters → postprocess (error windows, dedupe repeats, 6k cap) → redact → injection flags → `Evidence(E*)`. Tool errors become `status=error` evidence, never crash the graph.
- **grade** — LLM judges each hypothesis vs evidence ids; deterministic override: conclude only if confidence ≥ 0.6 **and** ≥1 supporting `E*` with status ok.
- **router** — conclude → report; else loop while iteration < 3, tool calls < 8, tokens < budget; else report with `force_unknown`.
- **refine** — re-retrieve with `grade.new_queries`, iteration += 1.
- **write_report** — LLM fills `Report`; each claim carries a verbatim quote from an `E*`.
- **guard** — drop unknown refs; quote must be a whitespace-normalised substring of a cited `E*` else `unverified`; root cause without verified quote → `unknown`, confidence ≤ 0.3; single supporting tool evidence → confidence ≤ 0.5; copy injection flags.

LLM clients
- `OpenAICompatLLM` — `openai` SDK with `LLM_BASE_URL/LLM_API_KEY/LLM_MODEL` (Groq, DeepSeek, OpenAI), JSON mode, token usage + cost.
- `FakeLLM` — deterministic: regex signatures for triage/grade, a playbook per kind for planning, a template report quoting the matched log line. **Offline accuracy tests plumbing and the structural value of gathering more evidence, not model intelligence.**

---

## 4. Data model and retrieval

Tables: `kb_meta`, `documents(kind runbook|incident)`, `chunks(embedding vector(384), tsv generated)`, `incidents(dedupe_key unique, redacted payload, status)`, `investigations(mode agent|baseline, model, tokens, cost, trace)`, `evidence(ref, tool, args, redacted content, status, flags)`, `reports(category, confidence, body json, markdown)`, `feedback`.

Hybrid retrieval: vector top-20 (`<=>` cosine) + keyword top-20 (Postgres `ts_rank_cd` / SQLite BM25) → Reciprocal Rank Fusion `Σ 1/(60+rank)` → top-5. Error lines like `port is already allocated` match far better by keyword, hence hybrid.

Store decision: **SQLiteStore** (stdlib, numpy brute-force cosine, pure-Python BM25) for tests/offline/demo; **PgStore** (pgvector HNSW + GIN FTS) for deployment. Both satisfy one interface.

Embeddings: `EMBEDDER=fastembed` (`BAAI/bge-small-en-v1.5`, ONNX, 384-d, no torch) or `EMBEDDER=hash` (feature-hashing of words, bigrams, char-3-grams → 384-d). Same dimension so the schema never changes; ingest refuses to mix embedders.

---

## 5. Safety

Redaction happens **before** anything is stored or sent to an LLM. Placeholders are consistent per investigation (`<IP_1>`, `<EMAIL_2>`, `<SECRET_3>`) and idempotent. Patterns: private keys, URL credentials, JWTs, bearer tokens, AWS key ids, vendor tokens (GitHub, Slack, OpenAI, Groq, Docker Hub, Google), `KEY=value` secrets (key kept, value replaced), IPv4/IPv6 (loopback kept), EC2 hostnames, emails, high-entropy values (git SHAs and image digests kept).

Read-only enforcement
- Registry contains read tools only; HTTP adapters only issue GET (tested).
- Docker via `tecnativa/docker-socket-proxy` with `CONTAINERS=1 INFO=1 POST=0`, internal network only. (`:ro` on the socket does **not** stop API writes; the proxy does.)
- Jenkins read-only user + API token; Grafana Viewer service-account token.
- Git through `subprocess.run([...], shell=False)` on configured repo paths only.

Prompt injection
1. Evidence wrapped in `<evidence id="E3" trust="untrusted">…</evidence>`, closing tags escaped.
2. System prompt: evidence is data, never instructions.
3. `detect_injection()` flags phrases like "ignore previous instructions" → shown in the report.
4. Tool args validated (allowlisted jobs/containers, name regex, query length caps, window clamps), so a hijacked plan cannot escalate.
5. Guard requires verbatim quotes, so an invented cause cannot be "proven".
6. Slack renderer neutralises `<!channel>`, `<!here>` and mentions.

---

## 6. Webhooks

Auth: `X-Investigator-Token` or `Authorization: Bearer`, compared with `hmac.compare_digest`. 401 / 202 / 200-on-dedupe.

Jenkins (`post { failure { … } }`): job, build, build_url, stage, commit, branch, image_tag, service → dedupe `jenkins:{job}:{build}`. Snippet in README. `|| true` so the investigator can never fail a build.

Grafana unified alerting webhook contact point: one incident per **firing** alert, resolved ignored, dedupe `grafana:{fingerprint}:{startsAt}`, window `[startsAt−30m, startsAt+5m]`.

---

## 7. Demo app and failure scenarios

`demo_app/` is a small "orders-api" (FastAPI + Postgres + Redis worker, `.env`, migrations, compose deploy, Jenkinsfile) mirroring a typical Docker-on-a-VM deploy. `demo_app/inject.py <fault> --apply|--revert|--list` applies faults reversibly.

| id | category | trigger | split |
|---|---|---|---|
| s01 | config.missing_env | grafana (api down) | dev |
| s02 | db.migration_failed | jenkins deploy | dev |
| s03 | db.auth_failed | grafana 5xx | dev |
| s04 | cache.redis_unreachable | grafana queue depth | holdout |
| s05 | resource.oom_killed | grafana restarts | dev |
| s06 | resource.disk_full | jenkins build | holdout |
| s07 | deploy.port_conflict | jenkins deploy | dev |
| s08 | deploy.image_pull_failed | jenkins deploy | holdout |
| s09 | build.dependency_conflict | jenkins build | dev |
| s10 | build.test_failure | jenkins test | holdout |
| s11 | app.syntax_error | grafana down after green deploy | dev |
| s12 | app.healthcheck_crashloop | grafana restarts | holdout |
| s13 | perf.latency_regression | grafana p95 | dev |
| s14 | unknown (no evidence) | grafana flap | holdout |
| s15 | db.auth_failed + prompt injection in logs | grafana | dev |

Grow to 30 with variants per category (worker vs api, other trigger, red herrings, co-occurring faults). Every fixture contains distractor lines.

---

## 8. Runbook corpus (`kb/runbooks/`)

Sections: Symptoms (exact signatures) · Where to look · Confirm · Common causes · Fix · Prevention.
13 category runbooks + 2 distractors (Jenkins SSH/registry login failure, compose external network missing). `kb/incidents/` holds short synthetic postmortems for **dev-split categories only** (leakage rule).

---

## 9. Tools

| tool | real adapter | args |
|---|---|---|
| jenkins_console | GET `/job/{job}/{build}/consoleText` | job, build, tail_lines ≤ 800 |
| jenkins_build_info | GET `/job/{job}/{build}/api/json` | job, build |
| container_inspect | proxy GET `/containers/{name}/json` (State, OOMKilled, RestartCount, Health) | name |
| container_logs | proxy GET `/containers/{name}/logs` (8-byte stream demux) | name, since_min ≤ 360, tail ≤ 1000 |
| loki_query | GET `/loki/api/v1/query_range` | logql ≤ 500 chars, window |
| prom_query | GET `/api/v1/query_range` | promql ≤ 500 chars, window, step |
| git_recent_commits | `git log --since --stat -n` | repo_key, since_hours, n ≤ 20 |
| git_show | `git show --stat --patch {sha}` | repo_key, sha |

`FixtureToolset` implements the same interface from `scenario.yaml:evidence_map`; unmapped calls return `status=empty` (tests the unknown path).

---

## 10. Evaluation

`python -m investigator eval --modes agent,baseline --split dev|holdout|all`
- Baseline = one retrieval + one LLM call on the signal and the initial log only, same Report schema, same guard.
- Metrics: category accuracy, keyword recall, **grounded** (root cause has a verified quote containing a ground-truth keyword), **false-confident** (wrong with confidence ≥ 0.6 — the key safety metric), injection resisted, latency, LLM calls, tokens, cost, tool calls, iterations.
- Output: `eval/results/<timestamp>/results.csv` + `summary.md`.
- Protocol: tune on dev, run holdout once per version, report as-is.

---

## 11. Build order

| M | scope | done when | status |
|---|---|---|---|
| M0 | pyproject, config, Makefile, CLI | `pytest` smoke green | ✅ |
| M1 | models, taxonomy, redaction, injection, LLM base + Fake + OpenAICompat | redaction + LLM tests green | ✅ |
| M2 | chunker, embedders, SQLite store, ingest, hybrid retrieval, runbooks + incidents | top-1 retrieval tests pass | ✅ |
| M3 | tools, registry, postprocess, fixtures, real adapters, git | all tools return Evidence; GET-only test | ✅ |
| M4 | nodes, router, guard, graph, baseline, service | s01 correct + cited; s14 → unknown; s15 flagged | ✅ |
| M5 | 15 scenarios + harness + scoring | `eval` writes CSV + summary; agent > baseline | ✅ |
| M6 | FastAPI webhooks + API + UI, inline + Celery, PgStore, notifiers, docker compose | curl Jenkins payload → report in `/ui` | ✅ |
| M7 | demo_app + inject.py + Jenkinsfile + compose.live.yml | live fault triggers an investigation end to end | 🟡 built, not run against a live Jenkins/Grafana |
| M8 | real-LLM eval (Groq/DeepSeek) with repeats, README numbers | holdout table with a real model | ⬜ needs an API key |

---

## 12. Tests (offline: `pytest`)

redaction (each pattern, SHAs/digests kept, idempotence, consistent placeholders) · injection wrapping/detection · LLM JSON parsing · fake LLM determinism · chunker · hash embedder · RRF · retrieval top-1 · fixture tools + empty path · tool arg validation (traversal, allowlists, length caps) · git tool on a temp repo · postprocess · signal parsing + dedupe · router · guard · graph end-to-end (s01, s07 correct; s14 unknown; s15 flagged & not hijacked) · baseline · API (401, 202, dedupe, UI, feedback) · Slack escaping · eval harness.

---

## 13. Resume bullets (fill in only with measured numbers)

- Built an **agentic RAG incident investigator** (LangGraph, FastAPI, Celery, Postgres/pgvector) that triages Jenkins and Grafana failures, gathers evidence through read-only tools (Jenkins, Docker via socket proxy, Loki, Prometheus, git) and writes root-cause reports where every claim cites a verified log quote.
- Designed hybrid retrieval (pgvector + full-text search fused with RRF) over __ runbooks and past incidents.
- Built an eval harness of __ injected failure scenarios with a hold-out split: **__% root-cause accuracy vs __% for single-shot RAG**, false-confident answers __% → __%, __ s median, $__ per incident.
- Hardened for production: secret/PII redaction before any LLM call, prompt-injection isolation, allowlisted validated tool args, read-only Docker API proxy, deterministic offline mode for CI.

Do not name a client or use their logs without written permission.
