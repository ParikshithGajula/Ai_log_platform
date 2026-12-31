"""Load bundled demo logs through the actual ingestion API (never deletes data)."""
import os
from pathlib import Path
import httpx

if __name__ == "__main__":
    token = os.getenv("APP_API_TOKEN", "")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    path = Path(__file__).resolve().parents[1] / "sample_errors.log"
    with path.open("rb") as file:
        response = httpx.post(os.getenv("BASE_URL", "http://localhost:8000") + "/upload-log",
                              headers=headers, files={"file": (path.name, file, "text/plain")}, timeout=30)
    response.raise_for_status()
    print(response.json())
