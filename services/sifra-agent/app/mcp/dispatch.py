"""Per-session context delivered through LiveKit dispatch metadata.

The Express token endpoint embeds this JSON in ``RoomAgentDispatch.metadata``:
only the dispatched agent receives it (it is not room-visible), and the SIFRA
JWT inside is short-lived and scoped to one user.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from app.mcp.backend_client import validate_workout_id

_FIRST_NAME = re.compile(r"^[\w.'-]{1,40}$", re.UNICODE)


@dataclass(frozen=True)
class VoiceSessionGrant:
    user_id: str
    agent_token: str
    workout_id: str | None = None
    first_name: str | None = None

    def public_summary(self) -> dict:
        """Safe for logs: never the token."""
        return {"user_id": self.user_id, "workout_id": self.workout_id,
                "agent_token_present": bool(self.agent_token)}


def parse_dispatch_metadata(raw: str | None) -> VoiceSessionGrant | None:
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None

    user_id = str(data.get("user_id") or "").strip()
    agent_token = str(data.get("agent_token") or "").strip()
    if not user_id or not agent_token:
        return None

    workout_raw = str(data.get("workout_id") or "").strip()
    workout_id = None
    if workout_raw:
        try:
            workout_id = validate_workout_id(workout_raw)
        except Exception:  # noqa: BLE001 - untrusted metadata must never crash a job
            workout_id = None

    first_name = str(data.get("first_name") or "").strip()
    if first_name and not _FIRST_NAME.match(first_name):
        first_name = ""

    return VoiceSessionGrant(
        user_id=user_id,
        agent_token=agent_token,
        workout_id=workout_id,
        first_name=first_name or None,
    )
