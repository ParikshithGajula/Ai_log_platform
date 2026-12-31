"""Contract and failure-path tests with external services isolated."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import main
from ai_analysis import AIAnalyzer, fallback, redact
from celery_worker import log_id, process_job


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "APP_API_TOKEN", "")
    return TestClient(main.app)


def test_health_degraded(client, monkeypatch):
    monkeypatch.setattr(main, "mongo_health", AsyncMock(return_value=False))
    monkeypatch.setattr(main, "redis_health", AsyncMock(return_value=True))
    response = client.get("/health")
    assert response.status_code == 503
    assert response.json()["status"] == "degraded"


def test_auth_blocks_data(client, monkeypatch):
    monkeypatch.setattr(main, "APP_API_TOKEN", "private-key")
    assert client.get("/logs").status_code == 401
    assert client.post("/ask-ai", json={"query": "test"}, headers={"Authorization": "Bearer wrong"}).status_code == 401
    monkeypatch.setattr(main, "mongo_health", AsyncMock(return_value=True))
    monkeypatch.setattr(main, "redis_health", AsyncMock(return_value=True))
    assert client.get("/health").status_code == 200


@pytest.mark.parametrize("name,content,code", [
    ("bad.exe", b"foo", 400), ("empty.log", b"", 400), ("bad.txt", b"\xff", 400),
    ("binary.log", b"\x00abc", 400), ("big.txt", b"123456789", 413),
])
def test_upload_validation(client, monkeypatch, name, content, code):
    monkeypatch.setattr(main, "MAX_UPLOAD_BYTES", 8)
    assert client.post("/upload-log", files={"file": (name, content)}).status_code == code


def test_upload_queue_failure_marks_job(client, monkeypatch):
    jobs = SimpleNamespace(insert_one=AsyncMock(), update_one=AsyncMock())
    monkeypatch.setattr(main, "jobs_collection", lambda: jobs)
    monkeypatch.setattr(main.process_log_file, "delay", MagicMock(side_effect=RuntimeError("broker offline")))
    response = client.post("/upload-log", files={"file": ("x.LOG", b"[ERROR] failed")})
    assert response.status_code == 503
    assert jobs.update_one.await_args.args[1]["$set"]["status"] == "failed"


def test_upload_queue_success(client, monkeypatch):
    jobs = SimpleNamespace(insert_one=AsyncMock(), update_one=AsyncMock())
    monkeypatch.setattr(main, "jobs_collection", lambda: jobs)
    enqueue = MagicMock()
    monkeypatch.setattr(main.process_log_file, "delay", enqueue)
    response = client.post("/upload-log", files={"file": ("x.LOG", b"[INFO] hi")})
    assert response.status_code == 202
    assert response.json()["status"] == "queued"
    assert enqueue.call_args.args[0] == response.json()["job_id"]


def test_validation_and_time_range(client):
    assert client.get("/logs?min_anomaly_score=1.2").status_code == 422
    assert client.get("/logs?start_time=bad").status_code == 400
    assert client.get("/logs?start_time=2025-02-01&end_time=2025-01-01").status_code == 400
    assert client.post("/ask-ai", json={"query": " "}).status_code == 422
    assert client.post("/ask-ai", json={"query": "why", "log_ids": ["bad"]}).status_code == 400
    assert client.post("/ask-ai", json={"query": "why", "model": "random"}).status_code == 400


def test_ai_uses_question_and_selected_evidence(client, monkeypatch):
    identifier = ObjectId()
    sample = [{"_id": identifier, "message": "db timeout", "service": "payment", "level": "ERROR"}]
    cursor = MagicMock()
    cursor.sort.return_value = cursor
    cursor.limit.return_value = cursor
    cursor.to_list = AsyncMock(return_value=sample)
    collection = MagicMock()
    collection.find.return_value = cursor
    monkeypatch.setattr(main, "logs_collection", lambda: collection)
    analyze = AsyncMock(return_value=fallback(sample, "test"))
    monkeypatch.setattr(main.ai_analyzer, "analyze_root_cause", analyze)
    response = client.post("/ask-ai", json={"query": "Which database failed?", "log_ids": [str(identifier)]})
    events = [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith("data:")]
    assert events[-1]["done"] and events[-1]["result"]["context_count"] == 1
    assert analyze.await_args.args[0] == "Which database failed?"
    assert collection.find.call_args.args == ({"_id": {"$in": [identifier]}},)


def test_local_summary_and_redaction(monkeypatch):
    import asyncio
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    result = asyncio.run(AIAnalyzer().analyze_root_cause("why", [{"level": "FATAL", "service": "api"}]))
    assert result["mode"] == "local" and result["severity"] == "UNKNOWN"
    assert "secret123" not in redact("password=secret123")
    assert "sk-123456789012345" not in redact("api key sk-123456789012345")


def test_worker_retry_uses_stable_ids():
    store = MagicMock()
    store.jobs.find_one.return_value = {
        "status": "processing", "created_at": datetime.now(timezone.utc),
    }
    payload = "[INFO] test\n[ERROR] error"
    assert process_job(store, "job-1", payload, "test.log") == 2
    first = [item._filter for item in store.logs.bulk_write.call_args.args[0]]
    assert process_job(store, "job-1", payload, "test.log") == 2
    second = [item._filter for item in store.logs.bulk_write.call_args.args[0]]
    assert first == second == [{"_id": log_id("job-1", i)} for i in range(2)]
    assert log_id("job-2", 0) != log_id("job-1", 0)


def test_provider_receives_question_and_rejects_invented_ids(monkeypatch):
    import asyncio
    identifier = ObjectId()
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-key")
    analyzer = AIAnalyzer()
    model_result = {
        "cause": "Suspected timeout", "impact": "Unknown", "solution": "Inspect connection",
        "recommendation": "Check logs", "confidence": "LOW", "severity": "UNKNOWN",
        "affected_services": ["api"], "evidence_ids": [str(identifier)]
    }
    completion = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(model_result)))])
    create = AsyncMock(return_value=completion)
    analyzer._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    rows = [{"_id": identifier, "service": "api", "message": "timeout password=secret123", "level": "ERROR"}]
    result = asyncio.run(analyzer.analyze_root_cause("Why did api fail?", rows))
    assert result["mode"] == "ai"
    prompt = create.await_args.kwargs["messages"][1]["content"]
    assert "Why did api fail?" in prompt and "secret123" not in prompt
    model_result["evidence_ids"] = [str(ObjectId())]
    completion.choices[0].message.content = json.dumps(model_result)
    with pytest.raises(ValueError, match="unknown log IDs"):
        asyncio.run(analyzer.analyze_root_cause("why", rows))
