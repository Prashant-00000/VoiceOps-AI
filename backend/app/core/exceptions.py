"""Domain exceptions for VoiceOps AI agent engine."""

from __future__ import annotations


class VoiceOpsError(Exception):
    """Base exception for domain errors."""


class InvalidStateTransitionError(VoiceOpsError):
    """Raised when attempting an illegal conversation state transition."""

    def __init__(self, from_state: str, to_state: str, action: str = "") -> None:
        self.from_state = from_state
        self.to_state = to_state
        self.action = action
        super().__init__(
            f"Illegal state transition: '{from_state}' -> '{to_state}' (action='{action}')."
        )


class GuardrailViolationError(VoiceOpsError):
    """Raised when a critical safety or privacy guardrail is triggered."""

    def __init__(self, rule: str, detail: str, severity: str = "critical") -> None:
        self.rule = rule
        self.detail = detail
        self.severity = severity
        super().__init__(f"Guardrail violation [{rule}] ({severity}): {detail}")


class CallWindowViolationError(VoiceOpsError):
    """Raised when a call is scheduled outside the allowed IST window."""


class LLMProviderError(VoiceOpsError):
    """Raised when the external LLM provider fails after retries."""

    def __init__(
        self,
        message: str,
        *,
        retry_count: int = 0,
        status_code: int | None = None,
        retryable: bool = False,
        error_category: str = "provider_error",
        retry_after_seconds: float | None = None,
    ):
        self.retry_count = retry_count
        self.status_code = status_code
        self.retryable = retryable
        self.error_category = error_category
        self.retry_after_seconds = retry_after_seconds
        super().__init__(message)


class StructuredOutputError(VoiceOpsError):
    """Raised when an LLM reply cannot be validated against the required schema."""
