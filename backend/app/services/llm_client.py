"""Groq LLM client with strict structured outputs, retries, and mock-mode flag.

Verified Developer Plan pricing (Dec 22, 2026):
- openai/gpt-oss-20b:  $0.075 / 1M input, $0.30 / 1M output
- openai/gpt-oss-120b: $0.33  / 1M input, $0.71 / 1M output

Unknown models report estimated_cost_usd = None ('N/A') rather than inventing prices.
"""

from __future__ import annotations

import logging
import random
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from app.config import Settings, get_settings
from app.core.exceptions import LLMProviderError

logger = logging.getLogger("voiceops.llm")

VERIFIED_MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "openai/gpt-oss-20b": (0.075, 0.30),
    "openai/gpt-oss-120b": (0.33, 0.71),
}


def classify_llm_error(exc: Exception) -> tuple[bool, str, int | None, float | None]:
    """Classify an LLM exception into (retryable, category, status_code, retry_after_seconds)."""
    status_code = getattr(exc, "status_code", None)
    retry_after: float | None = None
    response = getattr(exc, "response", None)
    if response is not None and getattr(response, "headers", None):
        raw_ra = response.headers.get("retry-after") or response.headers.get("Retry-After")
        if raw_ra:
            try:
                retry_after = max(0.0, min(60.0, float(raw_ra)))
            except ValueError:
                retry_after = None

    err_str = str(exc).lower()
    if status_code in (401, 403) or "api key" in err_str or "unauthorized" in err_str:
        return False, "auth_error", status_code or 401, None
    if status_code == 400 or "invalid_request" in err_str or "model_not_found" in err_str:
        return False, "permanent_request_error", status_code or 400, None
    if status_code == 429 or "429" in err_str or "rate limit" in err_str:
        return True, "rate_limit", status_code or 429, retry_after
    if status_code in (500, 502, 503, 504) or any(
        tok in err_str for tok in ("timeout", "timed out", "connection", "503", "502", "504")
    ):
        return True, "transient_provider_error", status_code, retry_after
    return False, "unknown_provider_error", status_code, None


def compute_backoff_seconds(
    attempt: int,
    *,
    base: float = 0.5,
    cap: float = 16.0,
    retry_after: float | None = None,
    rng: random.Random | None = None,
) -> float:
    """Exponential backoff with full jitter, honoring Retry-After headers when present."""
    if retry_after is not None:
        return min(cap, max(0.1, retry_after))
    exp = min(cap, base * (2**attempt))
    jitter_rng = rng or random
    return round(jitter_rng.uniform(0.1, max(0.1, exp)), 3)


def estimate_llm_cost_usd(
    model_name: str, prompt_tokens: int, completion_tokens: int
) -> tuple[float | None, str]:
    """Return (estimated_cost_usd, pricing_note) using only verified pricing."""
    pricing = VERIFIED_MODEL_PRICING_PER_1M.get(model_name)
    if pricing is None:
        return None, "Pricing unavailable (N/A) — not estimated."
    in_price, out_price = pricing
    cost = (prompt_tokens / 1_000_000) * in_price + (completion_tokens / 1_000_000) * out_price
    return round(cost, 8), "Estimated from Groq Developer Plan pricing (Dec 2026)."


@dataclass
class LLMCallResult:
    """Structured result and observability telemetry for a single LLM call."""

    content: str
    request_id: str
    provider: str  # groq | mock
    model_name: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency_ms: float = 0.0
    retry_count: int = 0
    status: str = "success"
    estimated_cost_usd: float | None = None
    pricing_note: str | None = None
    error_message: str | None = None
    raw_metadata: dict[str, Any] = field(default_factory=dict)


class GroqLLMClient:
    """Real Groq SDK client with exponential backoff and strict JSON schema support."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._client = None

    def _get_client(self):
        if self._client is None:
            if not self.settings.groq_api_key.strip():
                raise LLMProviderError(
                    "GROQ_API_KEY is not configured. Enable MOCK_LLM=true for credential-free runs."
                )
            try:
                from groq import Groq
            except ImportError as exc:
                raise LLMProviderError(f"Groq SDK is not installed: {exc}") from exc
            self._client = Groq(
                api_key=self.settings.groq_api_key,
                timeout=float(self.settings.llm_timeout_seconds),
                max_retries=0,  # We manage retries explicitly to track retry_count
            )
        return self._client

    def chat_completion(
        self,
        *,
        messages: list[dict[str, str]],
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 512,
        json_schema: dict[str, Any] | None = None,
        json_object: bool = False,
        seed: int | None = None,
    ) -> LLMCallResult:
        """Execute a Groq chat completion with retry + backoff telemetry."""
        model_name = model or self.settings.llm_model
        request_id = f"req_{uuid.uuid4().hex[:16]}"
        max_retries = self.settings.max_api_retries

        kwargs: dict[str, Any] = {
            "model": model_name,
            "messages": messages,
            "temperature": temperature,
        }
        # OpenAI GPT-OSS reasoning models on Groq consume completion tokens for
        # hidden reasoning; use max_completion_tokens + reasoning_effort='low'
        # so strict JSON outputs never truncate to empty failed_generation.
        if model_name.startswith("openai/gpt-oss"):
            kwargs["max_completion_tokens"] = max(max_tokens, 1200)
            kwargs["reasoning_effort"] = "low"
        else:
            kwargs["max_tokens"] = max_tokens
        if seed is not None:
            kwargs["seed"] = seed
        if json_schema is not None:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": json_schema,
            }
        elif json_object:
            kwargs["response_format"] = {"type": "json_object"}

        client = self._get_client()
        start_total = time.perf_counter()
        last_error: Exception | None = None
        fallback_used = False

        for attempt in range(max_retries + 1):
            try:
                response = client.chat.completions.create(**kwargs)
                latency_ms = round((time.perf_counter() - start_total) * 1000, 2)
                content = response.choices[0].message.content or ""
                usage = getattr(response, "usage", None)
                prompt_tokens = getattr(usage, "prompt_tokens", 0) or 0
                completion_tokens = getattr(usage, "completion_tokens", 0) or 0
                total_tokens = getattr(usage, "total_tokens", 0) or (
                    prompt_tokens + completion_tokens
                )
                est_cost, pricing_note = estimate_llm_cost_usd(
                    model_name, prompt_tokens, completion_tokens
                )
                return LLMCallResult(
                    content=content,
                    request_id=request_id,
                    provider="groq",
                    model_name=model_name,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    total_tokens=total_tokens,
                    latency_ms=latency_ms,
                    retry_count=attempt,
                    status="success",
                    estimated_cost_usd=est_cost,
                    pricing_note=pricing_note,
                    raw_metadata={"schema_fallback": fallback_used},
                )
            except Exception as exc:
                last_error = exc
                err_str = str(exc).lower()
                # Some reasoning models on Groq (e.g. gpt-oss-*) occasionally reject
                # strict json_schema or emit a phantom tool call ('tool_use_failed').
                # Retry once with json_object mode (still Pydantic-validated on receipt).
                if (
                    json_schema is not None
                    and not fallback_used
                    and any(
                        tok in err_str
                        for tok in (
                            "json_schema",
                            "response_format",
                            "tool_use_failed",
                            "json_validate_failed",
                        )
                    )
                ):
                    logger.warning(
                        "Model %s failed strict json_schema (%s); falling back to json_object",
                        model_name,
                        "tool_use_failed" if "tool_use_failed" in err_str else "schema",
                    )
                    kwargs["response_format"] = {"type": "json_object"}
                    fallback_used = True
                    continue

                retryable, error_category, status_code, retry_after = classify_llm_error(exc)
                if attempt < max_retries and retryable:
                    sleep_s = compute_backoff_seconds(attempt, retry_after=retry_after)
                    logger.warning(
                        "Groq API %s error (attempt %d/%d, retry in %.2fs): %s",
                        error_category,
                        attempt + 1,
                        max_retries + 1,
                        sleep_s,
                        exc,
                    )
                    time.sleep(sleep_s)
                    continue
                raise LLMProviderError(
                    f"Groq API call failed ({error_category}) after {attempt + 1} "
                    f"attempt(s): {exc}",
                    retry_count=attempt,
                    status_code=status_code,
                    retryable=retryable,
                    error_category=error_category,
                    retry_after_seconds=retry_after,
                ) from exc

        raise LLMProviderError(
            f"Groq API call failed after {max_retries + 1} attempts: {last_error}",
            retry_count=max_retries,
        )
