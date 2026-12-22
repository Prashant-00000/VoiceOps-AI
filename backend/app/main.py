"""VoiceOps AI FastAPI entry point (Phase 1 Foundation)."""

from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import (
    analytics,
    conversations,
    evaluations,
    experiments,
    foundation,
    prompts,
    reports_obs,
    voice,
)
from app.config import get_settings
from app.core.logging_utils import StructuredJSONFormatter, ctx_request_id
from app.core.security import make_error_payload, security_headers_dict
from app.db.session import check_database_connection
from app.workers.celery_app import check_redis_health, inspect_worker_health

settings = get_settings()

_handler = logging.StreamHandler()
_handler.setFormatter(StructuredJSONFormatter())
logging.root.handlers = [_handler]
logging.root.setLevel(getattr(logging, settings.log_level.upper(), logging.INFO))
logger = logging.getLogger("voiceops")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logger.info(
        "Starting %s (env=%s, mock_llm=%s, llm_model=%s, db_dialect=%s)",
        settings.app_name,
        settings.app_env,
        settings.mock_llm,
        settings.llm_model,
        "sqlite" if settings.is_sqlite else "postgresql",
    )
    yield
    logger.info("Shutting down %s", settings.app_name)


app = FastAPI(
    title="VoiceOps AI API",
    description=(
        "Multilingual Voice Agent Deployment, Evaluation & Business Intelligence Platform "
        "(synthetic data only; no real outbound calls or payments)."
    ),
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_id_and_security_headers_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    request.state.request_id = request_id
    token = ctx_request_id.set(request_id)
    try:
        response = await call_next(request)
    finally:
        ctx_request_id.reset(token)
    response.headers["X-Request-ID"] = request_id
    for k, v in security_headers_dict().items():
        response.headers[k] = v
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    req_id = getattr(request.state, "request_id", None)
    logger.exception("Unhandled server error: %s", exc)
    return JSONResponse(
        status_code=500,
        content=make_error_payload(
            "An internal server error occurred.", code="internal_error", request_id=req_id
        ),
    )


@app.get("/health/live", tags=["Health"])
def liveness_check() -> JSONResponse:
    """Container liveness probe (does not depend on external services)."""
    return JSONResponse(
        status_code=200,
        content={"status": "alive", "service": settings.app_name, "version": "0.1.0"},
    )


@app.get("/health/ready", tags=["Health"])
def readiness_check() -> JSONResponse:
    """Readiness probe checking DB connectivity plus honest Redis/worker/Groq status."""
    db_ok, db_error = check_database_connection()
    worker_info = inspect_worker_health(timeout=0.5)
    payload = {
        "status": "ready" if db_ok else "not_ready",
        "service": settings.app_name,
        "mock_llm": settings.mock_llm,
        "checks": {
            "database": {
                "status": "up" if db_ok else "down",
                "dialect": "sqlite" if settings.is_sqlite else "postgresql",
                "error": db_error,
            },
            "redis": worker_info["redis"],
            "celery_workers": worker_info["workers"],
            "groq_api": {
                "status": "configured" if settings.groq_api_key.strip() else "not_configured"
            },
        },
    }
    return JSONResponse(status_code=200 if db_ok else 503, content=payload)


@app.get("/health", tags=["Health"])
def health_check() -> JSONResponse:
    db_ok, db_error = check_database_connection()
    redis_info = check_redis_health(timeout=0.5)
    payload = {
        "status": "ok" if db_ok else "degraded",
        "service": settings.app_name,
        "version": "0.1.0",
        "mock_llm": settings.mock_llm,
        "models": {
            "collections": settings.llm_model,
            "borrower": settings.borrower_model,
            "evaluator": settings.evaluator_model,
            "stt": settings.stt_model,
            "tts_provider": settings.tts_provider,
        },
        "checks": {
            "database": {"status": "up" if db_ok else "down", "error": db_error},
            "redis": redis_info,
        },
    }
    return JSONResponse(status_code=200 if db_ok else 503, content=payload)


app.include_router(foundation.router, prefix="/api/v1")
app.include_router(prompts.router, prefix="/api/v1")
app.include_router(conversations.router, prefix="/api/v1")
app.include_router(evaluations.router, prefix="/api/v1")
app.include_router(experiments.router, prefix="/api/v1")
app.include_router(analytics.router, prefix="/api/v1")
app.include_router(reports_obs.router, prefix="/api/v1")
app.include_router(voice.router, prefix="/api/v1")
