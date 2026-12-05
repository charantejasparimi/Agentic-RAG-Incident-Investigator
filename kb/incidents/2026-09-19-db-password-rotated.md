# Incident 2026-09-19: 5xx spike after DB password rotation
- service: backend
- category: db.auth_failed
- signature: `password authentication failed for user "app"`
- cause: database password rotated, app .env not updated.
- fix: updated DATABASE_URL in .env; restarted api and worker.
