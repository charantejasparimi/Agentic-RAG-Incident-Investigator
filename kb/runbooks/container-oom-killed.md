# Container OOM killed (exit code 137)

## Symptoms
- Container restarts repeatedly; "container restarts" alert in Grafana; logs just stop with no traceback.
- `docker inspect` shows `"OOMKilled": true` and `"ExitCode": 137`.
- Host kernel log: `Out of memory: Killed process 1234 (python)`.

## Where to look
- `container_inspect` (State.OOMKilled, RestartCount) — the logs alone usually do NOT show the cause.
- `prom_query` on `container_memory_working_set_bytes` to see memory climbing to the limit.
- `git_recent_commits` for changes that load more data in memory or raise concurrency.

## Confirm
- OOMKilled=true at the restart time; memory graph saw-tooth up to `mem_limit`.

## Fix
- Raise `mem_limit` temporarily; find and fix the leak or batch the work.

## Prevention
- Memory alert at 80% of limit; load-test memory-heavy endpoints.
