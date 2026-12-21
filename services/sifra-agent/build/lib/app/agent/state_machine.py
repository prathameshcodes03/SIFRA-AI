"""Code-owned conversation/workout state machine. The LLM never drives it."""
from __future__ import annotations

from enum import Enum


class Stage(str, Enum):
    IDLE = "IDLE"
    GREETING = "GREETING"
    WORKOUT_SETUP = "WORKOUT_SETUP"
    WARMUP = "WARMUP"
    EXERCISE_ACTIVE = "EXERCISE_ACTIVE"
    FEEDBACK = "FEEDBACK"
    PAUSED = "PAUSED"
    COOLDOWN = "COOLDOWN"
    COMPLETED = "COMPLETED"
    HANDOFF = "HANDOFF"
    ERROR = "ERROR"
    CLOSED = "CLOSED"


TRANSITIONS: dict[Stage, set[Stage]] = {
    Stage.IDLE: {Stage.GREETING, Stage.CLOSED},
    Stage.GREETING: {Stage.WORKOUT_SETUP, Stage.IDLE, Stage.ERROR, Stage.CLOSED},
    Stage.WORKOUT_SETUP: {Stage.WARMUP, Stage.IDLE, Stage.ERROR, Stage.CLOSED},
    Stage.WARMUP: {Stage.EXERCISE_ACTIVE, Stage.PAUSED, Stage.COMPLETED, Stage.ERROR, Stage.CLOSED},
    Stage.EXERCISE_ACTIVE: {Stage.FEEDBACK, Stage.PAUSED, Stage.COOLDOWN, Stage.COMPLETED, Stage.ERROR, Stage.CLOSED},
    Stage.FEEDBACK: {Stage.EXERCISE_ACTIVE, Stage.PAUSED, Stage.COOLDOWN, Stage.COMPLETED, Stage.ERROR, Stage.CLOSED},
    Stage.PAUSED: {Stage.EXERCISE_ACTIVE, Stage.FEEDBACK, Stage.COMPLETED, Stage.ERROR, Stage.CLOSED},
    Stage.COOLDOWN: {Stage.COMPLETED, Stage.ERROR, Stage.CLOSED},
    Stage.COMPLETED: {Stage.IDLE, Stage.CLOSED},
    Stage.HANDOFF: {Stage.CLOSED},
    Stage.ERROR: {Stage.IDLE, Stage.CLOSED},
    Stage.CLOSED: set(),
}


class InvalidTransition(RuntimeError):
    pass


class WorkoutStateMachine:
    def __init__(self, stage: Stage = Stage.IDLE):
        self._stage = stage
        self._resume_stage: Stage | None = None
        self.history: list[Stage] = [stage]

    @property
    def stage(self) -> Stage:
        return self._stage

    @property
    def paused(self) -> bool:
        return self._stage is Stage.PAUSED

    def can(self, target: Stage) -> bool:
        return target in TRANSITIONS[self._stage]

    def transition(self, target: Stage) -> Stage:
        if target is self._stage:
            raise InvalidTransition(f"already in {target.value}")
        if not self.can(target):
            raise InvalidTransition(f"{self._stage.value} -> {target.value} is not allowed")
        self._stage = target
        self.history.append(target)
        return self._stage

    def pause(self) -> Stage:
        if self._stage not in (Stage.WARMUP, Stage.EXERCISE_ACTIVE, Stage.FEEDBACK):
            raise InvalidTransition(f"cannot pause from {self._stage.value}")
        self._resume_stage = self._stage
        return self.transition(Stage.PAUSED)

    def resume(self) -> Stage:
        if self._stage is not Stage.PAUSED:
            raise InvalidTransition("workout is not paused")
        target = self._resume_stage or Stage.EXERCISE_ACTIVE
        self._resume_stage = None
        return self.transition(target)

    def complete(self) -> Stage:
        return self.transition(Stage.COMPLETED)

    def cancel(self) -> Stage:
        return self.transition(Stage.CLOSED)

    def fail(self) -> Stage:
        return self.transition(Stage.ERROR)
