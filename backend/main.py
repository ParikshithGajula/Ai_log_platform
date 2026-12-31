"""HTTP API shared by the dashboard and automated clients."""
import asyncio
import hmac
import json
import logging
import os
import re
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, StringConstraints
from pymongo.errors import PyMongoError
from redis.asyncio import Redis

from config import ALLOWED_MODELS, APP_API_TOKEN, MAX_UPLOAD_BYTES, OPENAI_MODEL, REDIS_URL
from ai_analysis import AIAnalyzer, fallback
from celery_worker import process_log_file
from database import db, init_db
from parser import ERROR_LEVELS, normalize_level, utcnow

logger = logging.getLogger(__name__)
ai_analyzer = AIAnalyzer()
bearer = HTTPBearer(auto_error=False)


def authorize(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if APP_API_TOKEN and (not credentials or not hmac.compare_digest(
        credentials.credentials.encode(), APP_API_TOKEN.encode()
    )):
        raise HTTPException(401, "Valid access token required", headers={"WWW-Authenticate": "Bearer"})


def serialize(value):
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, datetime):
        return (value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)).isoformat()
    if isinstance(value, dict):
        return {k: serialize(v) for k, v in value.items()}
    if isinstance(value, list):
        return [serialize(v) for v in value]
    return value


@asynccontextmanager
async def lifespan(app):
    await init_db()
    try:
        yield
    finally:
        db.client.close()


app = FastAPI(title="AI Log Platform", lifespan=lifespan)
origins = ["http://localhost:3000", "http://127.0.0.1:3000",
           "http://localhost:5173", "http://127.0.0.1:5173",
           "https://parikshithgajula.github.io", "https://shanmukha-3283.github.io"]
origins += [origin.strip() for origin in os.getenv("CORS_EXTRA_ORIGINS", "").split(",") if origin.strip()]
app.add_middleware(CORSMiddleware, allow_origins=list(dict.fromkeys(origins)),
                   allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type"])


@app.exception_handler(PyMongoError)
async def mongo_error(request, exc):
    logger.error("Database operation failed: %s", type(exc).__name__)
    return JSONResponse({"detail": "Database temporarily unavailable"}, status_code=503)


def logs_collection():
    return db.db.logs


def jobs_collection():
    return db.db.jobs


async def mongo_health():
    try:
        await db.client.admin.command("ping")
        return True
    except Exception:
        return False


async def redis_health():
    try:
        async with Redis.from_url(REDIS_URL, socket_connect_timeout=2, socket_timeout=2) as client:
            return bool(await client.ping())
    except Exception:
        return False


@app.get("/health")
async def health_check():
    mongo, redis = await asyncio.gather(mongo_health(), redis_health())
    return JSONResponse({"status": "ok" if mongo and redis else "degraded",
                         "mongodb": mongo, "redis": redis,
                         "auth_required": bool(APP_API_TOKEN), "max_upload_bytes": MAX_UPLOAD_BYTES,
                         "ai_configured": ai_analyzer.configured, "models": sorted(ALLOWED_MODELS),
                         "default_model": OPENAI_MODEL},
                        status_code=200 if mongo and redis else 503)


@app.post("/upload-log", dependencies=[Depends(authorize)], status_code=202)
async def upload_log(file: UploadFile = File(...)):
    filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1][:255]
    try:
        if not filename.lower().endswith((".log", ".txt")):
            raise HTTPException(400, "File must be .log or .txt")
        content = await file.read(MAX_UPLOAD_BYTES + 1)
    finally:
        await file.close()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"File exceeds {MAX_UPLOAD_BYTES} bytes")
    try:
        decoded = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(400, "Log file must be UTF-8 text")
    if not decoded.strip() or "\x00" in decoded:
        raise HTTPException(400, "File is empty or contains binary data")
    lines = decoded.splitlines()
    if len(lines) > 100000 or any(len(line.encode("utf-8")) > 256 * 1024 for line in lines):
        raise HTTPException(413, "File exceeds 100,000 lines or a line exceeds 256 KiB")
    job_id = f"JOB-{uuid.uuid4().hex}"
    job = dict(job_id=job_id, filename=filename, status="queued", created_at=utcnow(), processed_count=0)
    await jobs_collection().insert_one(job)
    try:
        await asyncio.to_thread(process_log_file.delay, job_id, decoded, filename)
    except Exception:
        logger.exception("Could not enqueue job %s", job_id)
        await jobs_collection().update_one({"job_id": job_id, "status": "queued"},
                                           {"$set": {"status": "failed", "error": "Queue unavailable"}})
        raise HTTPException(503, "Queue unavailable. Retry the upload later.")
    return serialize({k: v for k, v in job.items() if k != "_id"})


@app.get("/jobs/{job_id}", dependencies=[Depends(authorize)])
async def get_job_status(job_id: str):
    job = await jobs_collection().find_one({"job_id": job_id}, {"_id": 0})
    if not job:
        raise HTTPException(404, "Job not found")
    return serialize(job)


def parse_time(value):
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp.astimezone(timezone.utc)
    except ValueError:
        raise HTTPException(400, "Invalid timestamp; use ISO 8601")


@app.get("/logs", dependencies=[Depends(authorize)])
async def get_logs(
    page: int = Query(1, ge=1, le=100000),
    page_size: int = Query(10, ge=1, le=100),
    service: str | None = Query(None, max_length=256),
    level: str | None = Query(None, max_length=20),
    min_anomaly_score: float | None = Query(None, ge=0, le=1),
    anomaly_threshold: float | None = Query(None, ge=0, le=1),
    search: str | None = Query(None, max_length=256),
    start_time: str | None = None,
    end_time: str | None = None,
    job_id: str | None = Query(None, max_length=100),
):
    filters = {}
    if service:
        filters["service"] = service
    if level:
        filters["level"] = normalize_level(level)
    if job_id:
        filters["job_id"] = job_id
    threshold = min_anomaly_score if min_anomaly_score is not None else anomaly_threshold
    if threshold is not None:
        filters["anomaly_score"] = {"$gte": threshold}
    if search and search.strip():
        filters["$text"] = {"$search": search.strip()}
    times = {}
    if start_time:
        times["$gte"] = parse_time(start_time)
    if end_time:
        times["$lte"] = parse_time(end_time)
    if "$gte" in times and "$lte" in times and times["$gte"] > times["$lte"]:
        raise HTTPException(400, "start_time must not be after end_time")
    if times:
        filters["timestamp"] = times
    total = await logs_collection().count_documents(filters)
    cursor = logs_collection().find(filters).sort([("timestamp", -1), ("_id", -1)]).skip((page - 1) * page_size).limit(page_size)
    return dict(logs=serialize(await cursor.to_list(length=page_size)), total=total, page=page,
                page_size=page_size, pages=(total + page_size - 1) // page_size)


@app.get("/analytics", dependencies=[Depends(authorize)])
async def get_analytics(window: Literal["all", "24h", "7d"] = "all"):
    now = utcnow()
    match = {} if window == "all" else {"timestamp": {"$gte": now - timedelta(days=1 if window == "24h" else 7), "$lte": now}}
    # One aggregation keeps counts and chart consistent for a snapshot.
    pipeline = [{"$match": match}, {"$facet": {
        "counts": [{"$group": {"_id": None, "total_logs": {"$sum": 1},
                    "error_count": {"$sum": {"$cond": [{"$in": ["$level", list(ERROR_LEVELS)]}, 1, 0]}},
                    "anomaly_count": {"$sum": {"$cond": [{"$gte": ["$anomaly_score", 0.7]}, 1, 0]}}}}],
        "services": [{"$group": {"_id": "$service", "count": {"$sum": 1}}},
                     {"$sort": {"count": -1, "_id": 1}}, {"$limit": 5}],
        "hours": [{"$group": {"_id": {"$dateToString": {"format": "%Y-%m-%d %H:00", "date": "$timestamp", "timezone": "UTC"}},
                   "count": {"$sum": 1}, "errors": {"$sum": {"$cond": [{"$in": ["$level", list(ERROR_LEVELS)]}, 1, 0]}}}},
                  {"$sort": {"_id": -1}}, {"$limit": 24}, {"$sort": {"_id": 1}}],
    }}]
    result = (await logs_collection().aggregate(pipeline).to_list(length=1))[0]
    counts = result["counts"][0] if result["counts"] else {"total_logs": 0, "error_count": 0, "anomaly_count": 0}
    counts.pop("_id", None)
    hours = [{"hour": b["_id"], "bucket": b["_id"], "count": b["count"], "total_logs": b["count"], "error_count": b["errors"]} for b in result["hours"]]
    return {**counts, "window": window,
            "error_rate": round(100 * counts["error_count"] / counts["total_logs"], 2) if counts["total_logs"] else 0,
            "top_services": [{"service": b["_id"], "count": b["count"]} for b in result["services"]],
            "hourly_breakdown": hours, "hourly_data": hours}


class AskAIRequest(BaseModel):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    log_ids: list[str] = Field(default_factory=list, max_length=50)
    model: str = Field(default=OPENAI_MODEL, max_length=80)


@app.post("/ask-ai", dependencies=[Depends(authorize)])
async def ask_ai(request: AskAIRequest):
    if request.model not in ALLOWED_MODELS:
        raise HTTPException(400, "Unsupported model")
    try:
        ids = [ObjectId(identifier) for identifier in request.log_ids]
    except (InvalidId, TypeError):
        raise HTTPException(400, "Invalid log ID")

    async def stream():
        def event(payload):
            return "data: " + json.dumps(payload) + "\n\n"
        try:
            if ids:
                cursor = logs_collection().find({"_id": {"$in": ids}}).sort("timestamp", -1).limit(30)
                evidence = await cursor.to_list(length=30)
                scope = "selected logs"
            else:
                # Prefer service names explicitly present in the question.
                terms = re.findall(r"[\w.-]{2,128}", request.query)[:40]
                evidence = await logs_collection().find({"service": {"$in": terms}}).sort("timestamp", -1).limit(30).to_list(length=30)
                scope = "matching services"
                if not evidence:
                    cursor = logs_collection().find({"$text": {"$search": request.query}}).sort([("score", {"$meta": "textScore"}), ("timestamp", -1)]).limit(30)
                    evidence = await cursor.to_list(length=30)
                    scope = "matching log messages"
                if not evidence:
                    evidence = await logs_collection().find({"level": {"$in": list(ERROR_LEVELS)}}).sort("timestamp", -1).limit(30).to_list(length=30)
                    scope = "recent errors (no text matches)"
            yield event({"token": f"Analyzing {len(evidence)} {scope}.\n"})
            try:
                result = await asyncio.wait_for(ai_analyzer.analyze_root_cause(request.query, evidence, request.model), timeout=35)
            except Exception as exc:
                logger.warning("AI analysis unavailable: %s", type(exc).__name__)
                result = fallback(evidence, "AI request failed or returned invalid evidence. Local summary only.")
            result.update(context_count=len(evidence), context_scope=scope)
            yield event({"done": True, "result": result})
        except Exception:
            logger.exception("Unable to retrieve AI evidence")
            yield event({"done": True, "result": {"error": "Unable to retrieve logs for analysis."}})
    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# Maintain old route as a functional alias, not a placeholder.
@app.post("/analyze", dependencies=[Depends(authorize)])
async def analyze_logs(request: AskAIRequest):
    return await ask_ai(request)


@app.post("/stream", dependencies=[Depends(authorize)])
async def stream_logs():
    """Finite snapshot of the latest ten logs (not a live tail)."""
    async def stream():
        docs = await logs_collection().find().sort("timestamp", -1).limit(10).to_list(length=10)
        for doc in docs:
            yield "data: " + json.dumps(serialize(doc)) + "\n\n"
    return StreamingResponse(stream(), media_type="text/event-stream")
