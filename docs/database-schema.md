# Database Schema & ER Diagram

Defined in [models.py](../backend/app/db/models.py) using SQLAlchemy 2.0 and versioned via Alembic:
- `2f69251ab4e9_initial_schema.py` — 12 core tables, foreign keys, unique constraints, composite indexes.
- `a8b3c1d4e5f6_add_run_lease_heartbeat.py` — `worker_id` and `heartbeat_at` lease columns on `experiment_runs`.

JSON fields use `JSON().with_variant(JSONB(), "postgresql")` for native PostgreSQL `JSONB` indexing/performance while keeping local SQLite tests identical.

```mermaid
erDiagram
    BORROWERS ||--|| SCENARIOS : has
    BORROWERS ||--o{ CONVERSATIONS : receives
    PROMPT_VERSIONS ||--o{ EXPERIMENTS : configures
    PROMPT_VERSIONS ||--o{ CONVERSATIONS : runs_with
    EXPERIMENTS ||--o{ EXPERIMENT_RUNS : tracks
    EXPERIMENTS ||--o{ CONVERSATIONS : groups
    EXPERIMENTS ||--o{ REPORTS : summarizes
    CONVERSATIONS ||--o{ MESSAGES : contains
    CONVERSATIONS ||--o{ STATE_TRANSITIONS : logs
    CONVERSATIONS ||--o| EVALUATIONS : assessed_by
    CONVERSATIONS ||--o{ ROOT_CAUSES : diagnosed_with
    CONVERSATIONS ||--o{ API_USAGE : meters
```

## Key Tables & Integrity Constraints

- **`borrowers`:** Synthetic borrower profiles (`dataset_split`: `dev`/`holdout`, `eligible_for_ptp`, `connection_status`, `disconnect_turn`, `scheduled_call_at`). Indexed on `(dataset_split, persona, preferred_language)`.
- **`scenarios`:** Unique `borrower_id` FK, `challenge_tags`, `borrower_instructions`, `expected_behavior`, `is_convertible`.
- **`prompt_versions`:** Unique `(prompt_type, content_hash)` prevents duplicate content; SHA-256 hash locks historical experiments.
- **`experiments`:** Stores exact models, prompt hash, seed, temperature, `is_mock`, progress counters, `config_json` (including `dataset_hash`, `policy_blocked_scenarios`, `infrastructure_error_scenarios`), and `cancel_requested`.
- **`experiment_runs`:** Unique `(experiment_id, borrower_id, attempt_number)` guarantees idempotency; `worker_id` + `heartbeat_at` support safe stale-run recovery.
- **`conversations`:** Tracks `current_state`, `execution_status`, `connected`, `identity_verified`, `emi_disclosed`, `payment_requested`, `outcome`, `failure_category`, `infrastructure_error`, `safety_events_json`.
- **`messages`:** Unique `(conversation_id, sequence_number)`. Keeps `guardrail_blocked` and `original_blocked_content` separate from displayed `content`, plus per-message `latency_ms`, `stt_latency_ms`, `tts_latency_ms`.
- **`state_transitions`:** Unique `(conversation_id, sequence_number)` audit trail of every transition.
- **`evaluations`:** Unique `conversation_id` FK; stores `deterministic_passed`, `critical_violation`, `attempted_violations`, `exposed_violations`, `hallucination_detected`, `outcome_accurate`, `average_score`, `overall_passed`, `evaluator_disagreement`, `guardian_status`, `evaluator_model`.
- **`root_causes`:** Keeps original automated fields (`category`, `subcategory`, `observed_evidence`, `inferred_cause`) alongside human review fields (`review_status`, `reviewed_category`, `reviewer_notes`, `reviewed_at`).
- **`api_usage`:** Logs LLM, STT, and TTS calls (`request_id`, `provider`, `model_name`, token counts, `audio_seconds`, `latency_ms`, `status`, `retry_count`, `estimated_cost_usd`).
- **`reports`:** Persisted Markdown content, JSON metrics snapshot, and PDF path.
