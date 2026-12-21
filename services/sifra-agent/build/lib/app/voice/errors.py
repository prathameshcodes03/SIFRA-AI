"""Actionable classification of voice-provider failures.

Provider exceptions can carry response bodies and request metadata. This
module deliberately returns only our own short messages (never a raw body or
credential), so callers can log them safely.
"""
from __future__ import annotations

from dataclasses import dataclass

_CREDIT_MARKERS = (
    "credits_required",
    "insufficient_quota",
    "out of credit",
    "no credits",
    "credit balance",
    "quota exceeded",
)


@dataclass(frozen=True)
class ProviderErrorInfo:
    code: str
    retryable: bool
    message: str
    retry_after_s: float | None = None


def _status_code(exc: BaseException) -> int | None:
    for attr in ("status_code", "status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
    return None


def _retry_after(exc: BaseException) -> float | None:
    headers = getattr(exc, "headers", None)
    value = None
    if headers is not None and hasattr(headers, "get"):
        value = headers.get("retry-after") or headers.get("Retry-After")
    body = getattr(exc, "body", None)
    if value is None and isinstance(body, dict):
        value = body.get("retry_after_seconds") or body.get("retry_after")
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def classify_provider_error(exc: BaseException) -> ProviderErrorInfo:
    """Map a provider exception to a stable code and an actionable message."""
    status = _status_code(exc)
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        body_text = " ".join(str(value) for value in body.values())
    else:
        body_text = str(body or "")
    text = f"{exc} {body_text}".lower()

    if status == 401 or "invalid_token" in text or "invalid api key" in text or "unauthorized" in text:
        return ProviderErrorInfo(
            code="invalid_api_key",
            retryable=False,
            message=(
                "Vaaya rejected the API key. Set VAAYA_API_KEY in "
                "services/sifra-agent/.env and restart the worker."
            ),
        )
    if status == 402 or any(marker in text for marker in _CREDIT_MARKERS):
        return ProviderErrorInfo(
            code="credits_exhausted",
            retryable=False,
            message=(
                "The Vaaya free allowance or balance is exhausted. No paid fallback will be "
                "used; check your Vaaya usage, wait for the daily reset, or switch "
                "TTS_PROVIDER to elevenlabs."
            ),
        )
    if status == 429 or "rate limit" in text or "too many requests" in text:
        return ProviderErrorInfo(
            code="rate_limited",
            retryable=True,
            message=(
                "Vaaya's free-tier rate limit was hit. Wait for the Retry-After window and "
                "try again; free daily limits reset on Vaaya's schedule."
            ),
            retry_after_s=_retry_after(exc),
        )
    if "timeout" in type(exc).__name__.lower() or "timed out" in text:
        return ProviderErrorInfo(
            code="timeout",
            retryable=True,
            message="The voice provider timed out. Check the network connection and try again.",
        )
    if (status is not None and status >= 500) or "unavailable" in text or "connection" in text:
        return ProviderErrorInfo(
            code="provider_unavailable",
            retryable=True,
            message="The voice provider is unavailable right now. Try again shortly.",
        )
    return ProviderErrorInfo(
        code="provider_error",
        retryable=False,
        message="The voice provider failed. Please try again.",
    )
