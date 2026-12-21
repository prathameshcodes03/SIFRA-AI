"""Glue between the Stage 1 coach orchestration and the LiveKit voice session.

The voice LLM owns wording, but the Stage 1 state machine, deterministic safety
rules and response policy stay authoritative. A turn is spoken verbatim when
safety or the policy flags it; otherwise the LLM answers with grounded facts.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.agent.coach import CoachReply, CoachSession
from app.agent.instructions import build_instructions
from app.agent.session_context import SessionContext
from app.agent.state_machine import InvalidTransition
from app.config.settings import Settings
from app.safety.fitness_safety import SafetyDecision, assess
from app.utils.logging import get_logger, log_event

logger = get_logger(__name__)

_DETERMINISTIC_ACTIONS = {"stop", "pause", "medical"}


@dataclass(frozen=True)
class GuardrailOutcome:
    """What the voice agent should do with one user turn."""

    reply: CoachReply
    speak_verbatim: bool
    context_note: str


class VoiceCoachBridge:
    """Owns one Stage 1 coach session for the lifetime of a LiveKit job."""

    def __init__(self, session_id: str, settings: Settings | None = None,
                 context: SessionContext | None = None):
        self.settings = settings or Settings()
        self.context = context or SessionContext(session_id=session_id)
        # The LiveKit session owns the streaming STT/LLM/TTS. The Stage 1
        # coach is reused for orchestration only, so its text providers are
        # never called; mocks avoid requiring credentials for unused objects.
        orchestration_settings = self.settings.model_copy(update={
            "stt_provider": "mock", "llm_provider": "mock", "tts_provider": "mock",
        })
        self.coach = CoachSession(self.context, orchestration_settings)

    # ---- prompt ----
    def instructions(self) -> str:
        return (
            build_instructions(self.context)
            + " This is a live spoken conversation, so keep every reply to one to three short"
            " sentences and never read out internal stage names or state values."
            " Repetition counts, form assessments and workout plans are only available when a"
            " tool returns them; never guess them."
            " You can discuss workout plans, but you cannot create, modify or save workouts;"
            " direct the user to the Workout Plan screen for that."
            " When the user says they finished, call get_workout_status for the linked workout."
            " Congratulate only if the stored workout is completed; use the stored sets and"
            " repetitions, never the planned target as if it were completed. If it is not"
            " complete, say honestly what remains. Never claim something was saved without a"
            " successful tool result. Mention a completed workout once; do not repeat the"
            " congratulations on later turns."
            " Do not repeat your opening greeting on later turns."
            " Use session or tool facts for motivation: never invent reps, sets, remaining"
            " reps, form scores or what you saw. Only mention remaining reps when a tool"
            " provides them. Keep corrections short and only when a form issue was actually"
            " reported."
        )

    # ---- conversation guardrails ----
    def handle_user_text(self, text: str) -> GuardrailOutcome:
        try:
            reply = self.coach.handle_user_text(text)
        except InvalidTransition as exc:  # safety must still answer on a state error
            decision = assess(text)
            log_event(logger, "coach_transition_failed", stage=self.context.stage,
                      error_type=type(exc).__name__)
            reply = CoachReply(
                text=decision.message or "I'm here. Could you say that again?",
                stage=self.context.stage,
                safety=decision,
                violations=["state_transition_failed"],
            )
        speak_verbatim = (
            reply.safety.action in _DETERMINISTIC_ACTIONS or reply.safety.priority >= 60
            or bool(reply.violations)
        )
        log_event(logger, "voice_turn", stage=reply.stage, safety=reply.safety.category,
                  deterministic=speak_verbatim, violations=reply.violations)
        return GuardrailOutcome(
            reply=reply,
            speak_verbatim=speak_verbatim,
            context_note=self._context_note(reply.safety),
        )

    def _context_note(self, safety: SafetyDecision) -> str:
        facts = [f"workout stage={self.context.stage}"]
        if self.context.exercise:
            facts.append(f"exercise={self.context.exercise}")
        if self.context.rep_count is not None:
            facts.append(f"verified reps={self.context.rep_count}")
        else:
            facts.append("rep count=unavailable")
        note = (
            "Live session facts: " + ", ".join(facts) + ". Use only these facts; never invent"
            " repetition counts, calories, scores or form findings. One question at most."
        )
        if safety.category != "none":
            note += f" Safety category detected: {safety.category}."
        return note

    # ---- code-owned workout controls (also exposed as agent tools) ----
    def status(self) -> dict:
        return {
            "ok": True,
            "stage": self.context.stage,
            "exercise": self.context.exercise,
            "rep_count": self.context.rep_count,
            "rep_count_verified": self.context.rep_count is not None,
            "duration_s": self.context.duration_s,
        }

    def pause_workout(self, reason: str = "") -> dict:
        if self.coach.machine.paused:
            return {"ok": True, "stage": self.context.stage, "note": "already paused"}
        try:
            stage = self.coach.pause()
        except InvalidTransition:
            return {"ok": False, "stage": self.context.stage,
                    "error": "the workout cannot be paused in its current stage"}
        log_event(logger, "voice_pause", reason=reason, stage=stage.value)
        return {"ok": True, "stage": stage.value}

    def resume_workout(self) -> dict:
        if not self.coach.machine.paused:
            return {"ok": False, "stage": self.context.stage, "error": "the workout is not paused"}
        try:
            stage = self.coach.resume()
        except InvalidTransition:
            return {"ok": False, "stage": self.context.stage, "error": "resume is not possible"}
        log_event(logger, "voice_resume", stage=stage.value)
        return {"ok": True, "stage": stage.value}

    def end_workout(self, confirm: bool = False) -> dict:
        if not confirm:
            return {"ok": False, "stage": self.context.stage,
                    "error": "ending the workout needs explicit user confirmation"}
        try:
            stage = self.coach.end_workout()
        except InvalidTransition:
            return {"ok": False, "stage": self.context.stage,
                    "error": "there is no active workout to end"}
        log_event(logger, "voice_end", stage=stage.value)
        return {"ok": True, "stage": stage.value}

    def close(self) -> None:
        try:
            self.coach.close()
        except InvalidTransition:
            pass
