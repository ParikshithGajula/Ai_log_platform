# AI Log Platform

A full-stack log intelligence project built with React, FastAPI, MongoDB, Redis and Celery. Upload a log file, process it asynchronously, inspect normalized events and error-rate anomalies, and ask an AI assistant for evidence-limited incident analysis.

## Quick start (Docker)

Prerequisites: Docker Engine/Desktop with Compose v2. On Windows use Docker Desktop with its Linux container backend.

```sh
# Optional: copy .env.example to .env and fill in overrides.
docker compose up --build -d --wait
```

- Dashboard: http://localhost:3000
- API documentation: http://localhost:8000/docs
- Health: http://localhost:8000/health

Open **Monitor**, upload `sample_errors.log`, and wait for the job to complete. The upload automatically filters the table to that job. Go to Overview (All logs) to see historical event counts; expand a log and select **Analyze this log** to restrict the AI context. The sample has 10 events, including CRITICAL and FATAL. No paid AI key is required to use the core platform; AI Analysis shows an explicitly labeled local summary if a key is absent or the provider fails.

To stop services (preserving data): `docker compose down`. Avoid `down -v` unless intentionally deleting the local database and queue volumes.

## Architecture

```text
Browser (React) --> Nginx /api --> FastAPI --> MongoDB (logs, jobs)
                                    |
                                    +--> Redis broker --> Celery worker
                                    |                        |
                                    |                 parse -> score -> upsert
                                    |
                                    +--> OpenAI API (optional, bounded log evidence)
```

| Component | Responsibility |
|---|---|
| FastAPI | Validation, job creation, search, analytics, SSE analysis |
| Celery / Redis | Background ingestion and retry handling |
| MongoDB | Indexed log documents, job metadata and analytics |
| LogParser | Application, bracketed ISO, syslog, access and JSON logs |
| AnomalyDetector | Batch-local hourly error rate and relative deviation |
| AIAnalyzer | Evidence-limited structured RCA or local summary |
| React | Upload, job polling, dashboard, filtering, AI context |

The detector produces a heuristic score in [0,1], not an ML model or a calibrated probability. Per service, error rates are compared against other hourly buckets in the same upload, with absolute error rate as a fallback. ERROR, CRITICAL and FATAL count as errors. Missing/unparseable timestamps use ingestion time and are marked inferred. Offset-aware timestamps are normalized to UTC; syslog without year/timezone assumes the most recent calendar year in UTC.

Retrying the same job uses stable per-line ObjectIds and upserts rather than duplicating rows. Deliberately uploading the same file again creates a separate job. A permanently failed job may retain previously written rows, visible by job ID. The system is single-workspace and does not promise distributed exactly-once processing.

## Configuration

| Variable | Default / purpose |
|---|---|
| MONGO_URI | MongoDB connection string (same for API/worker) |
| MONGO_DB | log_platform |
| REDIS_URL | Redis broker URL |
| CELERY_RESULT_BACKEND | Defaults to REDIS_URL |
| OPENAI_API_KEY | Optional; never put it in frontend code |
| OPENAI_MODEL | gpt-4o; configurable supported model |
| APP_API_TOKEN | Shared private access token; blank for local-only demo |
| REQUIRE_API_TOKEN | Set true to refuse public startup without a token |
| MAX_UPLOAD_BYTES | 10485760 (10 MiB hard maximum) |
| CORS_EXTRA_ORIGINS | Comma-separated explicit external frontend origins |
| LOG_TTL_DAYS | Optional retention by event timestamp; unset retains logs |
| VITE_API_URL | /api for Docker; backend URL for static deployments |
| VITE_BASE_PATH | / for standard deployments; /Ai_log_platform/ for Pages |

For Docker, edit the root .env (copy from .env.example). For running Python directly, copy backend/.env.example to backend/.env and configure it. Never commit real secrets. Changing TTL requires reviewing the existing Mongo TTL index; it can permanently delete historical logs.

## Local development (without Docker)

Start MongoDB and Redis locally (or provide connection strings), then:

```sh
cd backend
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

In a second terminal, in backend with the same virtual environment:

```sh
celery -A celery_worker:celery_app worker --loglevel=info
# Windows only, for local development, append --pool=solo
```

In a third terminal:

```sh
cd frontend
npm ci
npm run dev
```

Use http://localhost:5173. The frontend defaults to http://localhost:8000. For API-backed sample data, upload the file in the UI or run `python backend/seed_data.py` from the root (it does not delete any existing data).

## API

When APP_API_TOKEN is set, all data endpoints require `Authorization: Bearer <token>`. Health remains public so deployment health checks can work.

| Method | Path | Purpose |
|---|---|---|
| GET | /health | Dependency status; returns 503 if MongoDB or Redis is down |
| POST | /upload-log | Multipart UTF-8 .log/.txt, up to 10 MiB, 100,000 lines and 256 KiB per line; returns 202 and job ID |
| GET | /jobs/{job_id} | Status, processed count and failure reason |
| GET | /logs | Pagination, service, severity, message full-text, score, start/end ISO timestamps, job_id |
| GET | /analytics?window=all | all / 24h / 7d; counts, top services, latest 24 active hourly buckets (UTC) |
| POST | /ask-ai | JSON question, optional Mongo log IDs, model; SSE |
| POST | /analyze | Compatibility alias for /ask-ai |
| POST | /stream | SSE snapshot of latest ten logs (not continuous live-tail) |

AI SSE sends an initial context status event and a final JSON result, not fake token-by-token model output. Results include mode (ai/local), confidence, severity, affected services, evidence IDs, context scope and suggested actions. The AI cannot prove impact or root cause from logs alone. Log messages are untrusted data; common secret patterns are redacted before provider calls, but sanitization is not exhaustive. Never upload confidential logs unless authorized; when configured, the chosen external model receives selected evidence.

## Test and build

```sh
python -m pip install -r backend/requirements.txt
python -m pytest backend/tests -q
python -m compileall -q backend
cd frontend
npm ci
npm run lint
npm test
npm run build
```

With a disposable full stack running, from the repo root:

```sh
python backend/e2e_test.py
# Optional BASE_URL and APP_API_TOKEN environment variables.
```

The integration test writes generated and sample logs into the target database. Never run it against a production dataset. GitHub Actions runs backend regression tests, frontend lint/stream tests/build, and a clean Docker Compose integration check (no OpenAI API credentials needed).

## Hosting

- Docker binds services to loopback by default; Nginx proxies /api to the backend and disables buffering for SSE.
- For GitHub Pages, configure the deployed HTTPS API in `frontend/.env.local` and run `npm run deploy` (this publishes separately to gh-pages). The predeploy script sets the Pages base.
- For Render, configure identical MongoDB/Redis settings for API and worker, set APP_API_TOKEN and the exact static frontend origin, and set VITE_API_URL to the public HTTPS backend URL. The blueprint may require a paid background worker and a supported Key Value plan. Review service settings before deploying; the blueprint is not a guarantee of free hosting.
- The dashboard prompts for the access token when enabled, storing it only in browser session storage. Do not set it in Vite environment variables. Use HTTPS for remote access and a strong random token.
- This is a single-user/controlled-demo application, not a public multi-tenant SaaS. Before production, add per-user auth and authorization, rate limits, secret management, migration/backup strategy, operational monitoring, and a log retention/privacy policy.

## Troubleshooting

- API startup: ensure MongoDB is available and indexes can be created.
- Health degraded: inspect Redis and MongoDB; `docker compose ps`, `docker compose logs backend worker`.
- Job queued: confirm worker is running and shares the API's Mongo and Redis settings.
- Historical logs: set Overview to All logs.
- Invalid AI result or quota: local summary is expected. Check provider configuration separately.
- Static site offline: verify VITE_API_URL, HTTPS and CORS; Vite substitutes configuration at build time.

See [UPGRADE_NOTES.md](UPGRADE_NOTES.md) for the audit findings and design tradeoffs.
