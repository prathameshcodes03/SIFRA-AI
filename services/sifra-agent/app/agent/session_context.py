"""Per-session context. Authoritative workout facts will come from the Express API."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

_ALLOWED = {"workout_id", "exercise", "stage", "rep_count", "duration_s",
            "latest_assessment", "workout_plan", "last_interaction"}


@dataclass
class SessionContext:
    session_id: str
    user_id: str | None = None
    workout_id: str | None = None
    exercise: str | None = None
    stage: str = "IDLE"
    rep_count: int | None = None
    duration_s: float | None = None
    latest_assessment: dict | None = None
    workout_plan: list | None = None
    last_interaction: str | None = None
    conversation: list[str] = field(default_factory=list)

    def update(self, **fields) -> None:
        unknown = set(fields) - _ALLOWED
        if unknown:
            raise ValueError(f"unknown context fields: {sorted(unknown)}")
        for k, v in fields.items():
            setattr(self, k, v)

    def add_turn(self, text: str, limit: int = 20) -> None:
        self.conversation.append(text)
        del self.conversation[:-limit]

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "SessionContext":
        return cls(**d)

    def reset(self) -> None:
        keep = (self.session_id, self.user_id)
        self.__init__(session_id=keep[0], user_id=keep[1])  # type: ignore[misc]
