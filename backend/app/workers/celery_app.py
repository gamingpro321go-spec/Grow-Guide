"""Celery application.

Background processing is optional for a single-node deployment: when
``JOBS_RUN_INLINE`` is true the API executes discovery jobs via FastAPI
background tasks instead. The Celery path exists so a production deployment
can move crawling off the API process without changing any job logic.
"""
from __future__ import annotations

from celery import Celery

from app.core.config import settings

celery_app = Celery(
    "foundry",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,  # crawling is rate-limited, not parallel
    task_time_limit=60 * 60,
    task_soft_time_limit=55 * 60,
    task_default_queue="foundry",
)
