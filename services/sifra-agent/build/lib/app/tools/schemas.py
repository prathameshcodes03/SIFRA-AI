"""Typed tool contracts for the future Express/MCP bridge (Stage 2)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field


class GetWorkoutSessionIn(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)


class GetExerciseInformationIn(BaseModel):
    exercise: Literal["squat", "pushup"]


class PauseWorkoutIn(BaseModel):
    reason: str = Field(default="", max_length=200)


class EndWorkoutIn(BaseModel):
    confirm: bool = False


class ToolResult(BaseModel):
    ok: bool
    data: dict | None = None
    error: str | None = None


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    permission: str = "read"
    timeout_s: float = 5.0
    tags: tuple[str, ...] = field(default_factory=tuple)
