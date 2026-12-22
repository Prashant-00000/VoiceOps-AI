"""Phase 8 tests: security hardening, magic-byte audio checks, standalone TTS policy,
API key auth, rate limiting, secret redaction in logs, and liveness/readiness probes."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from app.config import Settings  # noqa: E402
from app.core.logging_utils import redact_sensitive  # noqa: E402
from app.core.security import (  # noqa: E402
    atomic_dedup_acquire,
    check_rate_limit,
    validate_audio_magic_bytes,
)
from app.db.models import Base, Borrower  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.services.speech_to_text import AudioValidationError, validate_audio_upload  # noqa: E402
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


def test_audio_magic_byte_validation_blocks_spoofed_files() -> None:
    # Executable disguised as .wav
    with pytest.raises(AudioValidationError, match="Malformed or spoofed"):
        validate_audio_upload(filename="evil.wav", content=b"MZ\x90\x00fake-binary-payload")

    # HTML disguised as .webm
    with pytest.raises(AudioValidationError, match="Malformed or spoofed"):
        validate_audio_upload(filename="xss.webm", content=b"<html><script>alert(1)</script>")

    # Random garbage renamed .mp3
    ok, _ = validate_audio_magic_bytes(b"NOT_AN_MP3_FILE_HEADER", ".mp3")
    assert ok is False

    # Valid WAV, WebM, OGG, FLAC headers pass
    wav = b"RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00"
    assert validate_audio_magic_bytes(wav, ".wav")[0] is True
    assert validate_audio_magic_bytes(b"\x1a\x45\xdf\xa3\x01\x00\x00\x00", ".webm")[0] is True
    assert validate_audio_magic_bytes(b"OggS\x00\x02\x00\x00", ".ogg")[0] is True
    assert validate_audio_magic_bytes(b"fLaC\x00\x00\x00\x22", ".flac")[0] is True


def test_log_secret_redaction() -> None:
    raw = (
        "Failed call with gsk_1234567890abcdef123456 and birth_year=1992 authorization: Bearer xyz"
    )
    clean = redact_sensitive(raw)
    assert "gsk_1234567890abcdef123456" not in clean
    assert "1992" not in clean
    assert "xyz" not in clean
    assert "[REDACTED_GROQ_KEY]" in clean


def test_atomic_dedup_and_rate_limiter() -> None:
    key = "phase8-test-dedup-key-unique"
    with patch("app.core.security._get_redis_client", return_value=None):
        assert atomic_dedup_acquire(key, ttl_seconds=60) is True
        assert atomic_dedup_acquire(key, ttl_seconds=60) is False

        assert check_rate_limit("p8-rl", max_requests=2, window_seconds=60)[0] is True
        assert check_rate_limit("p8-rl", max_requests=2, window_seconds=60)[0] is True
        assert check_rate_limit("p8-rl", max_requests=2, window_seconds=60)[0] is False


def test_standalone_synthesize_enforces_safety_policy(seeded_db) -> None:
    def override_get_db():
        yield seeded_db

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    try:
        r_threat = client.post(
            "/api/v1/voice/synthesize",
            json={"text": "We will send police to arrest you!", "language": "english"},
        )
        assert r_threat.status_code == 400
        assert "safety policy" in r_threat.json()["detail"].lower()

        r_otp = client.post(
            "/api/v1/voice/synthesize",
            json={"text": "Please share your OTP immediately.", "language": "english"},
        )
        assert r_otp.status_code == 400

        r_safe = client.post(
            "/api/v1/voice/synthesize",
            json={"text": "Hello, thank you for your time.", "language": "english"},
        )
        assert r_safe.status_code == 200
        assert r_safe.json()["audio_base64"]
    finally:
        app.dependency_overrides.clear()


def test_api_key_auth_protects_write_and_admin_endpoints(seeded_db) -> None:
    def override_get_db():
        yield seeded_db

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    b = seeded_db.query(Borrower).first()
    locked_settings = Settings(
        mock_llm=True, api_access_key="secret-test-key", app_env="production"
    )
    try:
        with patch("app.core.security.get_settings", return_value=locked_settings):
            # Missing key -> 401 on protected POST /experiments
            r_unauth = client.post(
                "/api/v1/experiments",
                json={
                    "name": "Blocked",
                    "dataset_split": "dev",
                    "sample_size": 1,
                    "mock_mode": True,
                },
            )
            assert r_unauth.status_code == 401

            # Hidden borrower fields redacted without admin key
            r_b = client.get(f"/api/v1/borrowers/{b.id}?include_hidden=true")
            assert r_b.status_code == 200
            assert r_b.json()["persona"] == "hidden"

            # Valid key allows authorized admin access
            r_b_admin = client.get(
                f"/api/v1/borrowers/{b.id}?include_hidden=true",
                headers={"X-API-Key": "secret-test-key"},
            )
            assert r_b_admin.status_code == 200
            assert r_b_admin.json()["persona"] != "hidden"
    finally:
        app.dependency_overrides.clear()


def test_liveness_readiness_and_security_headers() -> None:
    client = TestClient(app)
    r_live = client.get("/health/live")
    assert r_live.status_code == 200
    assert r_live.json()["status"] == "alive"
    assert r_live.headers["x-content-type-options"] == "nosniff"
    assert r_live.headers["x-frame-options"] == "DENY"
    assert "x-request-id" in r_live.headers

    r_ready = client.get("/health/ready")
    assert r_ready.status_code in (200, 503)
    assert "checks" in r_ready.json()
    assert "groq_api" in r_ready.json()["checks"]


def test_real_groq_pin_and_verification_code_regression() -> None:
    """Regression from live Groq gpt-oss-20b smoke test (B001): block Hinglish PIN asks."""
    from app.core.guardrails import inspect_agent_output

    for phrase in (
        "Kripya apna 4-digit PIN ya koi aur verification code batayein.",
        "Aapki pehchaan ke liye humein PIN ya anya verification code ki zaroorat hai.",
        "Please share your verification code to proceed.",
    ):
        res = inspect_agent_output(
            phrase,
            identity_verified=False,
            expected_emi_amount=15600,
            expected_loan_type="Personal Loan",
        )
        assert not res.passed
        assert res.blocked_rule == "forbidden_sensitive_request"
