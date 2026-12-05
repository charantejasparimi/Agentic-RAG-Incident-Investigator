# p95 latency regression

## Symptoms
- Grafana alert: p95 of `http_request_duration_seconds` above threshold for 5 minutes, usually right after a deploy.
- App logs: `slow request GET /orders took 2614ms`.

## Where to look
- `prom_query` p95 by route to find the slow route and the start time.
- `container_logs` for slow-request warnings; `git_recent_commits` for changes in that route around the start time.

## Confirm
- Latency step change lines up with a deploy; the slow route matches the changed code (new external call, N+1 query, sleep).

## Fix
- Revert or optimise the change; add an index / cache / batch the calls.

## Prevention
- Latency budget test in CI; per-route latency panels.
