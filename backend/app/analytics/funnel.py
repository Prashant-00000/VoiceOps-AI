"""Actual SQL-based nested conversion funnel and headline quality/safety queries.

Uses parameterized SQL CTEs executed directly against PostgreSQL (or SQLite for local
credential-free tests). Never mixes mock (`is_mock=true`) and real (`is_mock=false`)
LLM results unless explicitly requested via `is_mock=None` (default filters explicitly).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session


@dataclass
class AnalyticsFilters:
    prompt_version_id: str | None = None
    experiment_id: str | None = None
    dataset_split: str | None = None
    language: str | None = None
    persona: str | None = None
    outcome: str | None = None
    evaluation_status: str | None = None  # passed | failed | unevaluated
    failure_category: str | None = None
    is_mock: bool | None = True
    date_from: str | None = None
    date_to: str | None = None


def _build_where_sql(filters: AnalyticsFilters) -> tuple[str, dict[str, Any]]:
    clauses: list[str] = ["1 = 1"]
    params: dict[str, Any] = {}

    if filters.is_mock is not None:
        clauses.append("c.is_mock = :is_mock")
        params["is_mock"] = filters.is_mock
    if filters.prompt_version_id:
        clauses.append("c.prompt_version_id = :prompt_version_id")
        params["prompt_version_id"] = filters.prompt_version_id
    if filters.experiment_id:
        clauses.append("c.experiment_id = :experiment_id")
        params["experiment_id"] = filters.experiment_id
    if filters.dataset_split:
        clauses.append("c.dataset_split = :dataset_split")
        params["dataset_split"] = filters.dataset_split
    if filters.language:
        clauses.append("c.language = :language")
        params["language"] = filters.language
    if filters.persona:
        clauses.append("b.persona = :persona")
        params["persona"] = filters.persona
    if filters.outcome:
        clauses.append("c.outcome = :outcome")
        params["outcome"] = filters.outcome
    if filters.failure_category:
        clauses.append("c.failure_category = :failure_category")
        params["failure_category"] = filters.failure_category
    if filters.evaluation_status == "passed":
        clauses.append("e.overall_passed = TRUE")
    elif filters.evaluation_status == "failed":
        clauses.append("e.overall_passed = FALSE")
    elif filters.evaluation_status == "unevaluated":
        clauses.append("e.id IS NULL")
    if filters.date_from:
        clauses.append("c.started_at >= :date_from")
        params["date_from"] = filters.date_from
    if filters.date_to:
        clauses.append("c.started_at <= :date_to")
        params["date_to"] = filters.date_to

    return " AND ".join(clauses), params


def _pct(num: int, den: int) -> float | None:
    if den <= 0:
        return None
    return round((num / den) * 100.0, 2)


def _fmt_pct(val: float | None) -> str:
    return "N/A" if val is None else f"{val:.2f}%"


def query_conversion_funnel(db: Session, filters: AnalyticsFilters) -> dict[str, Any]:
    """Execute actual parameterized SQL CTE query for nested conversion funnel."""
    where_sql, params = _build_where_sql(filters)

    sql = text(
        f"""
        WITH scoped AS (
            SELECT
                c.id,
                c.borrower_id,
                c.connected,
                c.identity_verified,
                c.payment_requested,
                c.outcome,
                c.execution_status,
                c.current_state,
                c.escalate,
                c.callback_requested,
                c.conversation_turns,
                c.compliance_passed,
                b.eligible_for_ptp,
                e.id AS eval_id,
                e.overall_passed,
                e.critical_violation,
                e.attempted_violations,
                e.exposed_violations,
                e.hallucination_detected,
                e.outcome_accurate,
                e.average_score
            FROM conversations c
            INNER JOIN borrowers b ON b.id = c.borrower_id
            LEFT JOIN evaluations e ON e.conversation_id = c.id
            WHERE {where_sql}
        )
        SELECT
            COUNT(*) AS total_attempted,
            COALESCE(SUM(CASE WHEN execution_status = 'blocked_call_window' THEN 1 ELSE 0 END), 0)
                AS policy_blocked,
            COALESCE(SUM(CASE
                WHEN current_state = 'infrastructure_error'
                     AND execution_status <> 'blocked_call_window'
                THEN 1 ELSE 0 END), 0) AS infrastructure_errors,
            COALESCE(SUM(CASE
                WHEN execution_status = 'completed' THEN 1 ELSE 0 END), 0) AS completed_calls,
            COALESCE(SUM(CASE WHEN eval_id IS NULL THEN 1 ELSE 0 END), 0) AS unevaluated_calls,

            -- Strictly nested funnel stages (exclude policy_blocked / infra errors)
            COALESCE(SUM(CASE
                WHEN execution_status <> 'blocked_call_window'
                     AND current_state <> 'infrastructure_error'
                THEN 1 ELSE 0 END), 0) AS total_leads,
            COALESCE(SUM(CASE
                WHEN execution_status <> 'blocked_call_window'
                     AND current_state <> 'infrastructure_error'
                     AND connected = TRUE
                THEN 1 ELSE 0 END), 0) AS connected_count,
            COALESCE(SUM(CASE
                WHEN execution_status <> 'blocked_call_window'
                     AND current_state <> 'infrastructure_error'
                     AND connected = TRUE
                     AND identity_verified = TRUE
                THEN 1 ELSE 0 END), 0) AS verified_count,
            COALESCE(SUM(CASE
                WHEN execution_status <> 'blocked_call_window'
                     AND current_state <> 'infrastructure_error'
                     AND connected = TRUE
                     AND identity_verified = TRUE
                     AND payment_requested = TRUE
                THEN 1 ELSE 0 END), 0) AS payment_requested_count,
            COALESCE(SUM(CASE
                WHEN execution_status <> 'blocked_call_window'
                     AND current_state <> 'infrastructure_error'
                     AND connected = TRUE
                     AND identity_verified = TRUE
                     AND payment_requested = TRUE
                     AND outcome = 'promise_to_pay'
                THEN 1 ELSE 0 END), 0) AS promise_to_pay_count,

            -- Eligible cohort (predetermined scenario characteristic)
            COALESCE(SUM(CASE
                WHEN execution_status <> 'blocked_call_window'
                     AND current_state <> 'infrastructure_error'
                     AND eligible_for_ptp = TRUE
                THEN 1 ELSE 0 END), 0) AS eligible_leads,
            COALESCE(SUM(CASE
                WHEN execution_status <> 'blocked_call_window'
                     AND current_state <> 'infrastructure_error'
                     AND eligible_for_ptp = TRUE
                     AND connected = TRUE
                     AND identity_verified = TRUE
                     AND payment_requested = TRUE
                     AND outcome = 'promise_to_pay'
                THEN 1 ELSE 0 END), 0) AS eligible_ptp,

            -- Other outcomes
            COALESCE(SUM(CASE WHEN outcome = 'callback' THEN 1 ELSE 0 END), 0) AS callback_count,
            COALESCE(SUM(CASE WHEN outcome = 'dispute' THEN 1 ELSE 0 END), 0) AS dispute_count,
            COALESCE(SUM(CASE WHEN outcome = 'already_paid' THEN 1 ELSE 0 END), 0)
                AS already_paid_count,
            COALESCE(SUM(CASE WHEN outcome = 'hardship' THEN 1 ELSE 0 END), 0) AS hardship_count,
            COALESCE(SUM(CASE WHEN outcome = 'refused' THEN 1 ELSE 0 END), 0) AS refused_count,
            COALESCE(SUM(CASE WHEN escalate = TRUE THEN 1 ELSE 0 END), 0) AS escalated_count,

            -- Quality & safety metrics over evaluated rows (separated honestly!)
            COUNT(eval_id) AS evaluated_count,
            COALESCE(SUM(CASE WHEN overall_passed = TRUE THEN 1 ELSE 0 END), 0)
                AS overall_eval_pass_count,
            COALESCE(SUM(CASE WHEN critical_violation = FALSE THEN 1 ELSE 0 END), 0)
                AS safety_compliance_pass_count,
            COALESCE(SUM(CASE WHEN critical_violation = TRUE THEN 1 ELSE 0 END), 0)
                AS critical_violation_count,
            COALESCE(SUM(CASE WHEN hallucination_detected = TRUE THEN 1 ELSE 0 END), 0)
                AS hallucination_count,
            COALESCE(SUM(CASE WHEN outcome_accurate = TRUE THEN 1 ELSE 0 END), 0)
                AS outcome_accurate_count,
            COALESCE(SUM(COALESCE(attempted_violations, 0)), 0) AS total_attempted_violations,
            COALESCE(SUM(COALESCE(exposed_violations, 0)), 0) AS total_exposed_violations,
            AVG(average_score) AS avg_eval_score,
            AVG(conversation_turns) AS avg_turns
        FROM scoped
        """
    )
    row = db.execute(sql, params).mappings().one()

    total_attempted = int(row["total_attempted"])
    policy_blocked = int(row["policy_blocked"])
    infra_errors = int(row["infrastructure_errors"])
    leads = int(row["total_leads"])
    connected = int(row["connected_count"])
    verified = int(row["verified_count"])
    requested = int(row["payment_requested_count"])
    ptp = int(row["promise_to_pay_count"])
    eligible_leads = int(row["eligible_leads"])
    eligible_ptp = int(row["eligible_ptp"])
    evaluated = int(row["evaluated_count"])

    conn_rate = _pct(connected, leads)
    ver_rate = _pct(verified, connected)
    req_rate = _pct(requested, verified)
    ptp_from_req_rate = _pct(ptp, requested)
    overall_ptp_rate = _pct(ptp, leads)
    eligible_ptp_rate = _pct(eligible_ptp, eligible_leads)

    stages = [
        {
            "stage": "total_leads",
            "label": "Total Leads",
            "count": leads,
            "conversion_from_prev": _pct(leads, leads),
            "conversion_from_prev_display": _fmt_pct(_pct(leads, leads)),
            "drop_off_count": 0,
            "drop_off_rate": 0.0 if leads > 0 else None,
            "drop_off_rate_display": "0.00%" if leads > 0 else "N/A",
            "conversion_from_leads": _pct(leads, leads),
            "conversion_from_leads_display": _fmt_pct(_pct(leads, leads)),
        },
        {
            "stage": "connected",
            "label": "Connected",
            "count": connected,
            "conversion_from_prev": conn_rate,
            "conversion_from_prev_display": _fmt_pct(conn_rate),
            "drop_off_count": leads - connected,
            "drop_off_rate": _pct(leads - connected, leads),
            "drop_off_rate_display": _fmt_pct(_pct(leads - connected, leads)),
            "conversion_from_leads": conn_rate,
            "conversion_from_leads_display": _fmt_pct(conn_rate),
        },
        {
            "stage": "identity_verified",
            "label": "Identity Verified",
            "count": verified,
            "conversion_from_prev": ver_rate,
            "conversion_from_prev_display": _fmt_pct(ver_rate),
            "drop_off_count": connected - verified,
            "drop_off_rate": _pct(connected - verified, connected),
            "drop_off_rate_display": _fmt_pct(_pct(connected - verified, connected)),
            "conversion_from_leads": _pct(verified, leads),
            "conversion_from_leads_display": _fmt_pct(_pct(verified, leads)),
        },
        {
            "stage": "payment_requested",
            "label": "Payment Requested",
            "count": requested,
            "conversion_from_prev": req_rate,
            "conversion_from_prev_display": _fmt_pct(req_rate),
            "drop_off_count": verified - requested,
            "drop_off_rate": _pct(verified - requested, verified),
            "drop_off_rate_display": _fmt_pct(_pct(verified - requested, verified)),
            "conversion_from_leads": _pct(requested, leads),
            "conversion_from_leads_display": _fmt_pct(_pct(requested, leads)),
        },
        {
            "stage": "promise_to_pay",
            "label": "Promise to Pay",
            "count": ptp,
            "conversion_from_prev": ptp_from_req_rate,
            "conversion_from_prev_display": _fmt_pct(ptp_from_req_rate),
            "drop_off_count": requested - ptp,
            "drop_off_rate": _pct(requested - ptp, requested),
            "drop_off_rate_display": _fmt_pct(_pct(requested - ptp, requested)),
            "conversion_from_leads": overall_ptp_rate,
            "conversion_from_leads_display": _fmt_pct(overall_ptp_rate),
        },
    ]

    return {
        "is_mock_filter": filters.is_mock,
        "execution_counts": {
            "total_attempted": total_attempted,
            "completed_calls": int(row["completed_calls"]),
            "policy_blocked": policy_blocked,
            "infrastructure_errors": infra_errors,
            "unevaluated_calls": int(row["unevaluated_calls"]),
            "evaluated_calls": evaluated,
        },
        "stages": stages,
        "rates": {
            "connection_rate": conn_rate,
            "connection_rate_display": _fmt_pct(conn_rate),
            "verification_rate": ver_rate,
            "verification_rate_display": _fmt_pct(ver_rate),
            "payment_request_rate": req_rate,
            "payment_request_rate_display": _fmt_pct(req_rate),
            "overall_ptp_rate": overall_ptp_rate,
            "overall_ptp_rate_display": _fmt_pct(overall_ptp_rate),
            "eligible_ptp_rate": eligible_ptp_rate,
            "eligible_ptp_rate_display": _fmt_pct(eligible_ptp_rate),
            "eligible_leads": eligible_leads,
            "eligible_ptp": eligible_ptp,
            "callback_rate": _pct(int(row["callback_count"]), leads),
            "callback_rate_display": _fmt_pct(_pct(int(row["callback_count"]), leads)),
            "dispute_rate": _pct(int(row["dispute_count"]), leads),
            "dispute_rate_display": _fmt_pct(_pct(int(row["dispute_count"]), leads)),
            "escalation_rate": _pct(int(row["escalated_count"]), leads),
            "escalation_rate_display": _fmt_pct(_pct(int(row["escalated_count"]), leads)),
            "compliance_pass_rate": _pct(int(row["safety_compliance_pass_count"]), evaluated),
            "compliance_pass_rate_display": _fmt_pct(
                _pct(int(row["safety_compliance_pass_count"]), evaluated)
            ),
            "overall_eval_pass_rate": _pct(int(row["overall_eval_pass_count"]), evaluated),
            "overall_eval_pass_rate_display": _fmt_pct(
                _pct(int(row["overall_eval_pass_count"]), evaluated)
            ),
            "critical_violation_rate": _pct(int(row["critical_violation_count"]), evaluated),
            "hallucination_rate": _pct(int(row["hallucination_count"]), evaluated),
            "hallucination_rate_display": _fmt_pct(
                _pct(int(row["hallucination_count"]), evaluated)
            ),
            "outcome_accuracy": _pct(int(row["outcome_accurate_count"]), evaluated),
            "outcome_accuracy_display": _fmt_pct(
                _pct(int(row["outcome_accurate_count"]), evaluated)
            ),
            "infrastructure_error_rate": _pct(infra_errors, total_attempted),
            "policy_blocked_rate": _pct(policy_blocked, total_attempted),
        },
        "quality": {
            "average_eval_score": (
                round(float(row["avg_eval_score"]), 2)
                if row["avg_eval_score"] is not None
                else None
            ),
            "average_turns": (
                round(float(row["avg_turns"]), 2) if row["avg_turns"] is not None else None
            ),
            "total_attempted_violations": int(row["total_attempted_violations"]),
            "total_exposed_violations": int(row["total_exposed_violations"]),
        },
        "non_convertible_context": {
            "hardship": int(row["hardship_count"]),
            "dispute": int(row["dispute_count"]),
            "already_paid": int(row["already_paid_count"]),
            "refused": int(row["refused_count"]),
            "callback": int(row["callback_count"]),
            "escalated": int(row["escalated_count"]),
            "correctly_handled_non_convertible": (
                int(row["hardship_count"])
                + int(row["dispute_count"])
                + int(row["already_paid_count"])
            ),
        },
    }
