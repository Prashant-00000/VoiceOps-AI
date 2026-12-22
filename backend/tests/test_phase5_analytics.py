"""Phase 5 tests: SQL funnel, zero denominators, mock/real isolation, prompt immutability,
heartbeat lease protection, experiment comparison, holdout isolation & CSV export."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from app.analytics.comparison import compare_experiments, wilson_ci_95  # noqa: E402
from app.analytics.funnel import AnalyticsFilters, query_conversion_funnel  # noqa: E402
from app.analytics.metrics import export_conversations_csv, query_all_breakdowns  # noqa: E402
from app.config import Settings  # noqa: E402
from app.db.models import Base, Borrower, Conversation, Evaluation, ExperimentRun  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.experiments.prompt_registry import (  # noqa: E402
    PromptImmutabilityError,
    activate_prompt_version,
    create_prompt_version,
    diff_prompt_versions,
    update_prompt_version,
)
from app.experiments.runner import compute_dataset_hash, estimate_experiment_budget  # noqa: E402
from app.main import app  # noqa: E402
from app.workers.job_runner import (  # noqa: E402
    claim_experiment_run,
    create_experiment,
    recover_stale_runs,
    run_experiment_batch,
    touch_run_heartbeat,
)
from seed_database import seed_dataset, seed_prompts  # noqa: E402


@pytest.fixture()
def seeded_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    seed_prompts(db)
    seed_dataset(db)
    db.commit()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


def test_zero_denominators_return_na(seeded_db) -> None:
    funnel = query_conversion_funnel(seeded_db, AnalyticsFilters(is_mock=False))
    assert funnel["stages"][0]["count"] == 0
    assert funnel["rates"]["connection_rate"] is None
    assert funnel["rates"]["overall_ptp_rate_display"] == "N/A"
    assert funnel["rates"]["eligible_ptp_rate_display"] == "N/A"
    assert funnel["rates"]["compliance_pass_rate_display"] == "N/A"
    assert wilson_ci_95(0, 0) == (None, None)


def test_sql_funnel_nesting_mock_real_isolation_and_policy_separation(seeded_db) -> None:
    exp = create_experiment(
        seeded_db,
        name="SQL Funnel Test",
        dataset_split="dev",
        sample_size=20,
        mock_mode=True,
        settings=Settings(mock_llm=True),
    )
    run_experiment_batch(seeded_db, exp.id, dispatch_mode="local_sync")

    # Add 1 fake real-LLM conversation to confirm mock/real separation
    b = seeded_db.query(Borrower).first()
    real_conv = Conversation(
        id="CONV_REAL_MARKER",
        borrower_id=b.id,
        prompt_version_id="v1",
        mode="manual",
        is_mock=False,
        dataset_split="dev",
        language="english",
        current_state="conversation_closed",
        execution_status="completed",
        connected=True,
        identity_verified=True,
        payment_requested=True,
        outcome="promise_to_pay",
        scheduled_call_at=b.scheduled_call_at,
        started_at=datetime.now(UTC),
    )
    seeded_db.add(real_conv)
    seeded_db.add(
        Evaluation(
            conversation_id=real_conv.id,
            deterministic_passed=True,
            overall_passed=True,
            average_score=4.8,
            outcome_accurate=True,
        )
    )
    # Add 1 infrastructure error conversation
    infra_conv = Conversation(
        id="CONV_INFRA_MARKER",
        borrower_id=b.id,
        prompt_version_id="v1",
        mode="automated",
        is_mock=True,
        dataset_split="dev",
        language="english",
        current_state="infrastructure_error",
        execution_status="infrastructure_error",
        connected=True,
        outcome=None,
        failure_category="infrastructure",
        scheduled_call_at=b.scheduled_call_at,
        started_at=datetime.now(UTC),
    )
    seeded_db.add(infra_conv)
    seeded_db.commit()

    f_mock = query_conversion_funnel(seeded_db, AnalyticsFilters(is_mock=True))
    f_real = query_conversion_funnel(seeded_db, AnalyticsFilters(is_mock=False))

    # Strict mock/real separation
    assert f_real["execution_counts"]["total_attempted"] == 1
    assert f_mock["execution_counts"]["infrastructure_errors"] == 1
    assert f_mock["execution_counts"]["policy_blocked"] >= 1

    # Strict nesting invariant: leads >= connected >= verified >= requested >= ptp
    counts = [s["count"] for s in f_mock["stages"]]
    assert counts == sorted(counts, reverse=True), f"Funnel not nested: {counts}"

    # CSV export includes real headers & data
    csv_out = export_conversations_csv(seeded_db, AnalyticsFilters(is_mock=True))
    assert "borrower_id" in csv_out and "eligible_for_ptp" in csv_out

    # Dimensional breakdowns return actual rows
    bd = query_all_breakdowns(seeded_db, AnalyticsFilters(is_mock=True))
    assert len(bd["by_language"]) >= 1
    assert len(bd["outcomes"]) >= 1


def test_prompt_registry_immutability_diff_and_rollback(seeded_db) -> None:
    # Create a draft prompt and edit it freely before any experiment uses it
    draft = create_prompt_version(
        seeded_db,
        prompt_id="v_draft",
        name="Draft Prompt",
        content="Line 1\nLine 2 safety rules for testing.",
        change_description="Initial draft",
    )
    old_hash = draft.content_hash
    updated = update_prompt_version(
        seeded_db,
        prompt_id="v_draft",
        content="Line 1\nLine 2 updated safety rules for testing.",
    )
    assert updated.content_hash != old_hash

    diff = diff_prompt_versions(seeded_db, "v1", "v_draft")
    assert diff["identical"] is False
    assert diff["lines_added"] >= 1

    # Activation & rollback
    activate_prompt_version(seeded_db, "v_draft")
    assert seeded_db.get(type(draft), "v_draft").is_active is True
    assert seeded_db.get(type(draft), "v1").is_active is False
    activate_prompt_version(seeded_db, "v1")
    assert seeded_db.get(type(draft), "v1").is_active is True

    # Lock via experiment -> edit must fail with PromptImmutabilityError
    create_experiment(
        seeded_db,
        name="Lock Test",
        prompt_version_id="v_draft",
        dataset_split="dev",
        sample_size=2,
        mock_mode=True,
        settings=Settings(mock_llm=True),
    )
    with pytest.raises(PromptImmutabilityError):
        update_prompt_version(
            seeded_db, prompt_id="v_draft", content="Attempted illegal mutation."
        )


def test_heartbeat_lease_protects_active_task_from_recovery(seeded_db) -> None:
    exp = create_experiment(
        seeded_db,
        name="Lease Test",
        dataset_split="dev",
        sample_size=1,
        mock_mode=True,
        settings=Settings(mock_llm=True),
    )
    run = seeded_db.query(ExperimentRun).filter(ExperimentRun.experiment_id == exp.id).first()
    assert claim_experiment_run(seeded_db, run.id, worker_id="worker-A") is True

    # Backdate started_at to simulate a long-running task that IS still heartbeating
    run.started_at = datetime.now(UTC) - timedelta(minutes=30)
    seeded_db.commit()
    touch_run_heartbeat(seeded_db, run.id, worker_id="worker-A")

    # Recovery must NOT reclaim active task with fresh heartbeat
    assert recover_stale_runs(seeded_db, exp.id, stale_after_seconds=60) == 0

    # Once heartbeat expires, recovery DOES reclaim it safely
    run.heartbeat_at = datetime.now(UTC) - timedelta(minutes=10)
    seeded_db.commit()
    assert recover_stale_runs(seeded_db, exp.id, stale_after_seconds=60) == 1


def test_dataset_hash_budget_estimate_and_paired_comparison(seeded_db) -> None:
    dev = seeded_db.query(Borrower).filter(Borrower.dataset_split == "dev").all()
    holdout = seeded_db.query(Borrower).filter(Borrower.dataset_split == "holdout").all()
    assert len(dev) == 80 and len(holdout) == 40
    assert compute_dataset_hash(dev) == compute_dataset_hash(list(reversed(dev)))
    assert compute_dataset_hash(dev) != compute_dataset_hash(holdout)

    est = estimate_experiment_budget(
        seeded_db, dataset_split="dev", settings=Settings(mock_llm=True)
    )
    assert est["total_scenarios"] == 80
    assert est["estimated_requests"]["total"] > 0
    assert est["estimated_cost_usd"] is not None

    exp_a = create_experiment(
        seeded_db, name="Exp A", dataset_split="dev", sample_size=6, mock_mode=True,
        settings=Settings(mock_llm=True),
    )
    exp_b = create_experiment(
        seeded_db, name="Exp B", dataset_split="holdout", sample_size=6, mock_mode=True,
        settings=Settings(mock_llm=True),
    )
    run_experiment_batch(seeded_db, exp_a.id, dispatch_mode="local_sync")
    run_experiment_batch(seeded_db, exp_b.id, dispatch_mode="local_sync")

    comp = compare_experiments(seeded_db, exp_a.id, exp_b.id)
    assert any("Split mismatch" in w for w in comp["warnings"])
    assert "overall_ptp_rate" in comp["deltas"]
    assert "uncertainty" in comp


def test_analytics_and_prompt_rest_apis(seeded_db) -> None:
    exp = create_experiment(
        seeded_db, name="API Analytics Exp", dataset_split="dev", sample_size=5, mock_mode=True,
        settings=Settings(mock_llm=True),
    )
    run_experiment_batch(seeded_db, exp.id, dispatch_mode="local_sync")

    def override_get_db():
        yield seeded_db

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    try:
        r_f = client.get(f"/api/v1/analytics/funnel?experiment_id={exp.id}&is_mock=true")
        assert r_f.status_code == 200
        assert len(r_f.json()["stages"]) == 5

        r_m = client.get(f"/api/v1/analytics/metrics?experiment_id={exp.id}&is_mock=true")
        assert r_m.status_code == 200
        assert "breakdowns" in r_m.json()

        r_csv = client.get(f"/api/v1/analytics/export/csv?experiment_id={exp.id}&is_mock=true")
        assert r_csv.status_code == 200
        assert "text/csv" in r_csv.headers["content-type"]

        # Prompt immutability returns 409 Conflict
        r_mut = client.put("/api/v1/prompts/v1", json={"content": "Illegal edit to locked v1"})
        assert r_mut.status_code == 409
    finally:
        app.dependency_overrides.clear()
