# Incident 2026-09-02: deploy failed on alembic upgrade
- service: orders-api
- category: db.migration_failed
- signature: `relation "customers" does not exist`
- cause: migration added a foreign key to a table created in a later migration.
- fix: reordered the migrations; redeployed.
