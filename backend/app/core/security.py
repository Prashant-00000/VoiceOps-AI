"""Security hardening: API key auth, Redis rate limiting, dedup, & audio magic-byte validation."""

from __future__ import annotations

import hmac
import logging
import time
from collections import defaultdict, deque
from typing import Any

from fastapi import Header, HTTPException, Request

from app.config import get_settings

logger = logging.getLogger("voiceops.security")

# In-memory fallback buckets used ONLY if Redis is unavailable (clearly tracked)
_LOCAL_RATE_BUCKETS: dict[str, deque[float]] = defaultdict(deque)
_LOCAL_DEDUP_KEYS: dict[str, float] = {}


def _get_redis_client():
    try:
        import redis

        settings = get_settings()
        client = redis.from_url(
            settings.redis_url,
            socket_connect_timeout=0.5,
            socket_timeout=0.5,
        )
        client.ping()
        return client
    except Exception:
        return None


def validate_audio_magic_bytes(content: bytes, ext: str) -> tuple[bool, str]:
    """Validate actual binary header signatures rather than trusting file extensions."""
    if len(content) < 4:
        return False, "Audio payload too small to contain a valid header."

    head = content[:16]
    # Reject obvious non-audio scripts/executables/HTML immediately
    if head.startswith((b"MZ", b"\x7fELF", b"#!/", b"<html", b"<!DO", b"<?xml", b"<?php")):
        return False, "File content signature does not match an audio format."

    if ext == ".wav":
        if head[:4] == b"RIFF" and content[8:12] == b"WAVE":
            return True, "wav"
        return False, "Invalid WAV header (expected RIFF/WAVE)."
    if ext == ".flac":
        if head[:4] == b"fLaC":
            return True, "flac"
        return False, "Invalid FLAC header (expected fLaC)."
    if ext == ".ogg":
        if head[:4] == b"OggS":
            return True, "ogg"
        return False, "Invalid Ogg header (expected OggS)."
    if ext == ".webm":
        if head[:4] == b"\x1a\x45\xdf\xa3":
            return True, "webm"
        return False, "Invalid WebM header (expected EBML magic bytes)."
    if ext in (".mp3", ".mpeg", ".mpga"):
        if head[:3] == b"ID3" or (head[0] == 0xFF and (head[1] & 0xE0) == 0xE0):
            return True, "mp3"
        return False, "Invalid MP3/MPEG header (expected ID3 or MPEG sync word)."
    if ext in (".mp4", ".m4a"):
        if len(content) >= 12 and content[4:8] == b"ftyp":
            return True, "mp4"
        return False, "Invalid MP4/M4A header (expected ftyp box)."
    return False, f"No binary signature validator registered for '{ext}'."


def atomic_dedup_acquire(key: str, *, ttl_seconds: int = 3600) -> bool:
    """Atomically claim a dedup key via Redis SET NX EX (with bounded local fallback).

    Returns True if newly acquired, False if duplicate.
    """
    client = _get_redis_client()
    if client is not None:
        try:
            ok = client.set(f"voiceops:dedup:{key}", "1", nx=True, ex=ttl_seconds)
            return bool(ok)
        except Exception as exc:
            logger.warning("Redis dedup fallback engaged: %s", exc)

    now = time.time()
    # Prune expired local keys lazily
    expired = [k for k, exp in _LOCAL_DEDUP_KEYS.items() if exp <= now]
    for k in expired:
        _LOCAL_DEDUP_KEYS.pop(k, None)
    if key in _LOCAL_DEDUP_KEYS:
        return False
    _LOCAL_DEDUP_KEYS[key] = now + ttl_seconds
    return True


def check_rate_limit(
    bucket_key: str, *, max_requests: int, window_seconds: int = 60
) -> tuple[bool, str]:
    """Check distributed Redis rate limit (with explicit local fallback)."""
    client = _get_redis_client()
    if client is not None:
        try:
            rk = f"voiceops:rl:{bucket_key}:{int(time.time() // window_seconds)}"
            count = client.incr(rk)
            if count == 1:
                client.expire(rk, window_seconds + 2)
            return count <= max_requests, "redis"
        except Exception as exc:
            logger.warning("Redis rate limiter fallback engaged: %s", exc)

    now = time.time()
    dq = _LOCAL_RATE_BUCKETS[bucket_key]
    cutoff = now - window_seconds
    while dq and dq[0] <= cutoff:
        dq.popleft()
    if len(dq) >= max_requests:
        return False, "local_fallback"
    dq.append(now)
    return True, "local_fallback"


def enforce_rate_limit(
    request: Request,
    *,
    scope: str = "general",
    max_requests: int = 120,
    window_seconds: int = 60,
) -> None:
    """FastAPI helper raising HTTP 429 when rate limit is exceeded."""
    client_ip = request.client.host if request.client else "unknown"
    allowed, _backend = check_rate_limit(
        f"{scope}:{client_ip}", max_requests=max_requests, window_seconds=window_seconds
    )
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded for '{scope}' ({max_requests}/{window_seconds}s).",
        )


def is_api_key_authorized(provided_key: str | None) -> bool:
    """Constant-time check against API_ACCESS_KEY (if configured)."""
    configured = get_settings().api_access_key.strip()
    if not configured:
        return True
    if not provided_key:
        return False
    return hmac.compare_digest(configured, provided_key.strip())


def require_api_key(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> None:
    """Protect write/expensive endpoints when API_ACCESS_KEY is set (or in production)."""
    settings = get_settings()
    if not settings.api_access_key.strip():
        if settings.app_env.lower() == "production":
            raise HTTPException(
                status_code=503,
                detail="API_ACCESS_KEY must be configured in production mode.",
            )
        return
    if not is_api_key_authorized(x_api_key):
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key header.")


def require_admin_access(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> bool:
    """Return True if caller is authorized for hidden borrower/holdout admin fields."""
    settings = get_settings()
    if not settings.api_access_key.strip():
        # In local development without an API key, explicitly restrict hidden/holdout in prod
        return settings.app_env.lower() != "production"
    return is_api_key_authorized(x_api_key)


def security_headers_dict() -> dict[str, str]:
    return {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Permissions-Policy": "camera=(), geolocation=(), microphone=(self)",
    }


def make_error_payload(
    detail: str, *, code: str = "error", request_id: str | None = None
) -> dict[str, Any]:
    return {
        "error": code,
        "detail": detail,
        "request_id": request_id,
    }
