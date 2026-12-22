"""Celery application configured with Redis as message broker and result backend.

Key reliability settings:
- task_acks_late=True:             re-queue if a worker crashes mid-task.
- task_reject_on_worker_lost=True: do not silently drop tasks on SIGKILL/OOM.
- worker_prefetch_multiplier=1:    fair distribution across concurrent workers.
- Configurable concurrency:        driven by Settings.max_concurrent_calls.
"""

from __future__ import annotations

from typing import Any

from celery import Celery

from app.config import get_settings

settings = get_settings()

celery_app = Celery(
    "voiceops_ai",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    worker_concurrency=settings.max_concurrent_calls,
    broker_connection_retry_on_startup=False,
    task_track_started=True,
    result_expires=86400,
)


def check_redis_health(redis_url: str | None = None, timeout: float = 1.5) -> dict[str, Any]:
    """Check Redis broker connectivity honestly."""
    url = redis_url or get_settings().redis_url
    try:
        import redis

        client = redis.from_url(url, socket_connect_timeout=timeout, socket_timeout=timeout)
        pong = client.ping()
        return {"status": "up" if pong else "down", "url": url, "error": None}
    except Exception as exc:
        return {"status": "down", "url": url, "error": str(exc)}


_WORKER_HEALTH_CACHE: dict[str, Any] = {"ts": 0.0, "value": None}


def inspect_worker_health(timeout: float = 0.75) -> dict[str, Any]:
    """Report Redis connectivity and live Celery worker ping status without blocking."""
    import time

    now = time.monotonic()
    cached = _WORKER_HEALTH_CACHE["value"]
    if cached is not None and (now - float(_WORKER_HEALTH_CACHE["ts"])) < 5.0:
        return cached

    redis_status = check_redis_health(timeout=min(timeout, 1.0))
    if redis_status["status"] != "up":
        result = {
            "redis": redis_status,
            "workers": {
                "status": "unavailable",
                "count": 0,
                "active_nodes": [],
                "error": "Redis broker is unreachable; Celery workers cannot be inspected.",
            },
            "distributed_ready": False,
        }
        _WORKER_HEALTH_CACHE.update({"ts": now, "value": result})
        return result

    # Fast check: inspect active Celery reply/pidbox subscribers via Redis PUBSUB NUMSUB
    # (never hangs like control.inspect().ping() when zero workers are listening).
    try:
        import redis

        client = redis.from_url(
            get_settings().redis_url, socket_connect_timeout=0.5, socket_timeout=0.5
        )
        # Active Celery workers subscribe to broadcast pidbox channels on Redis
        channels = client.pubsub_channels(pattern="*pidbox*")
        active_nodes = [
            ch.decode("utf-8", errors="ignore") if isinstance(ch, bytes) else str(ch)
            for ch in channels
        ]
        result = {
            "redis": redis_status,
            "workers": {
                "status": "present" if active_nodes else "no_workers",
                "count": len(active_nodes),
                "active_nodes": active_nodes,
                "check_method": "redis_pidbox_presence",
                "limitation": (
                    "Detects worker subscription presence via Redis pidbox channels; "
                    "does not guarantee task-loop responsiveness under saturation."
                ),
                "error": (
                    None
                    if active_nodes
                    else "Redis is up, but no Celery worker is subscribed to pidbox channels."
                ),
            },
            "distributed_ready": len(active_nodes) > 0,
        }
    except Exception as exc:
        result = {
            "redis": redis_status,
            "workers": {
                "status": "error",
                "count": 0,
                "active_nodes": [],
                "error": str(exc),
            },
            "distributed_ready": False,
        }
    _WORKER_HEALTH_CACHE.update({"ts": now, "value": result})
    return result
