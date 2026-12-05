# Incident 2026-10-03: worker restart loop
- service: resume-worker
- category: resource.oom_killed
- signature: `"OOMKilled": true`, exit code 137, logs stop without traceback
- cause: a batch job loaded every row into memory after a refactor.
- fix: streamed rows in batches of 500; raised mem_limit from 512m to 1g.
