# System Architecture

## 1. Architectural Style: Modular Monolith + Separate Background Workers

VoiceOps AI uses a **modular monolithic FastAPI backend** paired with **Celery background workers** via Redis, avoiding unnecessary microservice overhead while keeping clean separation of concerns:

- `backend/app/api/routes/`: Thin HTTP/SSE controllers (`foundation`, `prompts`, `conversations`, `evaluations`, `experiments`, `analytics`, `reports_obs`, `voice`).
- `backend/app/core/`: Domain authority (`state_machine.py`, `conversation_engine.py`, `guardrails.py`, `security.py`, `logging_utils.py`, `exceptions.py`).
- `backend/app/agents/`: AI adapters (`collections.py`, `borrower.py`, `outcome_extractor.py`).
- `backend/app/services/`: External provider clients (`llm_client.py`, `speech_to_text.py`, `text_to_speech.py`).
- `backend/app/evaluation/`: Hybrid 3-layer QA (`rule_checks.py`, `guardian_adapter.py`, `llm_judge.py`, `root_cause.py`, `evaluator.py`).
- `backend/app/analytics/`: Parameterized SQL CTE analytics (`funnel.py`, `metrics.py`, `comparison.py`).
- `backend/app/experiments/`: Immutable registry & cohort estimator (`prompt_registry.py`, `runner.py`).
- `backend/app/workers/`: Celery app, tasks, and lease-based durable runner (`celery_app.py`, `tasks.py`, `job_runner.py`).
- `backend/app/reporting/`: Deterministic Markdown + ReportLab PDF generator (`generator.py`).

## 2. Key Architectural Decisions & Trade-offs

| Decision | Why Chosen | Alternative Considered | Trade-off |
| --- | --- | --- | --- |
| FastAPI modular monolith | Strong Pydantic v2 contracts, async SSE streaming, auto OpenAPI docs, simpler deployment | Microservices / Flask | Single deployable scales vertically first; split workers horizontally via Celery |
| PostgreSQL 16 (`JSONB`) + SQLite test parity | ACID transactions, `SELECT ... FOR UPDATE`, real SQL CTE analytics, rich indexing | MongoDB / pure ORM aggregation | Schema migrations required; `JSON().with_variant(JSONB(), "postgresql")` keeps tests fast |
| Redis + Celery | Proven Python task queue, retries/backoff, `acks_late`, also powers rate limiting & atomic turn dedup | FastAPI `BackgroundTasks` | Requires Redis broker & worker process; `BackgroundTasks` loses jobs on crash |
| Backend-enforced state machine | Prevents LLM from bypassing identity verification or mutating DB directly | Fully autonomous tool-calling agent | Slightly more explicit code; far stronger privacy & audit guarantees |
| Separate Mock / Real flags | Allows CI/testing without paid API keys without contaminating real metrics | Blending mock data silently | Extra `is_mock` filter plumbing across every query and UI view |

## 3. Data Flow (Single Voice Turn)

1. Browser records audio (`MediaRecorder`) and posts multipart upload to `POST /api/v1/voice/conversations/{id}/turn`.
2. Backend checks rate limit, acquires Redis atomic dedup key (`client_turn_id`), validates file extension + binary magic bytes, size, and duration.
3. Groq Whisper (`whisper-large-v3-turbo`) or mock STT transcribes audio; temp file deleted in `finally`.
4. `ConversationEngine.process_user_turn` runs input guardrails, backend birth-year check, context-isolated `CollectionsAgent`, output safety check, and state transition persistence.
5. **Only** the final safe `Message.content` is sent to TTS (`gTTS` fallback or mock WAV); raw blocked outputs are never synthesized.
6. Telemetry (`stt_latency_ms`, `llm_latency_ms`, `tts_latency_ms`, `end_to_end_ms`) persists in `api_usage` and returns to the browser for playback.
