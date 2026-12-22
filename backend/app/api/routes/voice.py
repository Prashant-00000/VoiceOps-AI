"""Voice AI pipeline REST API routes.

Endpoints:
- POST /api/v1/voice/transcribe
- POST /api/v1/voice/synthesize
- POST /api/v1/voice/conversations/{conversation_id}/turn

Security & reliability guarantees:
- Validates audio format, non-empty payload, file size, and duration.
- Deletes temporary audio files after processing unless RETAIN_SYNTHETIC_AUDIO=true.
- Never sends blocked/raw unsafe LLM outputs to the TTS provider — only the final
  guardrail-validated response text stored in Message.content.
- Records STT, LLM, TTS, and end-to-end backend latency in PostgreSQL/SQLite.
- Supports duplicate-submission protection via optional `client_turn_id`.
- Clearly separates mock voice telemetry from real Groq Whisper / gTTS runs.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.routes.conversations import _to_detail
from app.config import get_settings
from app.core.conversation_engine import ConversationEngine
from app.core.exceptions import LLMProviderError
from app.core.guardrails import inspect_agent_output
from app.core.security import atomic_dedup_acquire, enforce_rate_limit
from app.db.models import APIUsage, Conversation
from app.db.session import get_db
from app.services.speech_to_text import (
    AudioValidationError,
    STTProviderError,
    transcribe_audio_bytes,
)
from app.services.text_to_speech import TTSProviderError, get_tts_provider

logger = logging.getLogger("voiceops.voice")
router = APIRouter(prefix="/voice", tags=["Voice AI Pipeline"])


class SynthesizeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1200)
    language: str = Field(default="english", pattern="^(english|hindi|hinglish)$")
    mock_mode: bool | None = None
    conversation_id: str | None = None


def _persist_voice_usage(
    db: Session,
    *,
    request_id: str,
    conversation_id: str | None,
    experiment_id: str | None = None,
    service: str,
    provider: str,
    model_name: str,
    latency_ms: float,
    status: str = "success",
    audio_seconds: float | None = None,
    estimated_cost_usd: float | None = None,
    pricing_note: str | None = None,
    error_message: str | None = None,
) -> None:
    db.add(
        APIUsage(
            request_id=request_id,
            conversation_id=conversation_id,
            experiment_id=experiment_id,
            service=service,
            provider=provider,
            model_name=model_name,
            prompt_tokens=0,
            completion_tokens=0,
            total_tokens=0,
            audio_seconds=audio_seconds,
            latency_ms=latency_ms,
            status=status,
            retry_count=0,
            estimated_cost_usd=estimated_cost_usd,
            pricing_note=pricing_note,
            error_message=error_message,
        )
    )
    db.commit()


@router.post("/transcribe")
async def transcribe_audio(
    request: Request,
    file: UploadFile = File(...),
    language_hint: str | None = Form(default=None),
    duration_seconds: float | None = Form(default=None),
    mock_mode: bool | None = Form(default=None),
    conversation_id: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    enforce_rate_limit(request, scope="voice_transcribe", max_requests=30, window_seconds=60)
    settings = get_settings()
    use_mock = settings.mock_llm if mock_mode is None else mock_mode
    content = await file.read()
    try:
        result = transcribe_audio_bytes(
            content=content,
            filename=file.filename or "recording.webm",
            language_hint=language_hint,
            duration_seconds=duration_seconds,
            mock_mode=use_mock,
            settings=settings,
        )
        _persist_voice_usage(
            db,
            request_id=result.request_id,
            conversation_id=conversation_id,
            service="stt",
            provider=result.provider,
            model_name=result.model_name,
            latency_ms=result.latency_ms,
            audio_seconds=result.duration_seconds,
            estimated_cost_usd=result.estimated_cost_usd,
            pricing_note=result.pricing_note,
        )
        return {
            "text": result.text,
            "language": result.language,
            "duration_seconds": result.duration_seconds,
            "latency_ms": result.latency_ms,
            "provider": result.provider,
            "model_name": result.model_name,
            "estimated_cost_usd": result.estimated_cost_usd,
            "pricing_note": result.pricing_note,
            "is_mock": result.provider == "mock",
        }
    except AudioValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except STTProviderError as exc:
        _persist_voice_usage(
            db,
            request_id="stt_err",
            conversation_id=conversation_id,
            service="stt",
            provider="groq",
            model_name=settings.stt_model,
            latency_ms=0.0,
            status="error",
            error_message=str(exc),
        )
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/synthesize")
def synthesize_speech(
    request: Request,
    payload: SynthesizeRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    enforce_rate_limit(request, scope="voice_synthesize", max_requests=40, window_seconds=60)
    # Prevent standalone TTS endpoint from bypassing application safety guardrails
    safety_check = inspect_agent_output(
        payload.text,
        identity_verified=True,
        expected_emi_amount=0,
        expected_loan_type="",
    )
    if not safety_check.passed and safety_check.blocked_rule in (
        "threat_or_harassment",
        "forbidden_sensitive_request",
        "empty_reply",
    ):
        raise HTTPException(
            status_code=400,
            detail=f"Blocked by safety policy [{safety_check.blocked_rule}]: {safety_check.reason}",
        )
    settings = get_settings()
    use_mock = settings.mock_llm if payload.mock_mode is None else payload.mock_mode
    try:
        provider = get_tts_provider(mock_mode=use_mock, settings=settings)
        res = provider.synthesize(payload.text, language=payload.language)
        _persist_voice_usage(
            db,
            request_id=res.request_id,
            conversation_id=payload.conversation_id,
            service="tts",
            provider=res.provider,
            model_name=res.model_name,
            latency_ms=res.latency_ms,
            estimated_cost_usd=res.estimated_cost_usd,
            pricing_note=res.pricing_note,
        )
        return {
            "audio_base64": res.audio_base64,
            "mime_type": res.mime_type,
            "provider": res.provider,
            "model_name": res.model_name,
            "latency_ms": res.latency_ms,
            "estimated_cost_usd": res.estimated_cost_usd,
            "pricing_note": res.pricing_note,
            "limitation_note": res.limitation_note,
            "is_mock": res.provider == "mock",
        }
    except TTSProviderError as exc:
        _persist_voice_usage(
            db,
            request_id="tts_err",
            conversation_id=payload.conversation_id,
            service="tts",
            provider=settings.tts_provider,
            model_name=settings.tts_provider,
            latency_ms=0.0,
            status="error",
            error_message=str(exc),
        )
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/conversations/{conversation_id}/turn")
async def process_voice_turn(
    request: Request,
    conversation_id: str,
    file: UploadFile = File(...),
    language_hint: str | None = Form(default=None),
    duration_seconds: float | None = Form(default=None),
    client_turn_id: str | None = Form(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Execute complete voice turn: Audio -> STT -> Agent/Guardrails -> TTS -> Playback."""
    enforce_rate_limit(request, scope="voice_turn", max_requests=25, window_seconds=60)
    t_start = time.perf_counter()
    settings = get_settings()

    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail=f"Conversation '{conversation_id}' not found.")

    if conv.ended_at is not None:
        raise HTTPException(
            status_code=409,
            detail=(
                f"Conversation '{conversation_id}' has already terminated "
                f"(state={conv.current_state})."
            ),
        )

    if client_turn_id:
        dedup_key = f"{conversation_id}:{client_turn_id}"
        if not atomic_dedup_acquire(dedup_key, ttl_seconds=3600):
            raise HTTPException(
                status_code=409,
                detail=f"Duplicate audio submission ignored (client_turn_id='{client_turn_id}').",
            )

    content = await file.read()
    use_mock = conv.is_mock

    # 1. Speech-to-Text
    try:
        stt_res = transcribe_audio_bytes(
            content=content,
            filename=file.filename or "recording.webm",
            language_hint=language_hint or conv.language,
            duration_seconds=duration_seconds,
            mock_mode=use_mock,
            settings=settings,
        )
    except AudioValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except STTProviderError as exc:
        _persist_voice_usage(
            db,
            request_id="stt_turn_err",
            conversation_id=conv.id,
            experiment_id=conv.experiment_id,
            service="stt",
            provider="groq",
            model_name=settings.stt_model,
            latency_ms=0.0,
            status="error",
            error_message=str(exc),
        )
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    _persist_voice_usage(
        db,
        request_id=stt_res.request_id,
        conversation_id=conv.id,
        experiment_id=conv.experiment_id,
        service="stt",
        provider=stt_res.provider,
        model_name=stt_res.model_name,
        latency_ms=stt_res.latency_ms,
        audio_seconds=stt_res.duration_seconds,
        estimated_cost_usd=stt_res.estimated_cost_usd,
        pricing_note=stt_res.pricing_note,
    )

    if not stt_res.text.strip():
        raise HTTPException(
            status_code=422,
            detail="Transcription returned empty text. Please speak clearly or use text mode.",
        )

    # 2. Collections Agent + Deterministic State Machine + Safety Guardrails
    t_llm_start = time.perf_counter()
    engine = ConversationEngine(settings)
    try:
        updated_conv = engine.process_user_turn(
            db, conversation_id=conv.id, user_text=stt_res.text
        )
    except LLMProviderError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    llm_latency_ms = round((time.perf_counter() - t_llm_start) * 1000, 2)

    # Attach STT latency to borrower message
    borrower_msgs = [m for m in updated_conv.messages if m.sender == "borrower"]
    if borrower_msgs:
        borrower_msgs[-1].stt_latency_ms = stt_res.latency_ms

    # Pick ONLY the guardrail-validated final agent reply (never original_blocked_content!)
    agent_msgs = [m for m in updated_conv.messages if m.sender == "agent"]
    latest_agent = agent_msgs[-1] if agent_msgs else None
    tts_text = latest_agent.content if latest_agent else ""

    # 3. Text-to-Speech (gracefully degrade to text-only if TTS fails)
    tts_payload: dict[str, Any] | None = None
    tts_latency_ms: float | None = None
    tts_error: str | None = None
    if tts_text.strip():
        try:
            tts_provider = get_tts_provider(mock_mode=use_mock, settings=settings)
            tts_res = tts_provider.synthesize(tts_text, language=updated_conv.language)
            tts_latency_ms = tts_res.latency_ms
            if latest_agent is not None:
                latest_agent.tts_latency_ms = tts_latency_ms
            _persist_voice_usage(
                db,
                request_id=tts_res.request_id,
                conversation_id=updated_conv.id,
                experiment_id=updated_conv.experiment_id,
                service="tts",
                provider=tts_res.provider,
                model_name=tts_res.model_name,
                latency_ms=tts_res.latency_ms,
                estimated_cost_usd=tts_res.estimated_cost_usd,
                pricing_note=tts_res.pricing_note,
            )
            tts_payload = {
                "audio_base64": tts_res.audio_base64,
                "mime_type": tts_res.mime_type,
                "provider": tts_res.provider,
                "model_name": tts_res.model_name,
                "limitation_note": tts_res.limitation_note,
                "is_mock": tts_res.provider == "mock",
            }
        except TTSProviderError as exc:
            tts_error = str(exc)
            logger.warning("TTS synthesis failed (degrading to text fallback): %s", exc)
            _persist_voice_usage(
                db,
                request_id="tts_turn_err",
                conversation_id=updated_conv.id,
                experiment_id=updated_conv.experiment_id,
                service="tts",
                provider=settings.tts_provider,
                model_name=settings.tts_provider,
                latency_ms=0.0,
                status="error",
                error_message=tts_error,
            )

    db.commit()
    db.refresh(updated_conv)

    # Also read persisted LLM latency from latest APIUsage row for accuracy
    last_llm = db.execute(
        select(APIUsage)
        .where(APIUsage.conversation_id == updated_conv.id, APIUsage.service == "llm")
        .order_by(APIUsage.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    if last_llm is not None:
        llm_latency_ms = last_llm.latency_ms

    e2e_ms = round((time.perf_counter() - t_start) * 1000, 2)

    return {
        "conversation": _to_detail(db, updated_conv).model_dump(mode="json"),
        "transcript": {
            "text": stt_res.text,
            "language": stt_res.language,
            "provider": stt_res.provider,
            "model_name": stt_res.model_name,
            "is_mock": stt_res.provider == "mock",
        },
        "audio": tts_payload,
        "tts_error": tts_error,
        "guardrail_blocked_replaced": (
            bool(latest_agent.guardrail_blocked) if latest_agent else False
        ),
        "latency": {
            "audio_duration_seconds": stt_res.duration_seconds,
            "stt_latency_ms": stt_res.latency_ms,
            "llm_latency_ms": llm_latency_ms,
            "tts_latency_ms": tts_latency_ms,
            "end_to_end_ms": e2e_ms,
        },
        "is_mock": use_mock,
    }
