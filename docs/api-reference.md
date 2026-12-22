# API Reference

Interactive OpenAPI/Swagger docs are served at `http://localhost:8000/docs` when the backend is running.

All domain routes are prefixed with `/api/v1`.

## Health & Probes

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health/live` | Liveness probe (process alive, no external dependencies). |
| `GET` | `/health/ready` | Readiness probe (DB connectivity + Redis/worker/Groq status). |
| `GET` | `/health` | Combined health summary. |

## Borrowers & Scenarios (`foundation.py`)

| Method | Path | Auth / Privacy |
| --- | --- | --- |
| `GET` | `/api/v1/borrowers` | Redacts `persona`, `expected_outcome`, `acceptable_outcomes`, `dummy_birth_year` **by default** (`include_hidden=true` requires admin auth in prod). |
| `GET` | `/api/v1/borrowers/{id}` | Same default redaction policy. |
| `GET` | `/api/v1/scenarios` | Redacts `holdout` instructions unless `include_holdout_details=true` AND admin authorized. |

## Prompt Registry (`prompts.py`)

- `GET /api/v1/prompts` — List versions (`?prompt_type=collections|borrower|evaluator`).
- `GET /api/v1/prompts/diff?base=v1&target=...` — Unified diff + SHA-256 hashes.
- `GET /api/v1/prompts/{id}` — Version detail including `locked` boolean.
- `POST /api/v1/prompts` — Create immutable hashed version.
- `PUT /api/v1/prompts/{id}` — Edit draft prompt only (`409 Conflict` if referenced by experiments/conversations).
- `POST /api/v1/prompts/{id}/activate` | `POST /api/v1/prompts/{id}/rollback`.

## Conversations (`conversations.py`)

- `POST /api/v1/conversations` — Start `manual` or run `automated` conversation (`ignore_call_window=true` returns `403` outside `APP_ENV=test`).
- `GET /api/v1/conversations` — Paginated list with filters (`outcome`, `language`, `prompt_version_id`, `experiment_id`, `dataset_split`, `failure_category`, `search`, `is_mock`).
- `GET /api/v1/conversations/{id}` — Full transcript, state transitions, safety events, API usage.
- `POST /api/v1/conversations/{id}/messages` — Submit one manual borrower message.

## Evaluation & Root Cause (`evaluations.py`)

- `POST /api/v1/conversations/{id}/evaluate` — Run 3-layer hybrid evaluation + RCA.
- `GET /api/v1/conversations/{id}/evaluation` — Retrieve persisted evaluation (`404` if unevaluated).
- `GET /api/v1/conversations/{id}/root-cause` — List root cause suggestions (`is_confirmed=false` until human confirms).
- `PATCH /api/v1/root-causes/{id}` — Confirm, reject, or modify root cause while preserving original automated classification.

## Voice AI Pipeline (`voice.py`)

- `POST /api/v1/voice/transcribe` — Multipart upload (rate-limited 30/min, magic-byte validated).
- `POST /api/v1/voice/synthesize` — Text → audio (rate-limited 40/min, enforces safety guardrail checks).
- `POST /api/v1/voice/conversations/{id}/turn` — Complete voice turn (rate-limited 25/min, atomic `client_turn_id` dedup, never sends blocked text to TTS).

## Experiments & Background Jobs (`experiments.py`)

- `GET /api/v1/workers/health` — Honest Redis connectivity + `pidbox` worker presence status.
- `GET /api/v1/experiments/estimate` — Groq request, token, and USD cost estimate.
- `POST /api/v1/experiments` *(API-key protected when set)* — Create experiment + pending `ExperimentRun` rows.
- `GET /api/v1/experiments` | `GET /api/v1/experiments/{id}`.
- `POST /api/v1/experiments/{id}/start` *(API-key protected, rate-limited 20/min)* — `dispatch_mode`: `celery` (returns `503` if no worker) or explicit `local_sync`.
- `POST /api/v1/experiments/{id}/cancel` | `/resume` | `/runs/{run_id}/retry`.
- `GET /api/v1/jobs/{job_id}` | `GET /api/v1/jobs/{job_id}/events` (SSE).

## SQL Analytics, Reports & Observability (`analytics.py`, `reports_obs.py`)

- `GET /api/v1/analytics/funnel` — Nested SQL CTE conversion funnel.
- `GET /api/v1/analytics/metrics` — Funnel + language/persona/prompt/outcome/root-cause/latency breakdowns.
- `GET /api/v1/analytics/comparison?exp_a=...&exp_b=...` — Paired McNemar comparison.
- `GET /api/v1/analytics/export/csv` — RFC 4180 CSV download.
- `GET /api/v1/reports` | `POST /api/v1/reports` *(API-key protected)* | `GET /api/v1/reports/{id}/markdown` | `/pdf`.
- `GET /api/v1/observability` — Health, LLM latency/cost, Voice STT/TTS telemetry, failed jobs, recent API events.
