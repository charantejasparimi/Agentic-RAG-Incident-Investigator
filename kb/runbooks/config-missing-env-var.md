# Missing environment variable at startup

## Symptoms
- Container exits seconds after `docker compose up`; Grafana shows the service down.
- Python: `KeyError: 'DATABASE_URL'` from `os.environ[...]`, or pydantic `Field required [type=missing` for a Settings field.
- Node: `Error: Missing required env var X` or `undefined` config values.

## Where to look
- `container_logs` for the service (last 200 lines), `container_inspect` for ExitCode (usually 1, not 137).
- `git_recent_commits`: did a commit add a new setting? Was `.env` / `env_file` changed?

## Confirm
- The traceback names the variable. Compare it with the `.env` on the server (`docker compose config`).
- Rules out OOM (ExitCode 137) and DB auth (that fails later, with a DB error).

## Fix
- Add the variable to the server `.env` or the secret store, then `docker compose up -d <service>`.

## Prevention
- Keep `.env.example` in sync; validate required settings at startup with a clear message; add a CI check that compares `.env.example` with Settings.
