"""Background tasks.

Each task owns its own database session and delegates to the same service
functions the API uses, so inline and queued execution behave identically.
"""
from __future__ import annotations

import uuid

from app.database.models import IngestionJob
from app.database.session import SessionLocal
from app.services.discovery_jobs import execute_discovery_job
from app.workers.celery_app import celery_app


@celery_app.task(name="foundry.run_discovery_job", bind=True, max_retries=2)
def run_discovery_job(self, job_id: str) -> dict:
    """Execute a discovery audit."""
    db = SessionLocal()
    try:
        job = db.get(IngestionJob, uuid.UUID(job_id))
        if job is None:
            return {"job_id": job_id, "status": "missing"}
        execute_discovery_job(db, job)
        db.commit()
        return {
            "job_id": job_id,
            "status": job.status.value,
            "urls_discovered": job.urls_discovered,
        }
    except Exception as exc:
        db.rollback()
        raise self.retry(exc=exc, countdown=30) from exc
    finally:
        db.close()
