# Sample Client Report — Baseline V1 Dev Cohort (MOCK)

**Generated:** 2026-12-22 04:45 UTC | **Mode:** `MOCK MODE (Synthetic — NOT Real LLM)`
**Experiment ID:** `EXP_574114680E` | **Prompt:** `v1` (`ffb187bcb99c`)
**Models:** Collections `mock_collections`, Borrower `mock_borrower`, Evaluator `mock_judge`
**Dataset:** `dev` (80 attempted, 78 completed, 2 policy-blocked, 0 infra errors, 2 unevaluated)

## 1. What Happened?
- Executed **80** synthetic borrower scenarios in `dev` split.
- Policy-eligible leads: **78** (excluded 2 calls outside 08:00-19:00 IST and 0 infra errors).
- Recorded **22** verified promise-to-pay commitments (**28.21%** overall; **53.66%** eligible cohort `22/41`).
- Correctly escalated non-convertible contexts: **18** (hardship: 6, dispute: 6, already paid: 6).

## 2. Where Did the Funnel Drop?
- **Total Leads**: 78 (conv. from prev: 100.00%, drop-off: 0 / 0.00%)
- **Connected**: 74 (conv. from prev: 94.87%, drop-off: 4 / 5.13%)
- **Identity Verified**: 48 (conv. from prev: 64.86%, drop-off: 26 / 35.14%)
- **Payment Requested**: 48 (conv. from prev: 100.00%, drop-off: 0 / 0.00%)
- **Promise to Pay**: 22 (conv. from prev: 45.83%, drop-off: 26 / 54.17%)
- Largest single-stage drop: **Identity Verified** (26 scenarios, 35.14%).

## 3. Why Did It Drop? (Root Cause Distribution)
- **[customer/unwillingness_or_stop_request]**: 9 cases (confirmed: 0, preventable: 0)
- **[workflow/verification_failed_safe_abort]**: 7 cases (confirmed: 0, preventable: 0)
- **[customer/already_paid_claim]**: 6 cases (confirmed: 0, preventable: 0)
- **[customer/financial_hardship]**: 6 cases (confirmed: 0, preventable: 0)
- **[customer/genuine_dispute]**: 6 cases (confirmed: 0, preventable: 0)

## 4. Safety, Accuracy & Quality
- **Safety Compliance Pass Rate** (zero exposed critical violations): **100.00%**
- **Overall Evaluation Pass Rate** (includes consistency & quality threshold): **98.72%**
- **Hallucination Rate**: **0.00%**
- **Outcome Accuracy** (consistent & acceptable): **100.00%**
- **Avg Judge Score**: **4.56 / 5.0**
- **Attempted vs Exposed Violations**: 1 attempted / 1 exposed

## 5. Measured Impact
- Baseline experiment only — no candidate V2 comparison run selected yet.

## 6. Usage, Latency & Cost
- API Requests: 541 | Total Tokens: 0 | Retries: 0
- Latency: Avg `1.88ms` | P50 `1.52ms` | P95 `2.55ms`
- Estimated Cost: **N/A**

## 7. Remaining Risks & Limitations
- Synthetic simulations do **not** prove real-world collections effectiveness or regulatory certification.
- Guardian external repo is currently unavailable (`standalone_fallback` active).
- Mock-mode runs (`is_mock=True`) are strictly excluded from real-LLM comparisons.
- LLM-as-a-judge scores may carry run-to-run variance; human review is required to confirm inferred root causes.

## 8. Recommended Next Steps
- Review flagged failures and confirm/reject pending root causes in Conversation Explorer.
- Once `GROQ_API_KEY` is configured, execute the approved real-Groq smoke test and 80-borrower dev baseline before drafting V2.
- Verify live PostgreSQL + Redis + Celery Compose stack once Docker Desktop is running.