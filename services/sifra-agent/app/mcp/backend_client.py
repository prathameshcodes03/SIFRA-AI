"""Minimal authenticated client for the SIFRA Express backend.

Only fixed ``/api/...`` paths are allowed, the agent token is sent as a Bearer
header, and every failure is turned into a short sanitized message. The token
is never logged or embedded in an error.
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import Any

import aiohttp

_WORKOUT_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class BackendToolError(RuntimeError):
    def __init__(self, message: str, code: str = "backend_unavailable"):
        super().__init__(message)
        self.message = message
        self.code = code


def validate_workout_id(value: str) -> str:
    text = str(value or "").strip()
    if not _WORKOUT_ID.match(text):
        raise BackendToolError("Invalid workout id.", "invalid_argument")
    return text


@dataclass(frozen=True)
class BackendClient:
    base_url: str
    token: str
    timeout_s: float = 8.0

    def __post_init__(self) -> None:
        url = (self.base_url or "").strip()
        if not (url.startswith("http://") or url.startswith("https://")):
            raise BackendToolError("The SIFRA backend URL is not configured.", "configuration")

    async def get_json(self, path: str, params: dict[str, Any] | None = None) -> dict:
        if not path.startswith("/api/") or "://" in path or ".." in path:
            raise BackendToolError("Invalid backend path.", "invalid_argument")
        if not self.token:
            raise BackendToolError(
                "No voice-session token is available. Start the voice coach from the SIFRA app.",
                "unauthenticated",
            )

        url = f"{self.base_url.rstrip('/')}{path}"
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}
        timeout = aiohttp.ClientTimeout(total=self.timeout_s)

        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(url, headers=headers, params=params) as response:
                    status = response.status
                    try:
                        body = await response.json(content_type=None)
                    except Exception:  # noqa: BLE001 - malformed upstream body
                        body = None
        except asyncio.TimeoutError:
            raise BackendToolError("The SIFRA backend timed out.", "timeout") from None
        except aiohttp.ClientError:
            raise BackendToolError("The SIFRA backend is unavailable.", "backend_unavailable") from None

        if status == 401:
            raise BackendToolError(
                "The voice session is not authenticated. Restart the voice coach from the app.",
                "unauthenticated",
            )
        if status == 403:
            raise BackendToolError("This workout belongs to another user.", "forbidden")
        if status == 404:
            raise BackendToolError("The requested workout was not found.", "not_found")
        if status == 429:
            raise BackendToolError("The SIFRA backend is rate limiting requests. Try again shortly.", "rate_limited")
        if status >= 500:
            raise BackendToolError("The SIFRA backend is temporarily unavailable.", "backend_unavailable")
        if status != 200:
            raise BackendToolError("The SIFRA backend rejected the request.", "backend_error")
        if not isinstance(body, dict):
            raise BackendToolError("The SIFRA backend returned an invalid response.", "invalid_response")
        return body
