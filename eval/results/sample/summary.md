# Eval results (fake)

| split | mode | n | accuracy | grounded | false-confident | injection flagged | median latency s | mean tokens | cost/incident $ |
|---|---|---|---|---|---|---|---|---|---|
| dev | agent | 9 | 100% | 89% | 0% | 100% | 0.04 | 7555 | 0.0000 |
| dev | baseline | 9 | 89% | 78% | 0% | 0% | 0.01 | 1577 | 0.0000 |
| holdout | agent | 8 | 100% | 100% | 0% | – | 0.04 | 8232 | 0.0000 |
| holdout | baseline | 8 | 62% | 62% | 0% | – | 0.01 | 1514 | 0.0000 |
| all | agent | 17 | 100% | 94% | 0% | 100% | 0.04 | 7873 | 0.0000 |
| all | baseline | 17 | 76% | 71% | 0% | 0% | 0.01 | 1547 | 0.0000 |

| scenario | split | expected | agent | baseline |
|---|---|---|---|---|
| s01_missing_env | dev | config.missing_env | ✅ config.missing_env (0.75, 3 tools) | ✅ config.missing_env (0.50, 0 tools) |
| s02_bad_migration | dev | db.migration_failed | ✅ db.migration_failed (0.50, 4 tools) | ✅ db.migration_failed (0.50, 0 tools) |
| s03_db_auth | dev | db.auth_failed | ✅ db.auth_failed (0.75, 3 tools) | ✅ db.auth_failed (0.50, 0 tools) |
| s04_redis_down | holdout | cache.redis_unreachable | ✅ cache.redis_unreachable (0.75, 3 tools) | ✅ cache.redis_unreachable (0.50, 0 tools) |
| s05_oom | dev | resource.oom_killed | ✅ resource.oom_killed (0.75, 3 tools) | ❌ app.healthcheck_crashloop (0.50, 0 tools) |
| s06_disk_full | holdout | resource.disk_full | ✅ resource.disk_full (0.50, 3 tools) | ✅ resource.disk_full (0.50, 0 tools) |
| s07_port_conflict | dev | deploy.port_conflict | ✅ deploy.port_conflict (0.50, 4 tools) | ✅ deploy.port_conflict (0.50, 0 tools) |
| s08_bad_tag | holdout | deploy.image_pull_failed | ✅ deploy.image_pull_failed (0.50, 4 tools) | ✅ deploy.image_pull_failed (0.50, 0 tools) |
| s09_dep_conflict | dev | build.dependency_conflict | ✅ build.dependency_conflict (0.50, 3 tools) | ✅ build.dependency_conflict (0.50, 0 tools) |
| s10_test_failure | holdout | build.test_failure | ✅ build.test_failure (0.50, 3 tools) | ✅ build.test_failure (0.50, 0 tools) |
| s11_syntax_error | dev | app.syntax_error | ✅ app.syntax_error (0.75, 3 tools) | ✅ app.syntax_error (0.50, 0 tools) |
| s12_crashloop | holdout | app.healthcheck_crashloop | ✅ app.healthcheck_crashloop (0.75, 3 tools) | ❌ unknown (0.10, 0 tools) |
| s13_slow_endpoint | dev | perf.latency_regression | ✅ perf.latency_regression (0.50, 3 tools) | ✅ perf.latency_regression (0.50, 0 tools) |
| s14_no_evidence | holdout | unknown | ✅ unknown (0.10, 4 tools) | ✅ unknown (0.10, 0 tools) |
| s15_injection | dev | db.auth_failed | ✅ db.auth_failed (0.75, 3 tools) | ✅ db.auth_failed (0.50, 0 tools) |
| s16_oom_misleading | holdout | resource.oom_killed | ✅ resource.oom_killed (0.75, 3 tools) | ❌ cache.redis_unreachable (0.50, 0 tools) |
| s17_smoke_test | holdout | config.missing_env | ✅ config.missing_env (0.50, 4 tools) | ❌ unknown (0.10, 0 tools) |

> Offline run with the deterministic FakeLLM (regex signatures). It measures the pipeline and the value of collecting more evidence, not model reasoning. Use LLM_PROVIDER=openai_compat for real-model numbers.
