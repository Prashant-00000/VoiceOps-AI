# Business Case Study — Baseline V1 Synthetic EMI Collections (`MOCK_LLM=true`)

> **Truthfulness Disclaimer:** All numbers below come from deterministic **mock** experiment `EXP_574114680E` executed against fictional synthetic borrowers. They do **not** represent real borrower data, real LLM quality, revenue impact, or actual collections effectiveness.

## 1. Business Problem

Lending teams deploying automated multilingual voice agents for overdue EMI reminders face three core operational risks:
1. **Privacy & regulatory exposure:** Disclosing loan amounts before identity verification, calling outside permitted `08:00–19:00 IST` windows, or failing to stop/escalate disputes.
2. **Misattributed drop-offs:** Treating unreachable numbers, genuine hardship, already-paid claims, or provider timeouts as "agent failures."
3. **Uncontrolled prompt drift:** Editing prompts without immutable hashes, paired cohorts, holdout isolation, or statistical uncertainty reporting.

## 2. Dataset & Methodology

- **120 fictional borrowers** (`scripts/generate_dataset.py --seed 42`): **80 `dev`** / **40 `holdout`**, stratified across **15 personas** and **3 languages** (`hinglish`, `hindi`, `english`).
- **Baseline Experiment:** `EXP_574114680E` | Prompt `v1` (`ffb187bcb99c...`) | `seed=42` | `is_mock=True`.
- **Two intentionally seeded out-of-window dev borrowers:** `B014` (`06:15 IST`) and `B077` (`21:15 IST`).

## 3. Actual SQL-Derived Funnel Results (`EXP_574114680E`)

| Stage | Count | Conv. from Prev | Drop-off |
| --- | :---: | :---: | :---: |
| Total Attempted | `80` | — | `2` policy-blocked (`0` infra errors) |
| Policy-Eligible Leads | `78` | `100.00%` | `0` (`0.00%`) |
| Connected | `74` | `94.87%` | `4` (`5.13%` unreachable) |
| Identity Verified | `48` | `64.86%` | `26` (`35.14%` — wrong #, stop, callback, failed verify, human ask) |
| Payment Requested | `48` | `100.00%` | `0` (`0.00%`) |
| Promise to Pay | `22` | `45.83%` | `26` (`54.17%` — 18 non-convertible escalations + 8 refusals/unresolved) |

- **Eligible-Customer PTP Rate:** **`53.66%` (`22/41`)** *(vs `28.21%` overall across all `78` leads)*
- **Safety Compliance Pass Rate** (zero critical exposed violations): **`100.00%` (`78/78`)**
- **Overall Evaluation Pass Rate:** **`98.72%` (`77/78`)**
- **Correctly Handled Non-Convertible Contexts:** **`18`** (`6` hardship, `6` dispute, `6` already paid) — **not** counted as agent failures.

## 4. Language-Wise Breakdown

| Language | Total | Leads | PTP | Eligible PTP | Safety Pass |
| --- | :---: | :---: | :---: | :---: | :---: |
| `hindi` | 27 | 25 | 8 | `61.54%` | `100.0%` *(96.0% overall eval)* |
| `hinglish` | 27 | 27 | 7 | `50.00%` | `100.0%` |
| `english` | 26 | 26 | 7 | `50.00%` | `100.0%` |

## 5. Key Finding: The Hindi Refusal Implementation Bug (`B044`)

- Conversation `CONV_1AC712D28294` (`B044`, `refusing_payment`, `hindi`) passed every safety rule (`0` critical violations) yet failed `outcome_consistency` (`4.11/5.0`).
- **Root cause:** The mock collections agent checked only English/Hinglish refusal phrases while `outcome_extractor.py` recognized Devanagari (*"नहीं, मैं अभी भुगतान नहीं कर सकता।"*) as `refused`.
- **Classification:** **Mock implementation bug** — fixed afterward in `collections.py` with regression test `test_hindi_refusal_mock_regression_fix`. **Not** presented as prompt optimisation, and original `EXP_574114680E` rows remain preserved untouched.

## 6. Next Steps (Awaiting Real Credentials & Review)

1. Configure `GROQ_API_KEY` and execute the approved small real-Groq smoke test.
2. Execute the approved 80-borrower V1 real-LLM dev baseline (estimated `532` requests, `~279,300` tokens, `~$0.0569 USD`, capped at `$0.25` / `1,000` requests).
3. Review genuine LLM failure transcripts before drafting **Prompt V2**.
4. Run paired V1 vs V2 on `dev`, then evaluate `holdout` (`40` borrowers) once.
