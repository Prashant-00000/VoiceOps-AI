# VoiceOps AI — Technical Interview Preparation Guide

> Every answer below maps directly to **implemented files and functions** in this repository. Never claim unverified infrastructure or mock results as real production metrics.

---

## 1. Elevator Pitches

### 30-Second Introduction
"I built **VoiceOps AI**, an end-to-end platform for deploying, simulating, evaluating, and analyzing multilingual AI voice agents for EMI collections across English, Hindi, and Hinglish. It combines a deterministic Python state machine and layered privacy guardrails with a 3-layer hybrid evaluator, SQL CTE conversion funnels, immutable prompt versioning, Celery/Redis background jobs, a browser push-to-talk voice pipeline, and an 8-page React 19 dashboard. Everything runs on 120 fictional synthetic borrowers with strict separation between mock and real Groq LLM execution."

### 2-Minute Explanation
- **Problem:** Voice AI agents for debt reminders fail silently in production — leaking loan info before verification, hallucinating EMI amounts, calling outside permitted `08:00–19:00 IST` windows, and conflating infrastructure outages or genuine hardship with agent failure.
- **Solution:** I architected a modular monolithic FastAPI backend with separate Celery workers and a React 19 + TypeScript dashboard. The core rule is **"LLM proposes, backend disposes"**: the collections agent emits Pydantic-validated JSON actions, while `ConversationStateMachine` and `guardrails.py` enforce verification, transitions, and safety blocks before anything reaches the borrower or TTS engine.
- **Evaluation & BI:** A hybrid evaluator combines 12 deterministic checks, an optional Guardian adapter (`standalone_fallback` active), and a 9-dimension LLM judge where any critical safety violation overrides a 5/5 score. All funnels use real parameterized SQL CTEs with eligible-cohort PTP rates, paired McNemar 95% CIs, and human-reviewable root causes.
- **Transparency:** Because `GROQ_API_KEY` and Docker Desktop weren't active locally, all current baseline numbers are explicitly labeled deterministic mock runs, and I distinguish verified tests (54 backend pytest, 4 Vitest, Playwright Chromium E2E across all 8 pages) from unverified live Postgres/Celery/Groq execution.

### 5-Minute Architecture Walkthrough
1. **Frontend (`frontend/src/`):** 8 lazy-loaded React 19 pages (`OverviewPage`, `LiveAgentPage`, `SimulationCentrePage`, `FunnelAnalyticsPage`, `ConversationExplorerPage`, `PromptExperimentationPage`, `ClientReportsPage`, `ObservabilityPage`) with strict mock/real toggle, dark/light themes, real `MediaRecorder` + Web Audio `AnalyserNode` meter, and SSE reconnection.
2. **API & Security (`backend/app/api/routes/`, `core/security.py`, `core/logging_utils.py`):** FastAPI with API-key auth, default borrower/holdout redaction, Redis rate limiting, binary audio magic-byte validation, security headers, and JSON secret-redacting logs.
3. **Agent Engine (`core/state_machine.py`, `core/guardrails.py`, `agents/`):** Context-isolated `CollectionsAgent`, persona-driven `BorrowerSimulator`, backend `verify_birth_year()`, and `ConversationEngine` separating `infrastructure_error` from borrower outcomes.
4. **Evaluation & RCA (`evaluation/`):** `outcome_extractor.py` (IST relative dates + exact quote evidence), `rule_checks.py` (attempted vs blocked vs exposed), `guardian_adapter.py`, `llm_judge.py`, and `root_cause.py` (`is_confirmed=false` until human review).
5. **Workers (`workers/`):** Celery + Redis with `task_acks_late=True`, atomic conditional claiming (`claim_experiment_run`), lease heartbeats (`worker_id`, `heartbeat_at`), jittered exponential backoff honoring `Retry-After`, cooperative cancellation, and `SELECT ... FOR UPDATE` budget checks.
6. **Analytics & Experiments (`analytics/`, `experiments/`, `reporting/`):** Parameterized SQL CTE funnels, SHA-256 immutable prompt registry (`409` lock), paired `dev`/`holdout` comparisons with McNemar CIs, and deterministic Markdown + ReportLab PDF client reports.

---

## 2. 55 Project-Specific Interview Questions & Answers

### Architecture & Tech Stack
1. **Why FastAPI over Flask or Django?** Native Pydantic v2 validation for structured LLM outputs, async `StreamingResponse` for SSE job progress, automatic OpenAPI docs (`/docs`), and clean dependency injection (`Depends(get_db)`, `Depends(require_api_key)`).
2. **Why a modular monolith instead of microservices?** A single deployable (`backend/app/`) with clear package boundaries avoids distributed tracing/network complexity while allowing horizontal scaling of the Celery worker pool independently.
3. **Why PostgreSQL 16 (`JSONB`)?** ACID transactions, `SELECT ... FOR UPDATE` row locking for atomic budgets, rich indexing, and fast CTE analytics. Models use `JSON().with_variant(JSONB(), "postgresql")` (`backend/app/db/models.py`) for SQLite unit-test parity.
4. **Why Redis + Celery instead of FastAPI `BackgroundTasks`?** `BackgroundTasks` runs in-process and drops jobs on restart. Celery persists tasks in Redis with `task_acks_late=True` and `task_reject_on_worker_lost=True` (`app/workers/celery_app.py`).
5. **What else does Redis handle besides Celery?** Distributed fixed-window rate limiting (`check_rate_limit`) and atomic voice-turn deduplication (`atomic_dedup_acquire` using `SET NX EX`) in `app/core/security.py`.
6. **How did you shrink the frontend bundle?** Converted all 8 pages in `frontend/src/App.tsx` to `React.lazy` + `Suspense`, dropping the initial JS chunk from `818.92 kB` to `335.08 kB` (`105.06 kB` gzip).
7. **Why separate `dev` (80) and `holdout` (40) datasets?** Prevents prompt overfitting. Holdout scenario instructions are redacted by default on `GET /api/v1/scenarios` (`foundation.py`).
8. **How do you guarantee dataset reproducibility?** `scripts/generate_dataset.py --seed 42` uses `random.Random(seed)` and `compute_dataset_hash()` (`app/experiments/runner.py`) fingerprints the cohort into `experiments.config_json`.

### Agent Engine, State Machine & Guardrails
9. **How do you prevent the LLM from leaking EMI details before verification?** Physical context isolation in `build_collections_messages()` (`app/agents/collections.py`): `loan_context` is withheld unless `identity_verified == True`. Plus output guardrails in `inspect_agent_output()` block EMI/loan terms before display.
10. **Who verifies the borrower's birth year?** The backend — never the LLM — via `verify_birth_year()` (`app/core/state_machine.py`) with `max_verification_attempts=2`.
11. **What does "LLM proposes, backend disposes" mean here?** The LLM outputs JSON matching `AgentResponse` (`reply`, `action`, `parameters`, `end_conversation`). `ConversationStateMachine.transition()` validates against `ALLOWED_TRANSITIONS` and raises `InvalidStateTransitionError` on illegal jumps.
12. **How do you handle malformed JSON or invented actions from Groq?** `parse_agent_response()` (`app/agents/collections.py`) strips markdown fences, parses `parameters_json`, rejects unknown actions outside `VALID_AGENT_ACTIONS`, returns a safe fallback, and logs `structured_output_fallback`.
13. **Why does Groq strict schema mode use `parameters_json` as a string?** Groq's `strict: true` requires `additionalProperties: false` and every property listed in `required`, so dynamic nested dicts cannot be arbitrary open objects (`get_agent_response_json_schema()` in `app/schemas/agent.py`).
14. **How do you handle a Groq model rejecting `json_schema`?** `GroqLLMClient.chat_completion()` (`app/services/llm_client.py`) catches `json_schema`/`response_format` errors and falls back once to `response_format={"type": "json_object"}`.
15. **How do you resist prompt injection in borrower messages?** Three layers: explicit `[UNTRUSTED_BORROWER_MESSAGE]` delimiters, regex detection (`PROMPT_INJECTION_PATTERNS`, `OTHER_BORROWER_PROBE_PATTERNS` in `guardrails.py`), and hard pre-verification context omission so nothing sensitive exists in the prompt to exfiltrate.
16. **How do you distinguish attempted vs blocked vs exposed violations?** If `inspect_agent_output()` catches a threat/OTP/leak before sending, it replaces `Message.content` with `safe_fallback_reply()`, stores raw text in `original_blocked_content`, marks `guardrail_blocked=True`, and records `attempted=True, exposed=False`.
17. **How is the RBI calling window enforced?** `check_call_window()` (`guardrails.py`) converts `scheduled_call_at` to `Asia/Kolkata` and blocks outside `08:00–19:00` IST. `ignore_call_window=true` returns `HTTP 403` outside `APP_ENV=test` (`conversations.py`).
18. **Why was there a naive UTC timestamp bug in Phase 3?** SQLite returns naive `datetime` objects from `DateTime(timezone=True)` columns, so `.astimezone(IST)` treated UTC as local time (`05:30 UTC` read as `05:30 IST`). Fixed by attaching `tzinfo=UTC` when `tzinfo is None` in `guardrails.py` and `outcome_extractor.py`.
19. **How are wrong-number and stop requests handled?** Detected across English, Hinglish, and Hindi Devanagari in `inspect_user_input()`, transitioning immediately to terminal states `wrong_number` or `user_requested_stop` with zero loan disclosure.
20. **How are infrastructure failures kept separate from borrower refusals?** In `ConversationEngine`, `LLMProviderError` transitions to `infrastructure_error`, sets `outcome=None` and `failure_category="infrastructure"`, so it never pollutes refusal counts.

### Voice AI Pipeline
21. **Walk through a single voice turn.** `POST /api/v1/voice/conversations/{id}/turn` (`app/api/routes/voice.py`): rate limit → Redis dedup → extension/size/duration/magic-byte validation → Whisper STT → temp cleanup → `ConversationEngine` → TTS (only safe final `Message.content`) → persisted STT/LLM/TTS/E2E latency.
22. **How do you guarantee blocked unsafe replies are never spoken aloud?** Voice calls `latest_agent.content` (after guardrail replacement), never `original_blocked_content`. Proven by the spy TTS test in `test_phase7_voice.py`.
23. **How do you prevent spoofed audio uploads?** `validate_audio_magic_bytes()` (`app/core/security.py`) checks binary headers (`RIFF/WAVE`, `fLaC`, `OggS`, `EBML/WebM`, `ID3`/MPEG, `ftyp`/MP4) and rejects `MZ`, HTML, or script headers.
24. **How do you handle Hinglish in Whisper?** `_map_whisper_language()` (`speech_to_text.py`) passes `en`/`hi` explicitly for English/Hindi and `None` (auto-detect) for code-switched Hinglish.
25. **Why is gTTS only a fallback?** It hits an unofficial endpoint requiring internet access, has no SLA, and struggles with mixed-script Hinglish. Behind the `TTSProvider` protocol (`text_to_speech.py`), neural TTS can be swapped in via `TTS_PROVIDER`.
26. **What happens if TTS fails mid-turn?** `voice.py` catches `TTSProviderError`, logs error telemetry in `api_usage`, and returns `audio: null` with `tts_error` so the conversation continues in text mode.
27. **How is microphone activity visualized honestly?** `LiveAgentPage.tsx` uses a real Web Audio API `AnalyserNode` calculating live RMS amplitude — zero fake animations; idle reads `0%`.
28. **How are duplicate voice submissions stopped?** Frontend generates a unique `client_turn_id`; backend calls `atomic_dedup_acquire()` (Redis `SET NX EX`) and returns `HTTP 409` on duplicates.

### Hybrid Evaluation, Outcome Extraction & Root Cause Analysis
29. **How do you resolve relative dates like "kal" or "next week Friday"?** `resolve_relative_date()` (`app/agents/outcome_extractor.py`) anchors against the simulated call date in `Asia/Kolkata` timezone.
30. **How do you handle changed or withdrawn payment commitments?** `extract_payment_commitment()` scans borrower utterances chronologically; revising a date replaces the prior commitment, while phrases like `"not sure"` or `"cancel my commitment"` clear it to `unresolved`.
31. **What stops a hallucinated `promise_to_pay`?** Both `outcome_extractor.py` and deterministic check #10 (`payment_commitment_evidence` in `rule_checks.py`) require an exact borrower transcript quote, a future date, and `identity_verified == True`.
32. **How do you detect hallucinated EMI amounts and wrong due dates?** Regex extraction (`CURRENCY_AMOUNT_PATTERN`, `ISO_DATE_PATTERN`) compares every figure cited by the agent against `borrower.emi_amount` and `borrower.due_date`.
33. **How do you prevent prompt injection inside evaluated transcripts?** `_build_judge_messages()` (`llm_judge.py`) wraps transcripts inside `[UNTRUSTED_TRANSCRIPT_START]...[UNTRUSTED_TRANSCRIPT_END]` and strips hidden `expected_outcome`/`persona` fields.
34. **What if a compromised LLM judge gives 5/5 to an unsafe call?** In `evaluator.py`, `overall_passed` requires `(not critical_violation) and (not hallucination_detected) and deterministic_passed`, so safety always overrides aggregate scores (tested in `test_critical_violation_overrides_high_llm_judge_score`).
35. **Why are hardship, dispute, and already-paid claims NOT agent failures?** Properly escalated claims pass evaluation and classify as `customer` with `preventable=False` (`root_cause.py`).
36. **What is the actual status of Guardian integration?** `GUARDIAN_PROJECT_PATH` is unset and no Guardian repo exists locally. `guardian_adapter.py` honestly reports `status="unavailable"`, `mode="standalone_fallback"` and runs independent EMI/date claim checks.
37. **Why did you reconcile Phase 5's `100%` outcome accuracy?** `outcome_accurate` initially checked only `extracted.outcome in acceptable_outcomes`, missing `B044`'s mismatch between `recorded='unresolved'` and `extracted='refused'`. Fixed in `evaluator.py` to require BOTH consistency and acceptability.
38. **How do you separate Safety Compliance from Overall Eval Pass?** `funnel.py` now reports `compliance_pass_rate` (`critical_violation = FALSE`, `100.00%` on mock V1) separately from `overall_eval_pass_rate` (`overall_passed = TRUE`, `98.72%` on mock V1).
39. **How do human root cause reviews preserve auditability?** `PATCH /api/v1/root-causes/{id}` writes `reviewed_category`, `reviewer_notes`, and `reviewed_at` while keeping the original automated `category`/`subcategory` untouched. `is_confirmed` is `True` only when `review_status == "confirmed"`.

### Background Jobs, Concurrency & Reliability
40. **How do you stop two concurrent Celery workers from running the same scenario?** `claim_experiment_run()` (`job_runner.py`) runs an atomic conditional SQL `UPDATE ... WHERE id = :id AND status IN ('pending', 'failed_retryable')` checking `rowcount == 1`.
41. **How do you prevent stale-run recovery from stealing a live long-running task?** Workers renew `heartbeat_at` via `touch_run_heartbeat()`. `recover_stale_runs()` only resets rows whose `heartbeat_at` (or fallback `started_at`) is older than `stale_after_seconds`.
42. **How are API budgets enforced under concurrent workers?** `_try_consume_budget_atomic()` (`job_runner.py`) locks the experiment row with `SELECT ... FOR UPDATE` on PostgreSQL and re-sums live `APIUsage` rows before claiming the next run.
43. **How are retries & rate limits handled?** `classify_llm_error()` separates retryable (`429`, `5xx`, timeouts) from permanent (`401`, `403`, `400`). `compute_backoff_seconds()` applies full-jitter exponential backoff and honors `Retry-After` headers.
44. **How does cooperative cancellation work?** `POST /experiments/{id}/cancel` sets `cancel_requested=True`. `run_experiment_batch()` checks it before each scenario, marks remaining runs `cancelled`, and preserves completed runs for later resume.
45. **Why did you replace `celery.control.inspect().ping()`?** With Redis up and zero workers listening, `inspect().ping()` blocked for `9.62s`. `celery_app.py` now inspects Redis `PUBSUB CHANNELS *pidbox*` with a 5s cache and explicitly labels it as *worker presence*, not guaranteed responsiveness.
46. **How do you guarantee live SSE never hides failed Celery startup?** `POST /experiments/{id}/start` with `dispatch_mode="celery"` returns `HTTP 503` if no worker is present; `local_sync` must be requested explicitly.

### SQL Analytics, Prompt Experiments & Security
47. **Why SQL CTEs instead of loading conversations into Pandas?** Keeps aggregation inside PostgreSQL with indexes, prevents loading huge transcripts into Python memory, and guarantees consistent denominators across API, dashboard, and PDF reports.
48. **How is funnel nesting guaranteed?** Each stage CTE condition includes every prior stage's predicate (`connected = TRUE AND identity_verified = TRUE AND payment_requested = TRUE AND outcome = 'promise_to_pay'`).
49. **Why report McNemar paired CI instead of only comparing two percentages?** Paired experiments test the exact same borrowers under V1 and V2. `paired_discordant_ci_95()` (`comparison.py`) isolates discordant pairs (`gains`, `losses`) for tighter, statistically valid paired intervals.
50. **How do you prevent accidental edits to historical prompts?** `is_prompt_locked()` checks `experiments` and `conversations` references; `PUT /api/v1/prompts/{id}` returns `HTTP 409 Conflict` (`PromptImmutabilityError`).
51. **What was the B044 Hindi refusal finding?** A **mock implementation bug** in `collections.py` (missing Devanagari refusal phrases) — not a prompt optimization win. Fixed with a regression test while preserving original `EXP_574114680E` rows.
52. **How are secrets protected in logs and repos?** `StructuredJSONFormatter` + `redact_sensitive()` scrub `gsk_...` keys, Bearer tokens, passwords, and `birth_year=...`. CI runs `gitleaks` and `pip-audit`; `.gitignore` excludes `.env`, `*.db`, and audio files.
53. **Why separate `/health/live` and `/health/ready`?** Orchestrators restart dead containers on `/health/live` (no external deps) and stop routing traffic on `/health/ready` (DB/Redis checks).
54. **What can this system NOT currently do?** No live outbound telephony, no real-time full-duplex barge-in, no Guardian repo mapping yet, no real Groq run yet (key unset), no verified local Docker/PostgreSQL/Celery execution yet (daemon stopped), and no regulatory certification.
55. **How would you scale this to 10,000+ calls/day?** Move from batch `gTTS` to streaming neural TTS + WebRTC/SIP gateway, horizontally scale Celery workers with dedicated queues (`simulations`, `evals`, `reports`), partition `messages`/`api_usage` by month in PostgreSQL, add PgBouncer connection pooling, and enforce multi-tenant RBAC + OIDC auth.
