"""The LiveKit agent that speaks as SIFRA.

Safety and workout state stay code-owned through the Stage 1 coach; the LLM
only writes the conversational wording when no guardrail fires.
"""
from __future__ import annotations

from collections.abc import AsyncIterable, AsyncIterator, Awaitable, Callable
from datetime import datetime
from zoneinfo import ZoneInfo

from livekit.agents import Agent, AgentSession, FlushSentinel, StopResponse, function_tool
from livekit.agents.llm import ChatChunk, ChatContext, ChatMessage
from livekit.agents.voice.agent import ModelSettings
from livekit.agents.voice.room_io import TextInputEvent

from app.utils.logging import get_logger, log_event
from app.voice.bridge import VoiceCoachBridge

logger = get_logger(__name__)

ControlSender = Callable[[dict], Awaitable[None]]

GENERAL_GREETING = (
    "Hi, I'm SIFRA, your fitness coach. I can help with exercise form and general fitness "
    "questions. What would you like to work on today?"
)
WORKOUT_GREETING_INSTRUCTIONS = (
    "Greet the user briefly, then call get_workout_plan to read their real workout plan. "
    "If a plan exists, name the first scheduled exercise with its sets and reps and ask if "
    "they are ready to begin. If there is no active plan, say you do not see one and offer "
    "to help design one, but explain it must be saved in the Workout Plan screen because "
    "you cannot create or modify workouts. If the tool fails, say honestly that you could "
    "not load the plan and offer to retry. Never invent a plan, exercise or numbers."
)
EMPTY_RESPONSE_FALLBACK = "I'm sorry, I didn't catch that. Could you say it again?"


def greeting_action(workout_tools_available: bool) -> dict:
    """What the agent should do when a session starts.

    With MCP workout tools it asks the model for a grounded greeting; without
    them it speaks a fixed, honest line that makes no plan claims.
    """
    if workout_tools_available:
        return {"mode": "generate", "instructions": WORKOUT_GREETING_INSTRUCTIONS}
    return {"mode": "say", "text": GENERAL_GREETING}


def current_time_payload(timezone_name: str, now: datetime | None = None) -> dict:
    """Trusted runtime time; never the model's training-time guess."""
    try:
        zone = ZoneInfo(timezone_name)
    except Exception:  # noqa: BLE001 - unknown zone falls back honestly
        zone = ZoneInfo("Asia/Kolkata")
        timezone_name = "Asia/Kolkata"
    moment = now.astimezone(zone) if now is not None else datetime.now(zone)
    return {
        "iso": moment.isoformat(timespec="seconds"),
        "date": moment.strftime("%Y-%m-%d"),
        "time": moment.strftime("%H:%M"),
        "day": moment.strftime("%A"),
        "timezone": timezone_name,
        "utc_offset": moment.strftime("%z"),
    }


async def _guard_empty_response(
    chunks: AsyncIterable[ChatChunk | str | FlushSentinel],
) -> AsyncIterator[ChatChunk | str | FlushSentinel]:
    """Pass the model stream through, but never leave the user in silence.

    The free Vaaya model is a reasoning model; a small token budget can be
    consumed entirely by reasoning, producing no spoken content.
    """
    saw_payload = False
    async for chunk in chunks:
        if isinstance(chunk, str):
            saw_payload = saw_payload or bool(chunk.strip())
        else:
            delta = getattr(chunk, "delta", None)
            if delta is not None:
                if getattr(delta, "content", None):
                    saw_payload = True
                if getattr(delta, "tool_calls", None):
                    saw_payload = True
        yield chunk
    if not saw_payload:
        yield EMPTY_RESPONSE_FALLBACK


def make_text_input_handler(bridge: VoiceCoachBridge):
    """Guardrail-aware text input (debugging and text-only clients).

    LiveKit's default handler goes straight to the LLM, so we reuse the same
    Stage 1 safety/policy pass as spoken turns before any model runs.
    """

    async def handle_text_input(session: AgentSession, event: TextInputEvent) -> None:
        outcome = bridge.handle_user_text(event.text)
        await session.interrupt()
        if outcome.speak_verbatim:
            session.say(outcome.reply.text)
        else:
            session.generate_reply(user_input=event.text, instructions=outcome.context_note)

    return handle_text_input


class SifraCoachAgent(Agent):
    def __init__(self, bridge: VoiceCoachBridge, control_sender: ControlSender | None = None,
                 workout_tools_available: bool = False):
        super().__init__(instructions=bridge.instructions())
        self.bridge = bridge
        self.control_sender = control_sender
        self.workout_tools_available = workout_tools_available

    async def _notify_control(self, action: str, reason: str = "") -> bool:
        """Tell the workout screen to pause/resume/end. Never raises."""
        if self.control_sender is None:
            return False
        try:
            await self.control_sender(
                {"type": "workout_control", "action": action, "reason": reason}
            )
            return True
        except Exception as exc:  # noqa: BLE001 - voice must continue if the UI is gone
            log_event(logger, "workout_control_failed", action=action,
                      error_type=type(exc).__name__)
            return False

    async def on_enter(self) -> None:
        action = greeting_action(self.workout_tools_available)
        if action["mode"] == "generate":
            self.session.generate_reply(instructions=action["instructions"])
        else:
            self.session.say(action["text"])

    async def on_user_turn_completed(self, turn_ctx: ChatContext, new_message: ChatMessage) -> None:
        text = new_message.text_content
        if not text or not text.strip():
            return
        outcome = self.bridge.handle_user_text(text)
        if outcome.reply.safety.action in ("pause", "stop"):
            # The spoken guardrail and the workout screen act together.
            await self._notify_control("pause", outcome.reply.safety.category)
        if outcome.speak_verbatim:
            # Deterministic safety/policy answer: speak it and skip the LLM.
            self.session.say(outcome.reply.text, add_to_chat_ctx=True)
            raise StopResponse()
        turn_ctx.add_message(role="system", content=outcome.context_note)

    async def on_exit(self) -> None:
        self.bridge.close()

    async def llm_node(self, chat_ctx: ChatContext, tools: list,
                       model_settings: ModelSettings):
        async for chunk in _guard_empty_response(
            Agent.default.llm_node(self, chat_ctx, tools, model_settings)
        ):
            yield chunk

    @function_tool
    async def get_coach_state(self) -> dict:
        """Return the local coach stage and any verified session facts."""
        return self.bridge.status()

    @function_tool
    async def get_current_time(self) -> dict:
        """Return the trusted current date and time in the user's timezone."""
        return current_time_payload(self.bridge.settings.user_timezone)

    @function_tool
    async def pause_workout(self, reason: str = "") -> dict:
        """Pause the workout when the user asks to pause or take a break."""
        result = self.bridge.pause_workout(reason)
        notified = await self._notify_control("pause", reason)
        return {**result, "frontend_notified": notified}

    @function_tool
    async def resume_workout(self) -> dict:
        """Resume the workout only after the user explicitly asks to continue."""
        result = self.bridge.resume_workout()
        notified = await self._notify_control("resume", "user requested resume")
        return {**result, "frontend_notified": notified}

    @function_tool
    async def end_workout(self, confirm: bool = False) -> dict:
        """End the workout; set confirm only when the user clearly asked to end it."""
        result = self.bridge.end_workout(confirm)
        if not confirm:
            return result
        notified = await self._notify_control("end", "user confirmed")
        return {**result, "frontend_notified": notified}
