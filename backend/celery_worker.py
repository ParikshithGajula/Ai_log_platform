"""Retry-safe ingestion; one deterministic ID per job and line."""
import hashlib
import logging

from bson import ObjectId
from celery import Celery
from pymongo import MongoClient, ReplaceOne
from pymongo.errors import PyMongoError
from config import MONGO_URI, MONGO_DB, REDIS_URL, CELERY_RESULT_BACKEND, MAX_UPLOAD_BYTES
from parser import LogParser, utcnow
from anomaly import AnomalyDetector

logger = logging.getLogger(__name__)
celery_app = Celery("worker", broker=REDIS_URL, backend=CELERY_RESULT_BACKEND)
celery_app.conf.update(
    task_acks_late=True, task_reject_on_worker_lost=True, worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True, broker_connection_timeout=3,
    broker_transport_options={"socket_timeout": 3, "socket_connect_timeout": 3},
    task_publish_retry=False, accept_content=["json"], task_serializer="json",
    result_serializer="json", result_expires=3600,
)


def log_id(job_id, index):
    return ObjectId(hashlib.sha256(f"{job_id}:{index}".encode()).digest()[:12])


def process_job(db, job_id, content, filename):
    job = db.jobs.find_one({"job_id": job_id})
    if not job:
        raise ValueError("Job not found")
    if job["status"] == "completed":
        return job["processed_count"]
    if not content.strip() or len(content.encode("utf-8")) > MAX_UPLOAD_BYTES:
        raise ValueError("Empty or oversized log content")
    db.jobs.update_one({"job_id": job_id}, {"$set": {"status": "processing", "error": None}})
    logs = AnomalyDetector().compute_anomaly_score(LogParser().parse_file(content, job["created_at"]))
    for offset in range(0, len(logs), 1000):
        batch = logs[offset:offset + 1000]
        writes = []
        for index, row in enumerate(batch, offset):
            identifier = log_id(job_id, index)
            row.update(_id=identifier, job_id=job_id, filename=filename)
            writes.append(ReplaceOne({"_id": identifier}, row, upsert=True))
        db.logs.bulk_write(writes, ordered=False)
        db.jobs.update_one({"job_id": job_id}, {"$max": {"processed_count": offset + len(batch)}})
    db.jobs.update_one({"job_id": job_id}, {"$set": {
        "status": "completed", "processed_count": len(logs), "completed_at": utcnow(), "error": None,
    }})
    return len(logs)


@celery_app.task(name="process_log_file", bind=True, max_retries=2, time_limit=600, soft_time_limit=570)
def process_log_file(self, job_id, content, filename):
    # Create clients inside the worker process, never before Celery forks.
    with MongoClient(MONGO_URI, serverSelectionTimeoutMS=3000, tz_aware=True) as client:
        db = client[MONGO_DB]
        try:
            return process_job(db, job_id, content, filename)
        except PyMongoError as exc:
            if self.request.retries < self.max_retries:
                raise self.retry(exc=exc, countdown=3 * (self.request.retries + 1))
            logger.exception("Database write failed for job %s", job_id)
            try:
                db.jobs.update_one({"job_id": job_id}, {"$set": {"status": "failed", "error": "Database unavailable; upload may be incomplete."}})
            except PyMongoError:
                logger.exception("Could not mark job failed")
            raise
        except Exception:
            logger.exception("Processing failed for job %s", job_id)
            db.jobs.update_one({"job_id": job_id}, {"$set": {"status": "failed", "error": "Unable to process log file."}})
            raise
