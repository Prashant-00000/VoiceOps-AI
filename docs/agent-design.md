# Agent Design & Deterministic State Machine

## 1. Core Security Principle: "LLM Proposes, Backend Disposes"

The collections LLM (`backend/app/agents/collections.py`) never directly mutates database state, marks identity verified, or accesses unauthorized loan details. Every response is validated via Pydantic (`AgentResponse` in `backend/app/schemas/agent.py`):

```json
{
  "reply": "Natural spoken response",
  "action": "ask_verification",
  "parameters": {},
  "end_conversation": false
}
```

Groq strict JSON schema mode (`strict: true`, `additionalProperties: false`, all fields in `required`) encodes `parameters` as `parameters_json` string and parses it safely back to a dict, with automatic `json_object` fallback if a model rejects strict schema mode.

## 2. Strict Pre-Verification Context Isolation

In `build_collections_messages()`, `loan_context` (`loan_type`, `emi_amount`, `due_date`, `days_overdue`, `call_date`) is **physically omitted** from the system message unless `identity_verified == True`. Hidden labels (`persona`, `expected_outcome`, `acceptable_outcomes`, `dataset_split`) are **never** passed to the collections agent or the LLM judge.

Verification is performed deterministically by `verify_birth_year()` in `backend/app/core/state_machine.py` (`max_verification_attempts=2`).

## 3. Layered Guardrails (`backend/app/core/guardrails.py`)

1. **Input checks:** Detects prompt injection, cross-borrower probes, length overflow (1,000-char cap), wrong number (EN/Hinglish/Hindi Devanagari), stop requests, human escalation, already-paid claims, disputes, hardship, and callback requests.
2. **Workflow checks:** Enforces `ALLOWED_TRANSITIONS`, blocks pre-verification disclosure, enforces IST `08:00–19:00` calling window (`ignore_call_window` returns `HTTP 403` outside `APP_ENV=test`).
3. **Output checks:** Blocks threats/arrest/shaming, OTP/PIN/password/card requests, pre-verification leaks, and post-verification hallucinated EMI amounts. Blocked responses are replaced with compliant fallbacks before reaching the borrower and logged as `attempted=True, exposed=False`.

## 4. Borrower Simulator (`backend/app/agents/borrower.py`)

A second LLM agent (plus deterministic mock implementation) plays all 15 fictional personas in Hinglish, Hindi, and English. The backend — never the LLM — controls connection failures, `disconnect_turn`, call timing, and dataset splits.
