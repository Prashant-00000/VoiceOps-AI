"""Structured JSON logging with secret and sensitive-data redaction."""

from __future__ import annotations

import json
import logging
import re
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

# Request/job correlation context variables
ctx_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
ctx_conversation_id: ContextVar[str | None] = ContextVar("conversation_id", default=None)
ctx_experiment_id: ContextVar[str | None] = ContextVar("experiment_id", default=None)
ctx_worker_id: ContextVar[str | None] = ContextVar("worker_id", default=None)

_SECRET_PATTERNS = [
    (re.compile(r"gsk_[A-Za-z0-9]{16,}"), "[REDACTED_GROQ_KEY]"),
    (
        re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)\S+"),
        r"\1[REDACTED]",
    ),
    (
        re.compile(r"(?i)(api[_-]?key|secret|password)\s*[:=]\s*\S+"),
        r"\1=[REDACTED]",
    ),
    (re.compile(r"(?i)\b(birth[_\s-]?year)\s*[:=]\s*(19|20)\d{2}\b"), r"\1=[REDACTED]"),
]


def redact_sensitive(text: str) -> str:
    """Scrub API keys, bearer tokens, passwords, and birth-year fields from log strings."""
    cleaned = text
    for pat, repl in _SECRET_PATTERNS:
        cleaned = pat.sub(repl, cleaned)
    return cleaned


class StructuredJSONFormatter(logging.Formatter):
    """Emit single-line JSON log records safe for log aggregators."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": redact_sensitive(record.getMessage()),
            "request_id": ctx_request_id.get(),
            "conversation_id": ctx_conversation_id.get(),
            "experiment_id": ctx_experiment_id.get(),
            "worker_id": ctx_worker_id.get(),
        }
        if record.exc_info:
            payload["exception"] = redact_sensitive(self.formatException(record.exc_info))
        return json.dumps({k: v for k, v in payload.items() if v is not None}, ensure_ascii=False)
