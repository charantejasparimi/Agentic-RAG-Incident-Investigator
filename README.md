# Incident Investigator: an agentic RAG on-call assistant for Jenkins, Docker and Grafana

When a Jenkins build fails or a Grafana alert fires, this service investigates on its own and posts a report:

- **What broke and why.** It names a failure category and quotes the log line that proves it.
- **Evidence for every claim.** Each claim cites the tool output it came from (`E1`, `E2`, …). A deterministic guard checks each quote against that output word for word.
- **A suggested fix** (steps and commands for a human to run). The agent never runs anything itself.
- **A confidence score, and an honest `unknown`.** If the evidence does not support a cause, it says so instead of guessing.

**Stack:** Python · LangGraph · FastAPI · Celery · PostgreSQL + pgvector · Docker · any OpenAI-compatible LLM · Jenkins · Grafana/Loki/Prometheus

## Results at a glance

Measured on 17 recorded failure scenarios, **3 runs each** with a real model (`deepseek-v4.1-flash`):

| | Agent | Single-shot RAG baseline |
|---|---|---|
| Correct root cause, every run | **17 / 17** | 14 / 17 |
| Held-out scenarios (8) | **100%** | 75% |
| Evidence-grounded answers | 90% | 82% |
| Wrong answers with confidence ≥ 0.6 | **0%** | 0% |
| Median time per incident | 9.9 s | 5.0 s |
| Tokens per incident | ~9.8k | ~5.5k |

The agent wins where the cause is not in the first log you would open: an OOM kill visible only in `docker inspect`, and an error hidden behind a generic smoke-test failure. It costs about twice the tokens and time. See [Evaluation](#evaluation) for the method, the limits, and a harder 15-scenario set built to break it.

## Architecture

```
 Jenkins post{failure} ─┐                        read-only tools
 Grafana alert ─────────┼─► FastAPI webhook ──►  ├─ Jenkins consoleText / build info
 UI / CLI ──────────────┘   (auth, redact,       ├─ Docker inspect + logs (socket proxy POST=0, or fixed read-only ssh commands)
                             dedupe) ─► Celery   ├─ Loki (LogQL) · Prometheus (PromQL)
                                         │       └─ git log / show
                                         ▼               ▲
   LangGraph: triage → retrieve → plan_tools → run_tools → grade ─┬─► write_report → guard → Slack / UI
                         ▲  (hybrid RAG over runbooks             │
                         │   + past incidents, pgvector + FTS)    │
                         └──────────── refine (need more evidence, within budget) ◄┘
```

```mermaid
graph TD
  triage --> retrieve --> plan_tools --> run_tools --> grade
  grade -.conclude / budget used.-> write_report --> guard --> done([report])
  grade -.need more evidence.-> refine --> plan_tools
```

**Design choices worth knowing**
- **Agentic, not one-shot.** The agent retrieves runbooks and past incidents, then decides which read-only tools to call, grades the evidence, and loops (max 3 rounds, 8 tool calls, 60k tokens).
- **Hybrid retrieval.** pgvector (HNSW) cosine search and Postgres full-text search, merged with Reciprocal Rank Fusion. Exact error lines match by keyword, paraphrases by vector.
- **Tool use via validated JSON, not the provider's function-calling API.** The model returns `{"calls":[{"tool":..., "args":...}]}`. My code validates every call (allowlisted containers and jobs, name patterns, length and time-window limits), drops duplicates, runs them, and feeds the results back. The model never executes anything, and it works with any OpenAI-compatible model.
- **Verification is code, not a prompt.** A root cause without a verbatim quote from tool evidence becomes `unknown` (confidence ≤ 0.3). A cause backed by one tool output is capped at 0.5.
- **Two storage backends behind one interface:** Postgres + pgvector for deployment, SQLite + numpy for tests and offline runs.

| | Plain RAG (the baseline) | This agent |
|---|---|---|
| Input | the alert plus the one log you would open first | the alert |
| Retrieval | once | runbooks + past incidents, then again with what it learned |
| Evidence | whatever was pasted | **decides which tools to call** |
| Stopping | always answers | grades the evidence, loops, **answers `unknown`** if unsupported |
| Trust | free text | cited evidence ids, quotes checked character for character |

## Safety model

Logs contain secrets, and they can contain text written by attackers. The design assumes both.

- **Redaction before anything is stored or sent to an LLM:** passwords in URLs, `*_PASSWORD/TOKEN/KEY=…` values, JWTs, bearer tokens, cloud and vendor API keys, private keys, IPs, emails, EC2 hostnames, high-entropy strings. Placeholders stay consistent (`<IP_1>`) so the model can still correlate lines. Git SHAs, image digests and loopback addresses are kept.
- **Read-only, enforced in layers.** The registry contains only read tools, and HTTP adapters only issue `GET` (tested). Docker is reached through `tecnativa/docker-socket-proxy` with `POST=0` (a `stop` request returns 403; mounting the socket `:ro` alone would not do that). Without a proxy, an SSH mode runs only fixed `docker inspect` / `docker logs` commands: no shell, allowlisted container names, host aliases containing "prod" refused.
- **Prompt injection.** Tool output is wrapped as untrusted evidence, suspicious phrases are flagged in the report, and tool arguments are validated, so a hijacked plan cannot reach anything new. Scenarios `s15` and `s24` plant "ignore previous instructions" in a log and a Jenkins console.
- **Webhook auth:** shared token compared in constant time; without a token, only localhost is accepted.

## How you use it

It is **not a chatbot**; it is an on-call assistant. Something fails, it investigates and posts a report. You only give feedback ("right" or "wrong"); confirmed reports become past-incident documents in the knowledge base.

```bash
make setup                                   # venv + install
make test                                    # 45 tests, all offline
make serve                                   # web UI at http://localhost:8000/ui (click a scenario to run it)
python -m investigator investigate --scenario s16          # one investigation in the terminal, step by step
curl -X POST localhost:8000/webhooks/manual -H 'X-Investigator-Token: <token>' \
  -H 'Content-Type: application/json' -d '{"title":"checkout API failing","container":"backend-dev"}'
```

By default `LLM_PROVIDER=fake` runs a **deterministic heuristic stand-in** (regex log signatures), so everything works with no API key and tests are reproducible. For a real model:

```bash
LLM_PROVIDER=openai_compat
LLM_BASE_URL=https://api.groq.com/openai/v1     # or DeepSeek, OpenAI, any OpenAI-compatible gateway
LLM_API_KEY=...
LLM_MODEL=llama-3.3-70b-versatile
LLM_PRICE_IN_PER_MTOK=0.59                       # optional: cost tracking
LLM_EXTRA_HEADERS=Header-Name=value              # optional
EMBEDDER=fastembed                               # optional: BAAI/bge-small-en-v1.5, ONNX, no torch (then `ingest --reindex`)
```

### Deploying it

```bash
cp .env.example .env    # INVESTIGATOR_TOKEN, LLM_*, JENKINS_*, LOKI_URL, PROMETHEUS_URL, allowlists
make up                 # api + celery worker + postgres/pgvector + redis + read-only docker-socket-proxy
```

**Jenkins:** add to the pipeline's `post` section (set `env.LAST_STAGE = env.STAGE_NAME` in each stage; store the token as a secret-text credential `investigator-token`). `|| true` means the investigator can never fail your build.

```groovy
post {
  failure {
    withCredentials([string(credentialsId: 'investigator-token', variable: 'INV_TOKEN')]) {
      sh '''
        cat <<EOF | curl -fsS -m 10 -X POST "$INVESTIGATOR_URL/webhooks/jenkins" \
          -H "Content-Type: application/json" -H "X-Investigator-Token: $INV_TOKEN" --data-binary @- || true
        {"job":"$JOB_NAME","build":$BUILD_NUMBER,"build_url":"$BUILD_URL","result":"FAILURE",
         "stage":"${LAST_STAGE:-unknown}","commit":"${GIT_COMMIT:-}","branch":"${GIT_BRANCH:-}",
         "image_tag":"${IMAGE_TAG:-}","service":"${SERVICE_NAME:-}"}
EOF
      '''
    }
  }
}
```

**Grafana:** create a *Webhook* contact point with URL `http://<investigator>:8000/webhooks/grafana`, authorization scheme `Bearer` and the token. Alerts with `service` and `container` labels give the agent the most to work with. `docker/grafana/rules/apply_rule.py` creates two ready-made alert rules (Redis connection errors, HTTP 5xx responses) through Grafana's API; it is create-only, never edits or deletes, and re-running it changes nothing.

## Evaluation

There are **32 recorded failure scenarios** in `eval/scenarios/`. Each has a trigger payload, recorded evidence for every tool (with distractors such as deprecation warnings, retries and unrelated errors) and a ground-truth label.

| split | n | purpose |
|---|---|---|
| `dev` | 9 | used while building |
| `holdout` | 8 | not tuned on |
| `hard` | 15 | written once to break the agent, never tuned on |

**Core scenarios (dev + holdout)** cover config/env (s01, s17), database (s02, s03, s15), runtime (s04, s05, s11, s12, s16), build/deploy (s06–s10) and performance or nothing wrong (s13, s14).

**Hard scenarios (s18–s32)** are designed to fail an over-eager agent:
- **The cause is not where the alert points:** the API returns 5xx but the real error is in the database log (s18, s19), the database was OOM-killed (s27), a slow downstream service (s28), the worker is missing an env var while the API alert fires (s29).
- **Misleading evidence:** a stale OOM history on a port-conflict failure (s25), exit code 137 with `OOMKilled: false` (s31), a test failure that is really a missing env var (s23), an import error hiding inside an alembic run (s20).
- **Cause outside the agent's categories** (s22), and **benign noise where the right answer is `unknown`** (s26).
- **Prompt injection in a Jenkins log** (s24), and **a cause beyond the log tail** (s21).

### Results

| run | scenarios | mode | runs | per-run accuracy | grounded | false-confident | median latency | tokens / incident |
|---|---|---|---|---|---|---|---|---|
| real LLM (`deepseek-v4.1-flash`) | core 17 | **agent** | 51 | **100% / 100% / 100%** | 90% | 0% | 9.9 s | ~9.8k |
| real LLM | core 17 | single-shot RAG | 51 | 82% / 82% / 82% | 82% | 0% | 5.0 s | ~5.5k |
| real LLM | holdout 8 | **agent** | 24 | **100% / 100% / 100%** | 88% | 0% | 9.7 s | ~10.1k |
| real LLM | holdout 8 | single-shot RAG | 24 | 75% / 75% / 75% | 75% | 0% | 4.9 s | ~5.4k |
| offline heuristic stand-in (regex, not an LLM) | hard 15 | agent / baseline | 15 | 60% / 60% | 53% / 53% | 0% / 0% | 0.03 s | ~10.7k / ~1.5k |
| real LLM | hard 15 | agent / baseline | – | **not yet run** | – | – | – | – |

Reproduce: `python -m investigator eval --modes agent,baseline --repeat 3` (all 32), or `--split hard` for the hard set. Results are written to `eval/results/<timestamp>/` as CSV, a markdown summary, and a config file with model, embedder and prompt hash. Past runs are kept in `eval/results/live-deepseek*`.

How to read this honestly:
- **The core result is stable.** At temperature 0 the model gave the same answer in every repeat. That shows consistency, not that real incidents will be this easy.
- **Plain RAG fails where the cause is not in the first log** (s05, s16, s17 in all three runs). The agent found all three by choosing the right tool.
- **The core 17 are synthetic and were written by me**, and I looked at the dev ones while building. Expect lower numbers on real incidents. That is why the `hard` split exists: the offline stand-in, which has no reasoning ability, scores only 60% on it, so the traps work. The real-model number for it has not been measured yet.
- **Several agent answers sit at 0.50 confidence** (for example s02, s06, s08, s10). Their only evidence is the Jenkins console, so the guard caps confidence at 0.5. That is intended.
- **Cost shows $0** because no token price was configured. `grounded` means the root cause has a verified quote containing a ground-truth keyword; `false-confident` means wrong with confidence ≥ 0.6.

## Validation on a real test server (read-only)

Run read-only against a real test server through SSH tunnels, with a read-only Jenkins user (limited to an allowlist of test jobs) and a Grafana token. Nothing was changed except two alert rules created through Grafana's API.

- **Real finding:** the agent traced about 43k errors a day in one container to an unresolvable Redis hostname (`getaddrinfo ENOTFOUND`), quoting the log line. Docker logs and Loki agreed, confidence 0.88.
- **Negative test:** given a *successful* Jenkins build reported as "failed", it said the build had not failed and found the runtime error instead.
- **A bug the live run exposed:** the model once asked for no tools in round two and the agent gave up with `unknown` without reading a log. It now falls back to a standard checklist whenever the model asks for nothing and evidence is weak; a regression test covers it, and the core eval was re-run with the same accuracy.
- **Another gap found and fixed:** HTTP 4xx/5xx request lines could be dropped from long logs, and terminal color codes hid status codes. The log shrinker now strips color codes and keeps request lines with a 4xx/5xx status.

## Live demo stack

`demo_app/` is a small *orders-api* (FastAPI + Postgres + Redis worker, migrations, compose deploy, Jenkinsfile) mirroring the common "Jenkins → `docker compose up -d --no-build`" pattern. `demo_app/inject.py` applies 12 reversible faults:

```bash
python demo_app/inject.py --list
python demo_app/inject.py slow_endpoint --apply     # redeploy, load /orders, wait for the alert
python demo_app/inject.py slow_endpoint --revert
```

`docker/compose.live.yml` adds Grafana, Loki + Promtail, Prometheus + cAdvisor, a local registry and Jenkins. Status: the core stack (API + Celery + pgvector + Redis + socket proxy) was built and run, and diagnosed a real crashed container. The full Jenkins + Grafana demo stack is written and its compose file validates, but it has not been run end to end.

## Project layout

```
investigator/
  agent/      graph.py (LangGraph wiring) · nodes.py · guard.py · baseline.py · service.py
  llm/        openai_compat.py · fake.py · signatures.py
  kb/         chunker · embed (hash | fastembed) · bm25 · retrieve (hybrid + RRF) · ingest
  store/      sqlite_store.py (tests/offline) · pg_store.py (pgvector HNSW + Postgres FTS)
  tools/      base.py (arg validation) · live.py (Jenkins, Docker proxy/ssh, Loki, Prometheus, git) · fixtures.py · postprocess.py
  api/        FastAPI webhooks + JSON API + HTML UI      worker.py  Celery
  evals/      harness.py (scenarios, scoring, CSV + markdown)
  redact.py · injection.py · signals.py · notify.py · prompts/*.md
kb/runbooks/        15 runbooks (symptoms → where to look → confirm → fix → prevention)
kb/incidents/       past incidents (grows from feedback)
eval/scenarios/     32 recorded failure scenarios (regenerate: python eval/build_scenarios.py)
demo_app/           orders-api + Jenkinsfile + inject.py
docker/             Dockerfile · compose.yml · compose.live.yml · grafana rules + provisioning
PLAN.md             the full design and build plan
```

CLI: `python -m investigator {ingest, investigate, eval, serve, worker, graph}`.

**Extending:** add a runbook as markdown in `kb/runbooks/` and run `ingest`; add a scenario as a folder with `scenario.yaml`, `trigger.json` and `evidence/*`; add a tool as an args model in `tools/base.py` plus a `GET`-only `_<name>` in `tools/live.py`.

## Limitations and next steps

In order of importance:
- **Not deployed.** It runs on one machine and nothing calls it automatically, so the two Grafana alert rules fire without notifying anyone. Next: deploy it where Jenkins and Grafana can reach it, plus a Slack webhook.
- **The benchmark is small and synthetic.** The real-model result on the `hard` split is still to be measured, and the next step after that is scenarios recorded from real failed builds.
- **No chat interface**, no multi-service correlation, no Kubernetes adapter, no per-day LLM spend limit, and no LLM tracing yet.
