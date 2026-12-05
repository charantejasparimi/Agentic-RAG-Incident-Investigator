# Healthcheck failing / restart loop

## Symptoms
- Container status flips between `starting` and `unhealthy`; restarts alert.
- `docker inspect` Health.Log: `Health check exceeded timeout (5s)`.
- No crash traceback; the app is just slow to become ready (long startup work, slow dependency).

## Where to look
- `container_inspect` (Health.Status, Health.Log, RestartCount, ExitCode), `container_logs` for startup timing.
- Note: unhealthy is often a *symptom*. First rule out OOM (ExitCode 137), DB/Redis errors and tracebacks.

## Confirm
- Health log shows timeouts while logs show the app still starting (e.g. `warming cache, sleeping 60s`).

## Fix
- Increase `start_period`/`timeout` or make startup faster (lazy loading, async warmup).

## Prevention
- Separate liveness and readiness endpoints; measure startup time in CI.
