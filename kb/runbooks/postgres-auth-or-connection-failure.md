# Postgres authentication / connection failure

## Symptoms
- API returns 5xx; Grafana 5xx-rate alert fires shortly after a deploy or a credentials change.
- `FATAL:  password authentication failed for user "app"`.
- `FATAL:  role "x" does not exist`, `database "x" does not exist`.
- `could not connect to server: Connection refused` (database down — different cause).

## Where to look
- `container_logs` of the api and worker; `container_logs` of the db container (it logs auth failures too).
- `git_recent_commits` for changes to `.env.example`, compose `env_file`, or DB user setup.

## Confirm
- The DB log shows the failed authentication for the app user at the alert time.
- The db container itself is healthy (rules out "database down").

## Fix
- Make `POSTGRES_PASSWORD` / `DATABASE_URL` in the app `.env` match the database user's password, restart the app.

## Prevention
- One source of truth for DB credentials (secret store); a readiness check that runs `SELECT 1`.
