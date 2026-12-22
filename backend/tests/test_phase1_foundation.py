"""Phase 1 foundation tests: config validation, dataset stratification, DB schema & API."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from app.config import Settings  # noqa: E402
from app.db.models import Base, Borrower, PromptVersion, Scenario  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.main import app  # noqa: E402
from generate_dataset import PERSONA_SPECS, generate_dataset  # noqa: E402
from seed_database import seed_dataset, seed_prompts  # noqa: E402


def test_settings_reject_missing_groq_key_when_not_mock() -> None:
    with pytest.raises(ValidationError, match="GROQ_API_KEY"):
        Settings(mock_llm=False, groq_api_key="")


def test_settings_reject_invalid_call_window() -> None:
    with pytest.raises(ValidationError, match="CALL_START_HOUR"):
        Settings(mock_llm=True, call_start_hour=20, call_end_hour=8)


def test_dataset_generation_reproducible_and_stratified() -> None:
    b1, s1 = generate_dataset(seed=42)
    b2, s2 = generate_dataset(seed=42)
    assert b1 == b2
    assert s1 == s2
    assert len(b1) == 120
    assert len(s1) == 120

    dev = [b for b in b1 if b["dataset_split"] == "dev"]
    holdout = [b for b in b1 if b["dataset_split"] == "holdout"]
    assert len(dev) == 80
    assert len(holdout) == 40

    expected_personas = {spec["persona"] for spec in PERSONA_SPECS}
    assert {b["persona"] for b in dev} == expected_personas
    assert {b["persona"] for b in holdout} == expected_personas

    for split_rows in (dev, holdout):
        assert {b["preferred_language"] for b in split_rows} == {"hinglish", "hindi", "english"}


def test_generated_data_files_exist_and_match_schema() -> None:
    borrowers = json.loads((REPO_ROOT / "data" / "borrowers.json").read_text(encoding="utf-8"))
    scenarios = json.loads((REPO_ROOT / "data" / "scenarios.json").read_text(encoding="utf-8"))
    assert len(borrowers) == 120
    assert len(scenarios) == 120


def test_database_tables_seed_and_foundation_api() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)

    expected_tables = {
        "borrowers",
        "scenarios",
        "prompt_versions",
        "experiments",
        "conversations",
        "messages",
        "state_transitions",
        "evaluations",
        "root_causes",
        "experiment_runs",
        "api_usage",
        "reports",
    }
    assert expected_tables.issubset(set(inspect(engine).get_table_names()))

    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = testing_session()
    try:
        # Seed twice to verify idempotency
        p1 = seed_prompts(db)
        b1, s1 = seed_dataset(db)
        db.commit()
        assert (p1, b1, s1) == (3, 120, 120)

        p2 = seed_prompts(db)
        b2, s2 = seed_dataset(db)
        db.commit()
        assert (p2, b2, s2) == (0, 0, 0)

        assert db.query(Borrower).count() == 120
        assert db.query(Scenario).count() == 120
        assert db.query(PromptVersion).count() == 3

        def override_get_db():
            yield db

        app.dependency_overrides[get_db] = override_get_db
        client = TestClient(app)

        resp = client.get("/api/v1/borrowers?dataset_split=dev&limit=200")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 80
        assert len(body["items"]) == 80

        resp_holdout = client.get("/api/v1/scenarios?dataset_split=holdout&limit=10")
        assert resp_holdout.status_code == 200
        assert "REDACTED" in resp_holdout.json()["items"][0]["borrower_instructions"]

        resp_prompts = client.get("/api/v1/prompts?prompt_type=collections")
        assert resp_prompts.status_code == 200
        assert len(resp_prompts.json()) == 1
        assert resp_prompts.json()[0]["id"] == "v1"

        resp_404 = client.get("/api/v1/borrowers/B999")
        assert resp_404.status_code == 404
    finally:
        app.dependency_overrides.clear()
        db.close()
        engine.dispose()
