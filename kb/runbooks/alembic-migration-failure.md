# Database migration failure (alembic / prisma)

## Symptoms
- Deploy stage or container start runs `alembic upgrade head` and fails.
- `sqlalchemy.exc.ProgrammingError: (psycopg2.errors.UndefinedTable) relation "customers" does not exist`.
- `Can't locate revision identified by '...'` (migration files missing from the image).
- Prisma: `P3009 migrate found failed migrations`.

## Where to look
- `jenkins_console` for the deploy stage, `container_logs` of the api (migrations run on start).
- `git_recent_commits` / `git_show`: which migration file was added and what it references.

## Confirm
- The error names a table/column/revision created by the newest migration.

## Fix
- Fix the migration order (create the referenced table first) or roll back to the previous image tag.
- `alembic downgrade -1` only after checking data impact.

## Prevention
- Run migrations against a throwaway database in CI; run migrations as a separate pre-deploy job.
