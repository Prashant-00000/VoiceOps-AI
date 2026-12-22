"""SQL-based dimensional breakdowns, latency/usage telemetry, and CSV export."""

from __future__ import annotations

import csv
import io
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.analytics.funnel import AnalyticsFilters, _build_where_sql, _pct


def _query_grouped_performance(
    db: Session, group_expr: str, group_alias: str, filters: AnalyticsFilters
) -> list[dict[str, Any]]:
    where_sql, params = _build_where_sql(filters)
    sql = text(
        f"""
        SELECT
            {group_expr} AS grp,
            COUNT(*) AS total,
            COALESCE(SUM(CASE WHEN c.execution_status = 'blocked_call_window' THEN 1 ELSE 0 END), 0)
                AS policy_blocked,
            COALESCE(SUM(CASE WHEN c.current_state = 'infrastructure_error'
                              AND c.execution_status <> 'blocked_call_window'
                              THEN 1 ELSE 0 END), 0) AS infra_errors,
            COALESCE(SUM(CASE WHEN c.connected = TRUE
                              AND c.execution_status <> 'blocked_call_window'
                              THEN 1 ELSE 0 END), 0) AS connected,
            COALESCE(SUM(CASE WHEN c.connected = TRUE AND c.identity_verified = TRUE
                              THEN 1 ELSE 0 END), 0) AS verified,
            COALESCE(SUM(CASE WHEN c.connected = TRUE AND c.identity_verified = TRUE
                              AND c.payment_requested = TRUE AND c.outcome = 'promise_to_pay'
                              THEN 1 ELSE 0 END), 0) AS ptp,
            COALESCE(SUM(CASE WHEN b.eligible_for_ptp = TRUE
                              AND c.execution_status <> 'blocked_call_window'
                              AND c.current_state <> 'infrastructure_error'
                              THEN 1 ELSE 0 END), 0) AS eligible_leads,
            COALESCE(SUM(CASE WHEN b.eligible_for_ptp = TRUE
                              AND c.connected = TRUE AND c.identity_verified = TRUE
                              AND c.payment_requested = TRUE AND c.outcome = 'promise_to_pay'
                              THEN 1 ELSE 0 END), 0) AS eligible_ptp,
            COUNT(e.id) AS evaluated,
            COALESCE(SUM(CASE WHEN e.critical_violation = FALSE THEN 1 ELSE 0 END), 0)
                AS eval_passed,
            COALESCE(SUM(CASE WHEN e.overall_passed = TRUE THEN 1 ELSE 0 END), 0)
                AS overall_eval_passed,
            COALESCE(SUM(CASE WHEN e.hallucination_detected = TRUE THEN 1 ELSE 0 END), 0)
                AS hallucinations,
            AVG(e.average_score) AS avg_score
        FROM conversations c
        INNER JOIN borrowers b ON b.id = c.borrower_id
        LEFT JOIN evaluations e ON e.conversation_id = c.id
        WHERE {where_sql}
        GROUP BY {group_expr}
        ORDER BY total DESC, grp ASC
        """
    )
    rows = db.execute(sql, params).mappings().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        leads = int(r["total"]) - int(r["policy_blocked"]) - int(r["infra_errors"])
        out.append(
            {
                group_alias: r["grp"],
                "total": int(r["total"]),
                "leads": max(0, leads),
                "policy_blocked": int(r["policy_blocked"]),
                "infra_errors": int(r["infra_errors"]),
                "connected": int(r["connected"]),
                "verified": int(r["verified"]),
                "promise_to_pay": int(r["ptp"]),
                "ptp_rate": _pct(int(r["ptp"]), max(0, leads)),
                "eligible_leads": int(r["eligible_leads"]),
                "eligible_ptp_rate": _pct(int(r["eligible_ptp"]), int(r["eligible_leads"])),
                "compliance_pass_rate": _pct(int(r["eval_passed"]), int(r["evaluated"])),
                "hallucination_rate": _pct(int(r["hallucinations"]), int(r["evaluated"])),
                "average_score": (
                    round(float(r["avg_score"]), 2) if r["avg_score"] is not None else None
                ),
            }
        )
    return out


def query_outcome_distribution(db: Session, filters: AnalyticsFilters) -> list[dict[str, Any]]:
    where_sql, params = _build_where_sql(filters)
    sql = text(
        f"""
        SELECT
            COALESCE(
                CASE WHEN c.execution_status = 'blocked_call_window' THEN 'policy_blocked'
                     WHEN c.current_state = 'infrastructure_error' THEN 'infrastructure_error'
                     ELSE c.outcome END,
                'in_progress_or_null'
            ) AS outcome_key,
            COUNT(*) AS cnt
        FROM conversations c
        INNER JOIN borrowers b ON b.id = c.borrower_id
        LEFT JOIN evaluations e ON e.conversation_id = c.id
        WHERE {where_sql}
        GROUP BY outcome_key
        ORDER BY cnt DESC, outcome_key ASC
        """
    )
    rows = db.execute(sql, params).mappings().all()
    total = sum(int(r["cnt"]) for r in rows)
    return [
        {
            "outcome": r["outcome_key"],
            "count": int(r["cnt"]),
            "share_percent": _pct(int(r["cnt"]), total),
        }
        for r in rows
    ]


def query_root_cause_distribution(db: Session, filters: AnalyticsFilters) -> list[dict[str, Any]]:
    where_sql, params = _build_where_sql(filters)
    sql = text(
        f"""
        SELECT
            rc.category,
            rc.subcategory,
            COUNT(*) AS cnt,
            COALESCE(SUM(CASE WHEN rc.review_status = 'confirmed' THEN 1 ELSE 0 END), 0)
                AS confirmed_count,
            COALESCE(SUM(CASE WHEN rc.preventable = TRUE THEN 1 ELSE 0 END), 0)
                AS preventable_count
        FROM root_causes rc
        INNER JOIN conversations c ON c.id = rc.conversation_id
        INNER JOIN borrowers b ON b.id = c.borrower_id
        LEFT JOIN evaluations e ON e.conversation_id = c.id
        WHERE {where_sql}
        GROUP BY rc.category, rc.subcategory
        ORDER BY cnt DESC, rc.category ASC
        """
    )
    rows = db.execute(sql, params).mappings().all()
    return [
        {
            "category": r["category"],
            "subcategory": r["subcategory"],
            "count": int(r["cnt"]),
            "confirmed_count": int(r["confirmed_count"]),
            "pending_or_unconfirmed_count": int(r["cnt"]) - int(r["confirmed_count"]),
            "preventable_count": int(r["preventable_count"]),
        }
        for r in rows
    ]


def query_api_usage_and_latency(db: Session, filters: AnalyticsFilters) -> dict[str, Any]:
    where_sql, params = _build_where_sql(filters)
    sql = text(
        f"""
        SELECT
            u.latency_ms,
            u.prompt_tokens,
            u.completion_tokens,
            u.total_tokens,
            u.estimated_cost_usd,
            u.status,
            u.retry_count,
            u.provider
        FROM api_usage u
        INNER JOIN conversations c ON c.id = u.conversation_id
        INNER JOIN borrowers b ON b.id = c.borrower_id
        LEFT JOIN evaluations e ON e.conversation_id = c.id
        WHERE {where_sql}
        ORDER BY u.latency_ms ASC
        """
    )
    rows = db.execute(sql, params).mappings().all()
    if not rows:
        return {
            "request_count": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "error_count": 0,
            "error_rate": None,
            "total_retries": 0,
            "avg_latency_ms": None,
            "p50_latency_ms": None,
            "p95_latency_ms": None,
            "estimated_cost_usd": None,
            "cost_display": "N/A",
        }

    latencies = sorted(float(r["latency_ms"] or 0.0) for r in rows)
    n = len(latencies)
    p50 = latencies[int(0.50 * (n - 1))]
    p95 = latencies[int(0.95 * (n - 1))]
    errors = sum(1 for r in rows if r["status"] != "success")
    costs = [r["estimated_cost_usd"] for r in rows if r["estimated_cost_usd"] is not None]
    total_cost = round(sum(float(c) for c in costs), 6) if costs else None

    return {
        "request_count": n,
        "prompt_tokens": sum(int(r["prompt_tokens"] or 0) for r in rows),
        "completion_tokens": sum(int(r["completion_tokens"] or 0) for r in rows),
        "total_tokens": sum(int(r["total_tokens"] or 0) for r in rows),
        "error_count": errors,
        "error_rate": _pct(errors, n),
        "total_retries": sum(int(r["retry_count"] or 0) for r in rows),
        "avg_latency_ms": round(sum(latencies) / n, 2),
        "p50_latency_ms": round(p50, 2),
        "p95_latency_ms": round(p95, 2),
        "estimated_cost_usd": total_cost,
        "cost_display": f"${total_cost:.4f} (est.)" if total_cost is not None else "N/A",
    }


def query_all_breakdowns(db: Session, filters: AnalyticsFilters) -> dict[str, Any]:
    return {
        "by_language": _query_grouped_performance(db, "c.language", "language", filters),
        "by_persona": _query_grouped_performance(db, "b.persona", "persona", filters),
        "by_prompt_version": _query_grouped_performance(
            db, "c.prompt_version_id", "prompt_version_id", filters
        ),
        "outcomes": query_outcome_distribution(db, filters),
        "root_causes": query_root_cause_distribution(db, filters),
        "usage_and_latency": query_api_usage_and_latency(db, filters),
    }


def export_conversations_csv(db: Session, filters: AnalyticsFilters) -> str:
    """Export filtered conversation metrics as RFC 4180 CSV."""
    where_sql, params = _build_where_sql(filters)
    sql = text(
        f"""
        SELECT
            c.id,
            c.borrower_id,
            b.name,
            b.persona,
            c.language,
            c.dataset_split,
            c.prompt_version_id,
            c.experiment_id,
            c.is_mock,
            c.execution_status,
            c.current_state,
            c.connected,
            c.identity_verified,
            c.payment_requested,
            c.outcome,
            c.promised_payment_date,
            c.escalate,
            c.failure_category,
            b.eligible_for_ptp,
            e.overall_passed,
            e.critical_violation,
            e.hallucination_detected,
            e.outcome_accurate,
            e.average_score
        FROM conversations c
        INNER JOIN borrowers b ON b.id = c.borrower_id
        LEFT JOIN evaluations e ON e.conversation_id = c.id
        WHERE {where_sql}
        ORDER BY c.started_at DESC
        """
    )
    rows = db.execute(sql, params).mappings().all()
    buf = io.StringIO()
    if not rows:
        return "id,borrower_id,outcome\n"
    writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    for r in rows:
        writer.writerow(dict(r))
    return buf.getvalue()
