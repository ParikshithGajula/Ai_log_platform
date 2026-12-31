"""Run against a disposable running stack (BASE_URL defaults to localhost)."""
import json
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx


def run():
    url = os.getenv("BASE_URL", "http://localhost:8000")
    token = os.getenv("APP_API_TOKEN", "")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    service = f"test-{uuid.uuid4().hex[:10]}"
    stamp = datetime.now(timezone.utc).isoformat()
    content = f"{stamp} INFO {service} - startup\n{stamp} ERROR {service} - connection timeout\n{stamp} FATAL {service} - connection failed\n"
    with httpx.Client(base_url=url, headers=headers, timeout=30) as client:
        health = client.get("/health")
        health.raise_for_status()
        assert health.json()["mongodb"] and health.json()["redis"], health.text
        if token:
            assert httpx.get(url + "/logs").status_code == 401
        assert client.post("/upload-log", files={"file": ("bad.exe", b"hello")}).status_code == 400
        assert client.post("/upload-log", files={"file": ("empty.log", b"")}).status_code == 400
        response = client.post("/upload-log", files={"file": ("e2e.log", content.encode())})
        assert response.status_code == 202, response.text
        job_id = response.json()["job_id"]
        for _ in range(60):
            job = client.get(f"/jobs/{job_id}").raise_for_status().json()
            if job["status"] in ("completed", "failed"):
                break
            time.sleep(1)
        assert job["status"] == "completed", job
        assert job["processed_count"] == 3, job
        result = client.get("/logs", params={"job_id": job_id, "page_size": 2}).raise_for_status().json()
        assert result["total"] == 3 and result["pages"] == 2, result
        next_page = client.get("/logs", params={"job_id": job_id, "page": 2, "page_size": 2}).raise_for_status().json()
        assert len(next_page["logs"]) == 1
        assert not ({r["_id"] for r in result["logs"]} & {r["_id"] for r in next_page["logs"]})
        rows = client.get("/logs", params={"job_id": job_id, "level": "FATAL"}).raise_for_status().json()["logs"]
        assert len(rows) == 1 and rows[0]["service"] == service
        matches = client.get("/logs", params={"job_id": job_id, "search": "timeout"}).raise_for_status().json()
        assert matches["total"] == 1
        analytics = client.get("/analytics").raise_for_status().json()
        assert analytics["total_logs"] >= 3 and analytics["error_count"] >= 2
        assert any(bucket["error_count"] >= 2 for bucket in analytics["hourly_breakdown"])
        assert client.get("/logs", params={"start_time": "invalid"}).status_code == 400
        response = client.post("/ask-ai", json={"query": "Why did the connection fail?", "log_ids": [rows[0]["_id"]]})
        response.raise_for_status()
        events = [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith("data:")]
        result = events[-1]["result"]
        assert events[-1]["done"] and not result.get("error"), result
        assert result["context_count"] == 1 and result["mode"] in ("local", "ai")
        if not health.json()["ai_configured"]:
            assert result["mode"] == "local" and result["confidence"] == "LOW"
        assert client.post("/ask-ai", json={"query": "test", "log_ids": ["bad"]}).status_code == 400
        # Verify historical sample format, not just generated current logs.
        sample = Path(__file__).resolve().parents[1] / "sample_errors.log"
        historical = client.post("/upload-log", files={"file": (sample.name, sample.read_bytes())}).raise_for_status().json()
        for _ in range(60):
            job = client.get(f"/jobs/{historical['job_id']}").raise_for_status().json()
            if job["status"] in ("completed", "failed"):
                break
            time.sleep(1)
        assert job["status"] == "completed" and job["processed_count"] == 10, job
        sample_rows = client.get("/logs", params={"job_id": historical["job_id"], "page_size": 100}).raise_for_status().json()
        assert {row["level"] for row in sample_rows["logs"]} >= {"INFO", "WARN", "ERROR", "CRITICAL", "FATAL"}
        current = client.get("/analytics", params={"window": "24h"}).raise_for_status().json()
        all_logs = client.get("/analytics", params={"window": "all"}).raise_for_status().json()
        assert all_logs["total_logs"] >= current["total_logs"]
        assert all_logs["total_logs"] >= 13
        service_response = client.post("/ask-ai", json={"query": f"Why did {service} fail?"}).raise_for_status()
        service_events = [json.loads(line[5:]) for line in service_response.text.splitlines() if line.startswith("data:")]
        assert service_events[-1]["result"]["context_scope"] == "matching services"
        assert service_events[-1]["result"]["context_count"] == 3
        print("PASS: upload, queue, persisted logs, pagination, filters, analytics, SSE, historical sample, validation")


if __name__ == "__main__":
    run()
