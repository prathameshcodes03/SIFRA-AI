"""Coach orchestrator: state machine + safety + policy over mock providers."""
from __future__ import annotations

from dataclasses import dataclass

from app.agent.response_policy import ResponsePolicy
from app.agent.session_context import SessionContext
from app.agent.state_machine import InvalidTransition, Stage, WorkoutStateMachine
from app.config.settings import Settings
from app.providers.factory import build_llm, build_stt, build_tts
from app.safety.fitness_safety import SafetyDecision, assess
from app.utils.logging import get_logger, log_event

logger = get_logger(__name__)

EXERCISE_INFO = {
    "squat": "Stand with feet shoulder-width apart, keep your chest up, sit your hips back and down until your thighs are near parallel, then drive up through your heels.",
    "pushup": "Start in a plank with hands under your shoulders, lower your chest by bending the elbows, keep your body in one straight line, then press back up.",
}


@dataclass
class CoachReply:
    text: str
    stage: str
    safety: SafetyDecision
    violations: list[str]


class CoachSession:
    def __init__(self, context: SessionContext, settings: Settings | None = None):
        self.context = context
        self.settings = settings or Settings()
        self.machine = WorkoutStateMachine(Stage(context.stage))
        self.policy = ResponsePolicy()
        self.llm = build_llm(self.settings)
        self.stt = build_stt(self.settings)
        self.tts = build_tts(self.settings)

    # ---- workout lifecycle (code-owned) ----
    def start_workout(self) -> Stage:
        if self.machine.stage is Stage.IDLE:
            self.machine.transition(Stage.GREETING)
            self.machine.transition(Stage.WORKOUT_SETUP)
        self._sync()
        return self.machine.stage

    def begin_exercise(self) -> Stage:
        if self.machine.stage is Stage.WORKOUT_SETUP:
            self.machine.transition(Stage.WARMUP)
            self.machine.transition(Stage.EXERCISE_ACTIVE)
        self._sync()
        return self.machine.stage

    def pause(self) -> Stage:
        self.machine.pause()
        self._sync()
        return self.machine.stage

    def resume(self) -> Stage:
        self.machine.resume()
        self._sync()
        return self.machine.stage

    def end_workout(self) -> Stage:
        stage = self.machine.stage
        if stage in (Stage.EXERCISE_ACTIVE, Stage.FEEDBACK, Stage.PAUSED):
            self.machine.transition(Stage.COOLDOWN)
        self.machine.transition(Stage.COMPLETED)
        self._sync()
        return self.machine.stage

    def close(self) -> Stage:
        self.machine.transition(Stage.CLOSED)
        self._sync()
        return self.machine.stage

    def _sync(self) -> None:
        self.context.stage = self.machine.stage.value

    # ---- conversation ----
    def handle_user_text(self, text: str) -> CoachReply:
        self.context.add_turn(text)
        decision = assess(text)
        reply = self._respond(text, decision)
        reviewed = self.policy.review(reply, self.context, decision)
        log_event(logger, "coach_reply", stage=self.machine.stage.value,
                  safety=decision.category, violations=reviewed.violations)
        return CoachReply(reviewed.text, self.machine.stage.value, decision, reviewed.violations)

    def _respond(self, text: str, decision: SafetyDecision) -> str:
        if decision.action == "stop":
            if self.machine.stage in (Stage.EXERCISE_ACTIVE, Stage.FEEDBACK):
                self.machine.transition(Stage.PAUSED) if decision.category == "pause_command" else self.machine.transition(Stage.ERROR)
                self._sync()
            return decision.message
        if decision.action == "pause":
            if self.machine.stage in (Stage.WARMUP, Stage.EXERCISE_ACTIVE, Stage.FEEDBACK):
                self.machine.pause()
                self._sync()
            return decision.message
        if decision.action == "medical":
            return decision.message
        low = text.lower()
        for ex, info in EXERCISE_INFO.items():
            if ex in low and ("how" in low or "explain" in low or "form" in low):
                return info
        if "how many reps" in low or "rep count" in low:
            if self.context.rep_count is None:
                return "I can't access your current repetition count right now."
            return f"You've completed {self.context.rep_count} repetitions so far."
        if "tired" in low or "motivat" in low:
            return "Take a short break if you need one. Steady, controlled reps beat rushing - I'm right here with you."
        if self.machine.stage is Stage.IDLE:
            self.machine.transition(Stage.GREETING)
            self.machine.transition(Stage.WORKOUT_SETUP)
            self._sync()
            return "Hi, I'm SIFRA. Ready for a workout? Tell me which exercise you'd like - squat or push-up - and I'll guide you."
        return "I'm listening. Ask me about your reps, your form, or how to perform an exercise."

    def health(self) -> dict:
        from app.providers.factory import providers_available
        return {"stage": self.machine.stage.value,
                "providers": providers_available(self.settings),
                "settings": self.settings.public_summary()}
