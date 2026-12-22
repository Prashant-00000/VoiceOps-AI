# Prompt Registry & Paired Experimentation

## 1. Immutable Prompt Registry (`backend/app/experiments/prompt_registry.py`)

- Every prompt version stores a **SHA-256 `content_hash`** over normalized text.
- Duplicate content within the same `prompt_type` is blocked by unique constraint `uq_prompt_type_hash`.
- Prompts referenced by any experiment or conversation are **locked immutable** (`PUT /api/v1/prompts/{id}` returns `HTTP 409 Conflict`).
- Unified text diffs (`GET /api/v1/prompts/diff`), version activation, and instant rollback are supported.

## 2. Stratified 80 / 40 Dataset Split

Generated deterministically via `scripts/generate_dataset.py --seed 42`:
- **80 Development (`dev`) borrowers** — used to diagnose V1 failures and design candidate prompts.
- **40 Holdout (`holdout`) borrowers** — isolated for final evaluation only; scenario instructions are redacted by default on `GET /api/v1/scenarios`.
- All **15 personas** and all **3 languages** (`hinglish`, `hindi`, `english`) appear in both splits.
- `compute_dataset_hash()` records a canonical SHA-256 fingerprint of cohort fields inside each experiment.

## 3. Paired Experiment Discipline

When comparing Baseline V1 vs Candidate V2:
- Run on the **identical borrower cohort**, keeping `collections_model`, `borrower_model`, `evaluator_model`, `seed`, `temperature`, `max_turns`, call dates, and connection outcomes constant.
- Report `dev` and `holdout` results separately.
- `compare_experiments()` emits explicit warnings if comparing mock vs real, mismatched splits, mismatched models, or mismatched cohorts.
- **Statistical Uncertainty:** Reports both marginal **Wilson 95% confidence intervals** and **paired discordant-pair Wald 95% CI + McNemar chi-square** (`b = gains`, `c = losses`) on matched borrowers.
- **Limitations:** With small cohorts (`n <= 80`), CIs are wide; external LLM seeds do **not** guarantee deterministic sampling across API calls.

## 4. V1 → V2 Workflow Rule

Prompt V2 is **never auto-generated**. Workflow:
1. Run V1 on `dev` (`EXP_574114680E` mock baseline completed; real Groq run awaits `GROQ_API_KEY`).
2. Inspect failures, root causes, and drop-offs.
3. Human reviews and approves V2 hypothesis and prompt text.
4. Execute paired V1 vs V2 on `dev`, then evaluate `holdout` once.
