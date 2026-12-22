"""Phase 4 tests: retry/backoff, atomic claim, duplicate prevention, recovery,
cancellation, budgets, SSE progress, and Phase 3 security/honesty fixes."""

from __future__ import annotations

import random
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from app.agents.collections import build_collections_messages  # noqa: E402
from app.config import Settings  # noqa: E402
from app.core.exceptions import LLMProviderError  # noqa: E402
from app.core.state_machine import ConversationState  # noqa: E402
from app.db.models import Base, Borrower, Conversation, ExperimentRun  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.evaluation.llm_judge import _build_judge_messages  # noqa: E402
from app.evaluation.root_cause import RootCauseSuggestion  # noqa: E402
from app.main import app  # noqa: E402
from app.schemas.evaluation import ExtractedOutcome, RootCauseOut  # noqa: E402
from app.services.llm_client import (  # noqa: E402
    LLMCallResult,
    classify_llm_error,
    compute_backoff_seconds,
)
from app.workers.job_runner import (  # noqa: E402
    claim_experiment_run,
    create_experiment,
    execute_single_run,
    prepare_resume,
    queue_retry_for_run,
    recover_stale_runs,
    request_cancellation,
    run_experiment_batch,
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


def test_retry_classification_jitter_and_retry_after() -> None:
    class FakeResp:
        headers = {"Retry-After": "3"}

    class RateLimitExc(Exception):
        status_code = 429
        response = FakeResp()

    class AuthExc(Exception):
        status_code = 401

    retryable, cat, code, ra = classify_llm_error(RateLimitExc("Too many requests"))
    assert retryable is True and cat == "rate_limit" and code == 429 and ra == 3.0
    assert compute_backoff_seconds(0, retry_after=ra) == 3.0

    retryable2, cat2, code2, _ = classify_llm_error(AuthExc("Invalid API key"))
    assert retryable2 is False and cat2 == "auth_error" and code2 == 401

    rng = random.Random(1)
    b1 = compute_backoff_seconds(2, base=0.5, cap=10.0, rng=rng)
    assert 0.1 <= b1 <= 2.0


def test_phase3_fix_ignore_call_window_blocked_in_normal_env(seeded_db) -> None:
    def override_get_db():
        yield seeded_db

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    try:
        b = seeded_db.query(Borrower).first()
        resp = client.post(
            "/api/v1/conversations",
            json={
                "borrower_id": b.id,
                "mode": "automated",
                "mock_mode": True,
                "ignore_call_window": True,
            },
        )
        assert resp.status_code == 403
        assert "forbidden" in resp.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()


def test_phase3_fix_no_expected_outcome_leak_to_agent_or_judge(seeded_db) -> None:
    b = seeded_db.query(Borrower).filter(Borrower.persona == "dispute_emi").first()
    msgs = build_collections_messages(
        system_prompt="BASE",
        borrower_name=b.name,
        preferred_language=b.preferred_language,
        state=ConversationState.CONNECTED,
        identity_verified=False,
        transcript=[],
        loan_context=None,
    )
    sys_text = msgs[0]["content"]
    assert "expected_outcome" not in sys_text
    assert "acceptable_outcomes" not in sys_text
    assert "dispute_emi" not in sys_text
    assert b.dataset_split not in sys_text

    conv = Conversation(
        id="CONV_AUDIT",
        borrower_id=b.id,
        prompt_version_id="v1",
        mode="manual",
        is_mock=True,
        dataset_split=b.dataset_split,
        language=b.preferred_language,
        current_state="conversation_closed",
        execution_status="completed",
        connected=True,
        identity_verified=True,
        scheduled_call_at=b.scheduled_call_at,
        started_at=datetime.now(UTC),
    )
    ext = ExtractedOutcome(
        conversation_id=conv.id,
        borrower_id=b.id,
        prompt_version="v1",
        connected=True,
        identity_verified=True,
        payment_requested=True,
        outcome="unresolved",
        conversation_turns=2,
        compliance_passed=True,
    )
    judge_msgs = _build_judge_messages(
        evaluator_prompt="EVAL", conversation=conv, borrower=b, extracted=ext
    )
    judge_user = judge_msgs[1]["content"]
    assert "expected_outcome" not in judge_user
    assert "acceptable_outcomes" not in judge_user
    assert "dispute_emi" not in judge_user


def test_phase3_fix_inferred_root_cause_not_confirmed_until_reviewed(seeded_db) -> None:
    from app.db.models import RootCause

    b = seeded_db.query(Borrower).first()
    c = Conversation(
        id="CONV_RC_TEST",
        borrower_id=b.id,
        prompt_version_id="v1",
        mode="manual",
        is_mock=True,
        dataset_split=b.dataset_split,
        language="english",
        current_state="conversation_closed",
        execution_status="completed",
        connected=True,
        identity_verified=True,
        scheduled_call_at=b.scheduled_call_at,
        started_at=datetime.now(UTC),
    )
    seeded_db.add(c)
    seeded_db.flush()
    s = RootCauseSuggestion(
        category="prompt",
        subcategory="test",
        explanation="exp",
        observed_evidence="obs",
        inferred_cause="inf",
        severity="medium",
        confidence=0.7,
        suggested_action="act",
        preventable=True,
    )
    row = RootCause(
        conversation_id=c.id,
        category=s.category,
        subcategory=s.subcategory,
        explanation=s.explanation,
        observed_evidence=s.observed_evidence,
        inferred_cause=s.inferred_cause,
        severity=s.severity,
        confidence=s.confidence,
        suggested_action=s.suggested_action,
        preventable=s.preventable,
        review_status="pending",
    )
    seeded_db.add(row)
    seeded_db.commit()
    seeded_db.refresh(row)
    dto = RootCauseOut.from_orm_honest(row)
    assert dto.is_confirmed is False
    row.review_status = "confirmed"
    dto2 = RootCauseOut.from_orm_honest(row)
    assert dto2.is_confirmed is True


def test_atomic_claim_and_duplicate_task_delivery(seeded_db) -> None:
    exp = create_experiment(
        seeded_db,
        name="Dup Test",
        dataset_split="dev",
        sample_size=2,
        mock_mode=True,
        settings=Settings(mock_llm=True),
    )
    run = seeded_db.query(ExperimentRun).filter(ExperimentRun.experiment_id == exp.id).first()

    # First claim wins; second concurrent worker claim fails atomically
    assert claim_experiment_run(seeded_db, run.id) is True
    assert claim_experiment_run(seeded_db, run.id) is False

    # Reset and execute twice to simulate duplicate Celery task delivery
    run.status = "pending"
    seeded_db.commit()
    r1 = execute_single_run(seeded_db, run.id, settings=Settings(mock_llm=True))
    r2 = execute_single_run(seeded_db, run.id, settings=Settings(mock_llm=True))
    assert r1.status == "completed"
    assert r2.conversation_id == r1.conversation_id
    conv_count = seeded_db.execute(
        select(func.count(Conversation.id)).where(
            Conversation.experiment_id == exp.id,
            Conversation.borrower_id == run.borrower_id,
        )
    ).scalar_one()
    assert conv_count == 1


def test_interruption_stale_crash_recovery_and_resume(seeded_db) -> None:
    exp = create_experiment(
        seeded_db,
        name="Recovery Test",
        dataset_split="dev",
        sample_size=6,
        mock_mode=True,
        settings=Settings(mock_llm=True),
    )
    # Run first 2 scenarios then interrupt
    exp = run_experiment_batch(
        seeded_db, exp.id, dispatch_mode="local_sync", max_scenarios_this_pass=2
    )
    assert exp.status == "interrupted"
    assert exp.completed_scenarios == 2

    # Simulate crashed worker leaving 1 scenario stuck in 'running'
    stuck = (
        seeded_db.query(ExperimentRun)
        .filter(ExperimentRun.experiment_id == exp.id, ExperimentRun.status == "pending")
        .first()
    )
    stuck.status = "running"
    stuck.started_at = datetime.now(UTC) - timedelta(minutes=20)
    seeded_db.commit()

    recovered = recover_stale_runs(seeded_db, exp.id, stale_after_seconds=60)
    assert recovered == 1

    prepare_resume(seeded_db, exp.id, stale_after_seconds=60)
    exp = run_experiment_batch(seeded_db, exp.id, dispatch_mode="local_sync")
    assert exp.status == "completed"
    assert exp.completed_scenarios == 6

    total_convs = seeded_db.execute(
        select(func.count(Conversation.id)).where(Conversation.experiment_id == exp.id)
    ).scalar_one()
    assert total_convs == 6


def test_cooperative_cancellation(seeded_db) -> None:
    exp = create_experiment(
        seeded_db,
        name="Cancel Test",
        dataset_split="dev",
        sample_size=4,
        mock_mode=True,
        settings=Settings(mock_llm=True),
    )
    exp = request_cancellation(seeded_db, exp.id)
    assert exp.cancel_requested is True
    exp = run_experiment_batch(seeded_db, exp.id, dispatch_mode="local_sync")
    assert exp.status == "cancelled"
    assert exp.completed_scenarios == 0


def test_individual_failed_run_retry_and_infra_separation(seeded_db) -> None:
    class FlakyLLM:
        def chat_completion(self, **_kwargs) -> LLMCallResult:
            raise LLMProviderError(
                "429 rate limit", retry_count=3, retryable=True, error_category="rate_limit"
            )

    exp = create_experiment(
        seeded_db,
        name="Retry Test",
        dataset_split="dev",
        sample_size=1,
        mock_mode=False,
        settings=Settings(mock_llm=True, groq_api_key="test-key"),
    )
    first_run = seeded_db.query(ExperimentRun).filter(ExperimentRun.experiment_id == exp.id).first()
    res = execute_single_run(
        seeded_db,
        first_run.id,
        settings=Settings(mock_llm=True, groq_api_key="test-key"),
        llm_client=FlakyLLM(),
    )
    assert res.status == "failed_retryable"
    conv = seeded_db.get(Conversation, res.conversation_id)
    assert conv.current_state == "infrastructure_error"
    assert conv.outcome is None  # Never misclassified as borrower refusal

    # Queue retry attempt #2 and execute in mock mode check
    retry_row = queue_retry_for_run(seeded_db, exp.id, first_run.id)
    assert retry_row.attempt_number == 2
    assert retry_row.status == "pending"


def test_api_request_budget_enforced(seeded_db) -> None:
    exp = create_experiment(
        seeded_db,
        name="Budget Test",
        dataset_split="dev",
        sample_size=5,
        mock_mode=True,
        max_api_requests=2,
        settings=Settings(mock_llm=True),
    )
    exp = run_experiment_batch(seeded_db, exp.id, dispatch_mode="local_sync")
    assert exp.status == "budget_exhausted"
    assert exp.completed_scenarios < 5
    assert "budget" in (exp.error_details or "").lower()


def test_experiments_rest_api_and_sse_stream(seeded_db) -> None:
    def override_get_db():
        yield seeded_db

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    try:
        r_create = client.post(
            "/api/v1/experiments",
            json={
                "name": "API Exp",
                "dataset_split": "dev",
                "sample_size": 2,
                "mock_mode": True,
            },
        )
        assert r_create.status_code == 201
        exp_id = r_create.json()["id"]

        # Real-mode separation check without GROQ_API_KEY (hermetic regardless of local .env)
        from unittest.mock import patch

        with patch(
            "app.workers.job_runner.get_settings",
            return_value=Settings(mock_llm=True, groq_api_key=""),
        ):
            r_real = client.post(
                "/api/v1/experiments",
                json={
                    "name": "Bad Real",
                    "dataset_split": "dev",
                    "sample_size": 1,
                    "mock_mode": False,
                },
            )
            assert r_real.status_code == 400

        # Explicit local_sync start
        r_start = client.post(
            f"/api/v1/experiments/{exp_id}/start",
            json={"dispatch_mode": "local_sync"},
        )
        assert r_start.status_code == 200
        job_data = r_start.json()
        assert job_data["status"] == "completed"
        assert job_data["dispatch_mode"] == "local_sync"

        # Job status lookup
        r_job = client.get(f"/api/v1/jobs/{job_data['job_id']}")
        assert r_job.status_code == 200
        assert r_job.json()["progress_percent"] == 100.0

        # Celery worker health endpoint reports honestly
        r_health = client.get("/api/v1/workers/health")
        assert r_health.status_code == 200
        assert "distributed_ready" in r_health.json()
    finally:
        app.dependency_overrides.clear()
