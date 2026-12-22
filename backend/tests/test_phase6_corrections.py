"""Phase 6 backend tests: Phase 5 reconciliation fixes, Hindi refusal regression,
paired McNemar CI, Reports (MD + PDF), Observability & safe redacted borrowers."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from app.analytics.comparison import paired_discordant_ci_95  # noqa: E402
from app.analytics.funnel import AnalyticsFilters, query_conversion_funnel  # noqa: E402
from app.config import Settings  # noqa: E402
from app.core.conversation_engine import ConversationEngine  # noqa: E402
from app.db.models import Base, Borrower  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.evaluation.evaluator import EvaluationEngine  # noqa: E402
from app.main import app  # noqa: E402
from app.workers.job_runner import create_experiment, run_experiment_batch  # noqa: E402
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


def test_hindi_refusal_mock_regression_fix(seeded_db) -> None:
    """B044 regression: Hindi refusal utterance must record outcome='refused' consistently."""
    b = seeded_db.get(Borrower, "B044")
    assert b is not None and b.preferred_language == "hindi" and b.persona == "refusing_payment"

    conv = ConversationEngine(Settings(mock_llm=True)).run_automated_conversation(
        seeded_db, borrower_id="B044", mock_mode=True, ignore_call_window=True
    )
    assert conv.outcome == "refused"
    ev, _ = EvaluationEngine(Settings(mock_llm=True)).evaluate_conversation(
        seeded_db, conv.id, mock_mode=True
    )
    assert ev.overall_passed is True
    assert ev.outcome_accurate is True


def test_paired_discordant_ci_mcnemar() -> None:
    pairs = [(True, True)] * 10 + [(False, True)] * 6 + [(True, False)] * 1 + [(False, False)] * 3
    res = paired_discordant_ci_95(pairs)
    assert res["n_pairs"] == 20
    assert res["gains"] == 6 and res["losses"] == 1
    assert res["diff_pp"] == 25.0
    assert res["ci95_pp"][0] < 25.0 < res["ci95_pp"][1]
    assert res["mcnemar_chi2"] > 0


def test_reports_observability_and_redacted_borrowers_api(seeded_db) -> None:
    exp = create_experiment(
        seeded_db,
        name="Report Test Exp",
        dataset_split="dev",
        sample_size=6,
        mock_mode=True,
        settings=Settings(mock_llm=True),
    )
    run_experiment_batch(seeded_db, exp.id, dispatch_mode="local_sync")

    # Verify separated compliance vs overall eval rates exist
    f = query_conversion_funnel(
        seeded_db, AnalyticsFilters(experiment_id=exp.id, is_mock=True)
    )
    assert "compliance_pass_rate" in f["rates"]
    assert "overall_eval_pass_rate" in f["rates"]
    assert "correctly_handled_non_convertible" in f["non_convertible_context"]

    def override_get_db():
        yield seeded_db

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    try:
        # Redacted borrowers hide persona, expected_outcome, and birth year
        rb = client.get("/api/v1/borrowers?dataset_split=dev&redact_hidden=true&limit=3")
        assert rb.status_code == 200
        first = rb.json()["items"][0]
        assert first["persona"] == "hidden"
        assert first["expected_outcome"] == "hidden"
        assert first["dummy_birth_year"] is None

        # Budget estimate route
        re_est = client.get("/api/v1/experiments/estimate?dataset_split=dev")
        assert re_est.status_code == 200
        assert re_est.json()["total_scenarios"] == 80

        # Generate report + download MD & PDF
        r_rep = client.post("/api/v1/reports", json={"experiment_id": exp.id})
        assert r_rep.status_code == 201
        rid = r_rep.json()["id"]
        assert r_rep.json()["has_pdf"] is True

        r_md = client.get(f"/api/v1/reports/{rid}/markdown")
        assert r_md.status_code == 200
        assert "What Happened?" in r_md.text

        r_pdf = client.get(f"/api/v1/reports/{rid}/pdf")
        assert r_pdf.status_code == 200
        assert "application/pdf" in r_pdf.headers["content-type"]

        # Observability route
        r_obs = client.get("/api/v1/observability?is_mock=true")
        assert r_obs.status_code == 200
        assert "health" in r_obs.json() and "usage" in r_obs.json()
    finally:
        app.dependency_overrides.clear()
