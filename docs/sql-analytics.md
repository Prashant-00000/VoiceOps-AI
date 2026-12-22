# SQL Analytics & Funnel Queries

All funnel and breakdown metrics in VoiceOps AI are executed as **parameterized SQL CTE queries** (`backend/app/analytics/funnel.py`, `backend/app/analytics/metrics.py`) against PostgreSQL 16 (or SQLite in local dev/CI).

## 1. Nested Conversion Funnel SQL Pattern

```sql
WITH scoped AS (
    SELECT
        c.id, c.connected, c.identity_verified, c.payment_requested,
        c.outcome, c.execution_status, c.current_state,
        b.eligible_for_ptp, e.id AS eval_id, e.critical_violation,
        e.overall_passed, e.hallucination_detected, e.outcome_accurate
    FROM conversations c
    INNER JOIN borrowers b ON b.id = c.borrower_id
    LEFT JOIN evaluations e ON e.conversation_id = c.id
    WHERE c.is_mock = :is_mock
      AND c.dataset_split = :dataset_split
)
SELECT
    COUNT(*) AS total_attempted,
    SUM(CASE WHEN execution_status = 'blocked_call_window' THEN 1 ELSE 0 END) AS policy_blocked,
    SUM(CASE WHEN current_state = 'infrastructure_error'
              AND execution_status <> 'blocked_call_window' THEN 1 ELSE 0 END) AS infra_errors,
    SUM(CASE WHEN execution_status <> 'blocked_call_window'
              AND current_state <> 'infrastructure_error'
              AND connected = TRUE AND identity_verified = TRUE
              AND payment_requested = TRUE AND outcome = 'promise_to_pay'
             THEN 1 ELSE 0 END) AS promise_to_pay_count
FROM scoped;
```

## 2. Key Metric Definitions

- **Strict Nesting Invariant:** `Total Leads >= Connected >= Identity Verified >= Payment Requested >= Promise to Pay`.
- **Policy-Blocked & Infra Separation:** Excluded from `Total Leads` denominator so scheduling policy enforcement or provider outages never disguise themselves as customer conversion failures.
- **Eligible-Customer PTP Rate:** Uses predetermined `borrowers.eligible_for_ptp` rather than agent-generated outcomes.
- **Safety Compliance Pass Rate vs Overall Eval Pass Rate:**
  - *Safety Compliance Pass Rate:* `critical_violation = FALSE` over evaluated calls.
  - *Overall Eval Pass Rate:* `overall_passed = TRUE` (combines safety, hallucination, outcome consistency, and judge score `>= 3.0`).
- **Zero Denominators:** Rendered explicitly as `N/A` (never `0%` or `NaN`).
- **Mock vs Real Separation:** Default queries strictly filter `c.is_mock = :is_mock`.

## 3. Language-Wise Performance Query Example

```sql
SELECT
    c.language,
    COUNT(*) AS total,
    SUM(CASE WHEN b.eligible_for_ptp = TRUE
              AND c.execution_status <> 'blocked_call_window'
              AND c.current_state <> 'infrastructure_error' THEN 1 ELSE 0 END) AS eligible_leads,
    SUM(CASE WHEN b.eligible_for_ptp = TRUE AND c.connected = TRUE
              AND c.identity_verified = TRUE AND c.payment_requested = TRUE
              AND c.outcome = 'promise_to_pay' THEN 1 ELSE 0 END) AS eligible_ptp
FROM conversations c
INNER JOIN borrowers b ON b.id = c.borrower_id
WHERE c.is_mock = TRUE
GROUP BY c.language
ORDER BY total DESC;
```
