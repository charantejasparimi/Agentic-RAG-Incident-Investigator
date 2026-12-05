"""Celery worker (TASK_MODE=celery). Run: python -m investigator worker"""
from __future__ import annotations

from celery import Celery

from .config import Settings

_settings = Settings.from_env()
celery_app = Celery("investigator", broker=_settings.redis_url, backend=_settings.redis_url)
celery_app.conf.update(task_acks_late=True, worker_prefetch_multiplier=1, task_time_limit=600)

_rt = None


def _runtime():
    global _rt
    if _rt is None:
        from .runtime import build_runtime

        _rt = build_runtime(_settings)
    return _rt


@celery_app.task(name="investigator.investigate", autoretry_for=(ConnectionError,), retry_backoff=True, max_retries=3)
def investigate_incident(incident_id: str) -> str | None:
    from .agent.service import process_incident

    return process_incident(_runtime(), incident_id)
