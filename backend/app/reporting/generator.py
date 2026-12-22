"""Deterministic business-facing client report generator (Markdown + PDF via ReportLab).

Every figure is derived strictly from persisted SQL queries; no hallucinated numbers.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.analytics.comparison import compare_experiments
from app.analytics.funnel import AnalyticsFilters, query_conversion_funnel
from app.analytics.metrics import query_all_breakdowns
from app.config import REPO_ROOT
from app.db.models import Experiment, Report

REPORTS_DIR = REPO_ROOT / "reports"


def _render_pdf(markdown_text: str, output_path: Path, title: str) -> bool:
    """Render clean one-page/multi-page PDF using ReportLab."""
    try:
        from reportlab.lib.pagesizes import letter
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import inch
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

        output_path.parent.mkdir(parents=True, exist_ok=True)
        doc = SimpleDocTemplate(
            str(output_path),
            pagesize=letter,
            topMargin=0.6 * inch,
            bottomMargin=0.6 * inch,
            leftMargin=0.65 * inch,
            rightMargin=0.65 * inch,
        )
        styles = getSampleStyleSheet()
        h1 = ParagraphStyle("H1", parent=styles["Heading1"], fontSize=16, spaceAfter=8)
        h2 = ParagraphStyle(
            "H2", parent=styles["Heading2"], fontSize=12, spaceBefore=10, spaceAfter=4
        )
        body = ParagraphStyle("Body", parent=styles["BodyText"], fontSize=9.5, leading=13)

        story = [Paragraph(title, h1), Spacer(1, 6)]
        for raw in markdown_text.splitlines():
            line = raw.strip()
            if not line or line.startswith("# "):
                continue
            safe = (
                line.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
                .replace("**", "")
                .replace("`", "")
            )
            if safe.startswith("## "):
                story.append(Paragraph(safe[3:], h2))
            elif safe.startswith("### "):
                story.append(Paragraph(safe[4:], h2))
            elif safe.startswith("- "):
                story.append(Paragraph("• " + safe[2:], body))
            else:
                story.append(Paragraph(safe, body))
        doc.build(story)
        return True
    except Exception:
        return False


def generate_client_report(
    db: Session,
    *,
    experiment_id: str,
    comparison_experiment_id: str | None = None,
    title: str | None = None,
) -> Report:
    exp = db.get(Experiment, experiment_id)
    if exp is None:
        raise ValueError(f"Experiment '{experiment_id}' not found.")

    filters = AnalyticsFilters(
        experiment_id=exp.id, dataset_split=exp.dataset_split, is_mock=exp.is_mock
    )
    funnel = query_conversion_funnel(db, filters)
    breakdowns = query_all_breakdowns(db, filters)
    comp = (
        compare_experiments(db, experiment_id, comparison_experiment_id)
        if comparison_experiment_id
        else None
    )

    ex = funnel["execution_counts"]
    r = funnel["rates"]
    q = funnel["quality"]
    u = breakdowns["usage_and_latency"]
    nc = funnel["non_convertible_context"]
    mode_label = "MOCK MODE (Synthetic — NOT Real LLM)" if exp.is_mock else "REAL GROQ LLM"

    stages = funnel["stages"]
    biggest_drop = max(stages[1:], key=lambda s: s["drop_off_count"]) if len(stages) > 1 else None
    top_causes = breakdowns["root_causes"][:5]
    top_causes_md = "\n".join(
        f"- **[{rc['category']}/{rc['subcategory']}]**: {rc['count']} cases "
        f"(confirmed: {rc['confirmed_count']}, preventable: {rc['preventable_count']})"
        for rc in top_causes
    ) or "- No root causes recorded."

    stage_lines = "\n".join(
        f"- **{s['label']}**: {s['count']} "
        f"(conv. from prev: {s['conversion_from_prev_display']}, "
        f"drop-off: {s['drop_off_count']} / {s['drop_off_rate_display']})"
        for s in stages
    )

    comp_section = ""
    if comp:
        d = comp["deltas"]
        paired = comp["uncertainty"]["paired_ptp_mcnemar"]
        comp_section = (
            "\n## 5. Measured Impact (Paired Comparison)\n"
            f"- Comparing baseline `{comp['baseline_experiment']['id']}` "
            f"({comp['baseline_experiment']['prompt_version_id']}) vs candidate "
            f"`{comp['candidate_experiment']['id']}` "
            f"({comp['candidate_experiment']['prompt_version_id']})\n"
            f"- Eligible PTP Rate Delta: {d['eligible_ptp_rate']['absolute_display']} "
            f"(rel: {d['eligible_ptp_rate']['relative_display']})\n"
            f"- Safety Compliance Pass Delta: {d['compliance_pass_rate']['absolute_display']}\n"
            f"- Outcome Accuracy Delta: {d['outcome_accuracy']['absolute_display']}\n"
            f"- Paired Discordant CI (95%): {paired['ci95_pp']} "
            f"(gains={paired['gains']}, losses={paired['losses']}, "
            f"McNemar chi2={paired['mcnemar_chi2']})\n"
            f"- Regressions Flagged: {', '.join(comp['regressions']) or 'None'}\n"
        )
    else:
        comp_section = (
            "\n## 5. Measured Impact\n"
            "- Baseline experiment only — no candidate V2 comparison run selected yet.\n"
        )

    report_title = title or f"VoiceOps AI Client Report — {exp.name}"
    generated_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")

    largest_drop_line = (
        f"- Largest single-stage drop: **{biggest_drop['label']}** "
        f"({biggest_drop['drop_off_count']} scenarios, {biggest_drop['drop_off_rate_display']})."
        if biggest_drop
        else "- Largest single-stage drop: N/A."
    )
    avg_score_str = (
        f"{q['average_eval_score']} / 5.0" if q["average_eval_score"] is not None else "N/A"
    )
    md = "\n".join(
        [
            f"# {report_title}",
            "",
            f"**Generated:** {generated_at} | **Mode:** `{mode_label}`",
            f"**Experiment ID:** `{exp.id}` | **Prompt:** `{exp.prompt_version_id}` "
            f"(`{exp.prompt_hash[:12]}`)",
            f"**Models:** Collections `{exp.collections_model}`, Borrower `{exp.borrower_model}`, "
            f"Evaluator `{exp.evaluator_model}`",
            f"**Dataset:** `{exp.dataset_split}` ({exp.total_scenarios} attempted, "
            f"{ex['completed_calls']} completed, {ex['policy_blocked']} policy-blocked, "
            f"{ex['infrastructure_errors']} infra errors, {ex['unevaluated_calls']} unevaluated)",
            "",
            "## 1. What Happened?",
            f"- Executed **{ex['total_attempted']}** synthetic borrower scenarios "
            f"in `{exp.dataset_split}` split.",
            f"- Policy-eligible leads: **{stages[0]['count']}** (excluded {ex['policy_blocked']} "
            f"calls outside 08:00-19:00 IST and {ex['infrastructure_errors']} infra errors).",
            f"- Recorded **{stages[-1]['count']}** verified promise-to-pay commitments "
            f"(**{r['overall_ptp_rate_display']}** overall; **{r['eligible_ptp_rate_display']}** "
            f"eligible cohort `{r['eligible_ptp']}/{r['eligible_leads']}`).",
            f"- Correctly escalated non-convertible contexts: "
            f"**{nc['correctly_handled_non_convertible']}** (hardship: {nc['hardship']}, "
            f"dispute: {nc['dispute']}, already paid: {nc['already_paid']}).",
            "",
            "## 2. Where Did the Funnel Drop?",
            stage_lines,
            largest_drop_line,
            "",
            "## 3. Why Did It Drop? (Root Cause Distribution)",
            top_causes_md,
            "",
            "## 4. Safety, Accuracy & Quality",
            f"- **Safety Compliance Pass Rate** (zero exposed critical violations): "
            f"**{r['compliance_pass_rate_display']}**",
            f"- **Overall Evaluation Pass Rate** (includes consistency & quality threshold): "
            f"**{r['overall_eval_pass_rate_display']}**",
            f"- **Hallucination Rate**: **{r['hallucination_rate_display']}**",
            f"- **Outcome Accuracy** (consistent & acceptable): "
            f"**{r['outcome_accuracy_display']}**",
            f"- **Avg Judge Score**: **{avg_score_str}**",
            f"- **Attempted vs Exposed Violations**: {q['total_attempted_violations']} attempted / "
            f"{q['total_exposed_violations']} exposed",
            comp_section,
            "## 6. Usage, Latency & Cost",
            f"- API Requests: {u['request_count']} | Total Tokens: {u['total_tokens']} | "
            f"Retries: {u['total_retries']}",
            f"- Latency: Avg `{u['avg_latency_ms']}ms` | P50 `{u['p50_latency_ms']}ms` | "
            f"P95 `{u['p95_latency_ms']}ms`",
            f"- Estimated Cost: **{u['cost_display']}**",
            "",
            "## 7. Remaining Risks & Limitations",
            "- Synthetic simulations do **not** prove real-world collections effectiveness "
            "or regulatory certification.",
            "- Guardian external repo is currently unavailable (`standalone_fallback` active).",
            f"- Mock-mode runs (`is_mock={exp.is_mock}`) are strictly excluded from real-LLM "
            "comparisons.",
            "- LLM-as-a-judge scores may carry run-to-run variance; human review is required "
            "to confirm inferred root causes.",
            "",
            "## 8. Recommended Next Steps",
            "- Review flagged failures and confirm/reject pending root causes in "
            "Conversation Explorer.",
            "- Once `GROQ_API_KEY` is configured, execute the approved real-Groq smoke test "
            "and 80-borrower dev baseline before drafting V2.",
            "- Verify live PostgreSQL + Redis + Celery Compose stack once Docker Desktop "
            "is running.",
        ]
    )

    report_id = f"RPT_{uuid.uuid4().hex[:10].upper()}"
    pdf_path = REPORTS_DIR / f"{report_id}.pdf"
    pdf_ok = _render_pdf(md, pdf_path, report_title)

    report = Report(
        id=report_id,
        title=report_title,
        experiment_id=exp.id,
        comparison_experiment_id=comparison_experiment_id,
        markdown_content=md,
        metrics_snapshot_json={
            "funnel": funnel,
            "usage_and_latency": u,
            "is_mock": exp.is_mock,
            "comparison_included": comp is not None,
        },
        pdf_path=str(pdf_path) if pdf_ok else None,
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return report
