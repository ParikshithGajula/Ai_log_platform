# Reliability upgrade

## Audit findings addressed

- Bundled sample format was not parsed; CRITICAL/FATAL were lost, UTC offsets were discarded. Parser supports sample and JSON logs, preserves raw lines, normalizes timestamp offsets, marks inferred dates.
- Anomaly scoring used an invented half-rate baseline for one bucket and only ERROR. Replaced with documented batch-local error-rate heuristic, including CRITICAL/FATAL.
- Health reported success for unavailable dependencies; now returns 503, UI reads actual flags.
- Dotenv loaded after database initialization, worker was configured independently, queue publishing blocked async API and could leave orphaned queued jobs. Shared settings and offloaded enqueue with failure status.
- File upload read the entire file, accepted invalid binary via replacement decoding, used inconsistent limits. Bounded read, UTF-8 validation, matching limits, case-insensitive extension and per-line / total-line bounds.
- Jobs lacked log associations and repeat deliveries could insert duplicates. Added job/source fields, stable per-job/line IDs and bulk upserts, progress, retry of DB errors.
- Historical files were excluded from Overview; charts incorrectly displayed anomaly score threshold on count axis. Range selector, consistent aggregation and UTC hour labels.
- AI ignored questions, selected latest logs regardless of relevance, simulated streaming, masked provider errors as diagnosis. Now questions and bounded selected/search evidence are passed through, citations validated, errors visibly fall back to local summaries.
- SSE client swallowed parse errors and could hang forever; now parses complete frames, validates HTTP status, handles truncation, timeout and cancellation.
- Upload selection locked after completion, failed states were invisible, polling could overlap and search responses race. Fixed lifecycle, visible errors, bounded polling, abort/debounce, filter persistence and mobile navigation.
- Removed an unused fake Dashboard component, unused starter files, and unintegrated FAISS/embedding code/dependencies. No vector-search claim remains.
- Original seed script erased the database; replaced with non-destructive sample upload.
- Committed dotenv file contained a placeholder and inconsistent configuration. Removed it, added safe examples, shared Docker settings, local-only bindings, non-root backend and same-origin Nginx proxy.
- API had no access control. Added optional shared token with explicit required-token mode for public Render API, not multi-tenant authentication.
- Existing smoke script could pass zero rows or an error response; replaced with strict integration assertions. CI checks real service composition in addition to unit tests and build.

## Compatibility changes

Upload now returns HTTP 202 (accepted), timestamps include UTC offsets, CRITICAL/FATAL remain distinct levels, analytics defaults to all stored events, and /analyze requires the same request body as /ask-ai. /logs retains the legacy anomaly_threshold alias and /analytics retains hourly_data. Existing rows previously parsed incorrectly remain unchanged; re-upload historical input if desired (creates a separate job). Previous demo artifacts are illustrative, not current test output.

## Remaining limitations

- No live provider call without a valid API key. Model-generated conclusions can be wrong even with validated references.
- No continuous live-tail, per-user authorization, rate limiter, exact-once guarantee, persistent semantic vector index, or distributed anomaly history.
- Error scores and confidence are heuristics, not calibrated predictions. Inferred timestamps are approximations.
- Retention/index changes and public hosting need operator validation. Test CI does not deploy to production.

## Verification (2026-12-31)

- 24 backend regression tests passed; Python compile and dependency consistency checks passed.
- 4 frontend SSE tests passed; ESLint and Vite production build passed.
- Real MongoDB 7.0.14 + Redis 7.2.4 + Celery worker + FastAPI on loopback: end-to-end passed (3 generated and 10 bundled historical log events). Verified auth, invalid uploads, job transitions/counts, pagination, severity and text filters, analytics windows, selected and service-aware AI context, and local-mode SSE.
- Re-delivery of completed jobs and replay of incomplete jobs preserved stored event counts.
- Real service run exposed incompatible original redis-py 5.0.4/Kombu transport; compatible Celery/Redis dependencies now verified.
- Docker CLI/daemon unavailable locally, so Compose and Nginx container validation is delegated to the integration CI job. Browser-level interaction and actual OpenAI response with a paid key were not tested locally. No deployment was performed.
