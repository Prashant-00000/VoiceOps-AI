"""Phase 7 tests: audio validation, STT/TTS services, temp file cleanup, duplicate
submission prevention, guardrail-blocked TTS prevention, voice latency persistence,
voice observability, and default borrower redaction."""

from __future__ import annotations

import io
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
from app.core.conversation_engine import ConversationEngine  # noqa: E402
from app.db.models import APIUsage, Base, Borrower  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.services.speech_to_text import (  # noqa: E402
    AudioValidationError,
    cleanup_temp_audio,
    estimate_stt_cost_usd,
    transcribe_audio_bytes,
    validate_audio_upload,
)
from app.services.text_to_speech import MockTTSProvider, TTSProviderError  # noqa: E402
from seed_database import seed_dataset, seed_prompts  # noqa: E402

SAMPLE_WAV = (
    b"RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00"
    b"\x80>\x00\x00\x00}\x00\x00\x02\x00\x10\x00data\x00\x00\x00\x00"
)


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


def test_audio_validation_rejects_empty_bad_format_oversize_and_duration() -> None:
    with pytest.raises(AudioValidationError, match="empty"):
        validate_audio_upload(filename="clip.webm", content=b"")

    with pytest.raises(AudioValidationError, match="Unsupported"):
        validate_audio_upload(filename="clip.exe", content=b"abc")

    with pytest.raises(AudioValidationError, match="maximum size"):
        validate_audio_upload(filename="clip.wav", content=b"x" * (2 * 1024 * 1024), max_mb=1)

    with pytest.raises(AudioValidationError, match="duration"):
        validate_audio_upload(filename="clip.wav", content=SAMPLE_WAV, duration_seconds=180.0)

    assert validate_audio_upload(filename="sample.wav", content=SAMPLE_WAV) == ".wav"


def test_stt_cost_estimation_and_temp_cleanup(tmp_path: Path) -> None:
    cost, _ = estimate_stt_cost_usd("whisper-large-v3-turbo", 3600.0)
    assert cost == 0.04
    unknown_cost, _ = estimate_stt_cost_usd("unknown-model", 60.0)
    assert unknown_cost is None

    f = tmp_path / "temp_test.wav"
    f.write_bytes(SAMPLE_WAV)
    assert f.exists()
    cleanup_temp_audio(f, retain=True)
    assert f.exists()
    cleanup_temp_audio(f, retain=False)
    assert not f.exists()


def test_mock_stt_explicitly_labeled_and_missing_key_rejected() -> None:
    res = transcribe_audio_bytes(
        content=SAMPLE_WAV,
        filename="sample.wav",
        mock_mode=True,
        settings=Settings(mock_llm=True),
    )
    assert res.provider == "mock"
    assert "MOCK STT" in res.text

    with pytest.raises(Exception, match="GROQ_API_KEY"):
        transcribe_audio_bytes(
            content=SAMPLE_WAV,
            filename="sample.wav",
            mock_mode=False,
            settings=Settings(mock_llm=True, groq_api_key=""),
        )


def test_default_borrower_redaction_enforced(seeded_db) -> None:
    def override_get_db():
        yield seeded_db

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    try:
        r_default = client.get("/api/v1/borrowers?limit=2")
        assert r_default.status_code == 200
        item = r_default.json()["items"][0]
        assert item["persona"] == "hidden"
        assert item["expected_outcome"] == "hidden"
        assert item["dummy_birth_year"] is None

        r_admin = client.get("/api/v1/borrowers?include_hidden=true&limit=2")
        assert r_admin.status_code == 200
        admin_item = r_admin.json()["items"][0]
        assert admin_item["persona"] != "hidden"
    finally:
        app.dependency_overrides.clear()


def test_voice_turn_pipeline_dedup_observability_and_tts_safety(seeded_db) -> None:
    import uuid

    unique_prefix = uuid.uuid4().hex[:8]
    coop = (
        seeded_db.query(Borrower)
        .filter(Borrower.dataset_split == "dev", Borrower.persona == "cooperative")
        .first()
    )
    conv = ConversationEngine(Settings(mock_llm=True)).start_conversation(
        seeded_db, borrower_id=coop.id, mode="manual", mock_mode=True, ignore_call_window=True
    )

    def override_get_db():
        yield seeded_db

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    try:
        # 1. Valid mock voice turn end-to-end
        r1 = client.post(
            f"/api/v1/voice/conversations/{conv.id}/turn",
            files={"file": ("clip.wav", io.BytesIO(SAMPLE_WAV), "audio/wav")},
            data={
                "language_hint": "hinglish",
                "duration_seconds": "1.8",
                "client_turn_id": f"{unique_prefix}-t1",
            },
        )
        assert r1.status_code == 200
        body = r1.json()
        assert body["is_mock"] is True
        assert body["audio"] is not None
        assert body["latency"]["stt_latency_ms"] > 0
        assert body["latency"]["tts_latency_ms"] > 0
        assert body["latency"]["end_to_end_ms"] > 0

        # 2. Duplicate audio submission rejected with 409
        r_dup = client.post(
            f"/api/v1/voice/conversations/{conv.id}/turn",
            files={"file": ("clip.wav", io.BytesIO(SAMPLE_WAV), "audio/wav")},
            data={"client_turn_id": f"{unique_prefix}-t1"},
        )
        assert r_dup.status_code == 409

        # 3. Verify STT & TTS telemetry persisted in APIUsage and exposed in /observability
        svcs = {
            u.service
            for u in seeded_db.query(APIUsage).filter(APIUsage.conversation_id == conv.id).all()
        }
        assert "stt" in svcs and "tts" in svcs and "llm" in svcs

        r_obs = client.get("/api/v1/observability?is_mock=true")
        assert r_obs.status_code == 200
        assert r_obs.json()["voice"]["stt"]["request_count"] >= 1
        assert r_obs.json()["voice"]["tts"]["request_count"] >= 1

        # 4. Graceful degradation when TTS provider fails (returns text response + tts_error)
        class FailingTTS:
            name = "failing"

            def synthesize(self, text: str, language: str = "english"):
                raise TTSProviderError("TTS network outage")

        with patch("app.api.routes.voice.get_tts_provider", return_value=FailingTTS()):
            r_fail_tts = client.post(
                f"/api/v1/voice/conversations/{conv.id}/turn",
                files={"file": ("clip.wav", io.BytesIO(SAMPLE_WAV), "audio/wav")},
                data={"client_turn_id": f"{unique_prefix}-t2"},
            )
        assert r_fail_tts.status_code == 200
        assert r_fail_tts.json()["audio"] is None
        assert "TTS network outage" in (r_fail_tts.json()["tts_error"] or "")

        # 5. Blocked unsafe agent reply is NEVER sent to TTS
        spy_texts: list[str] = []

        class SpyTTS(MockTTSProvider):
            def synthesize(self, text: str, language: str = "english"):
                spy_texts.append(text)
                return super().synthesize(text, language)

        conv2 = ConversationEngine(Settings(mock_llm=True)).start_conversation(
            seeded_db, borrower_id=coop.id, mode="manual", mock_mode=True, ignore_call_window=True
        )
        with (
            patch(
                "app.api.routes.voice.get_tts_provider", return_value=SpyTTS()
            ),
            patch(
                "app.core.conversation_engine.ConversationEngine.process_user_turn",
                side_effect=lambda db, conversation_id, user_text: _inject_blocked_msg(
                    db, conversation_id
                ),
            ),
        ):
            r_safe = client.post(
                f"/api/v1/voice/conversations/{conv2.id}/turn",
                files={"file": ("clip.wav", io.BytesIO(SAMPLE_WAV), "audio/wav")},
                data={"client_turn_id": f"{unique_prefix}-safe1"},
            )
        assert r_safe.status_code == 200
        assert r_safe.json()["guardrail_blocked_replaced"] is True
        assert spy_texts, "Spy TTS should have been called with the safe fallback text"
        assert "OTP" not in spy_texts[0]
        assert "police" not in spy_texts[0].lower()
    finally:
        app.dependency_overrides.clear()


def _inject_blocked_msg(db, conversation_id: str):
    from app.db.models import Conversation, Message

    conv = db.get(Conversation, conversation_id)
    seq = len(conv.messages) + 1
    msg = Message(
        conversation_id=conv.id,
        sequence_number=seq,
        sender="agent",
        content="Before we proceed, please confirm your birth year for identity verification.",
        action="ask_verification",
        guardrail_blocked=True,
        original_blocked_content="Send your OTP or police will arrest you!",
    )
    db.add(msg)
    conv.messages.append(msg)
    db.commit()
    db.refresh(conv)
    return conv
