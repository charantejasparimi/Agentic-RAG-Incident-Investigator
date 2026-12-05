"""Failure categories the investigator can conclude. Shared by prompts, the fake LLM and the eval."""
from __future__ import annotations

from enum import Enum


class Category(str, Enum):
    CONFIG_MISSING_ENV = "config.missing_env"
    DB_MIGRATION_FAILED = "db.migration_failed"
    DB_AUTH_FAILED = "db.auth_failed"
    CACHE_REDIS_UNREACHABLE = "cache.redis_unreachable"
    RESOURCE_OOM_KILLED = "resource.oom_killed"
    RESOURCE_DISK_FULL = "resource.disk_full"
    DEPLOY_PORT_CONFLICT = "deploy.port_conflict"
    DEPLOY_IMAGE_PULL_FAILED = "deploy.image_pull_failed"
    BUILD_DEPENDENCY_CONFLICT = "build.dependency_conflict"
    BUILD_TEST_FAILURE = "build.test_failure"
    APP_SYNTAX_ERROR = "app.syntax_error"
    APP_HEALTHCHECK_CRASHLOOP = "app.healthcheck_crashloop"
    PERF_LATENCY_REGRESSION = "perf.latency_regression"
    UNKNOWN = "unknown"


DESCRIPTIONS: dict[Category, str] = {
    Category.CONFIG_MISSING_ENV: "A required environment variable / config value is missing or empty at startup.",
    Category.DB_MIGRATION_FAILED: "A database migration (alembic/prisma) failed during deploy or startup.",
    Category.DB_AUTH_FAILED: "The app cannot authenticate to the database (wrong password/user/db).",
    Category.CACHE_REDIS_UNREACHABLE: "Redis/cache/queue host unreachable or refusing connections.",
    Category.RESOURCE_OOM_KILLED: "Container killed by the kernel OOM killer (memory limit exceeded).",
    Category.RESOURCE_DISK_FULL: "No space left on device on the build agent or host.",
    Category.DEPLOY_PORT_CONFLICT: "Container cannot bind a host port that is already allocated.",
    Category.DEPLOY_IMAGE_PULL_FAILED: "Image tag/manifest not found or registry pull denied.",
    Category.BUILD_DEPENDENCY_CONFLICT: "pip/npm cannot resolve dependency versions during the image build.",
    Category.BUILD_TEST_FAILURE: "Unit/integration tests failed in the CI test stage.",
    Category.APP_SYNTAX_ERROR: "Application crashes on start with SyntaxError/ImportError after a code change.",
    Category.APP_HEALTHCHECK_CRASHLOOP: "Healthcheck fails (timeout/slow start) so the container keeps restarting.",
    Category.PERF_LATENCY_REGRESSION: "Endpoint latency (p95) regressed, usually after a code change.",
    Category.UNKNOWN: "Evidence is insufficient to name a cause.",
}


def taxonomy_text() -> str:
    return "\n".join(f"- {c.value}: {DESCRIPTIONS[c]}" for c in Category)


def parse_category(value: str | None) -> Category:
    try:
        return Category(str(value).strip())
    except ValueError:
        return Category.UNKNOWN
