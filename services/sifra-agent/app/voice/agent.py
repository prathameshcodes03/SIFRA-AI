"""The LiveKit agent that speaks as SIFRA.

Safety and workout state stay code-owned through the Stage 1 coach; the LLM
only writes the conversational wording when no guardrail fires.
"""
from __future__ import annotations

import re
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

EMPTY_RESPONSE_FALLBACK = "I'm sorry, I didn't catch that. Could you say it again?"

_NAME_PATTERN = re.compile(r"^[^\W\d_][\w.'-]{0,39}$", re.UNICODE)


def safe_first_name(value: str | None) -> str | None:
    """Only a short, single-token name reaches the prompt."""
    text = str(value or "").strip()
    return text if text and _NAME_PATTERN.match(text) else None


def _planned_workout(plan: dict | None) -> dict | None:
    if not isinstance(plan, dict):
        return None
    active = plan.get("active")
    if isinstance(active, list) and active and isinstance(active[0], dict):
        return active[0]
    return None


def _workout_in_progress(current: dict | None, status: dict | None) -> dict | None:
    for payload in (current, status):
        if not isinstance(payload, dict):
            continue
        workout = payload.get("workout")
        if isinstance(workout, dict) and workout.get("completed") is False:
            return workout
    return None


def build_greeting(
    first_name: str | None = None,
    *,
    plan: dict | None = None,
    current: dict | None = None,
    status: dict | None = None,
    plan_error: str | None = None,
    context_available: bool = False,
) -> str:
    """Deterministic, grounded opening line.

    No workout claim is made unless the corresponding tool returned it.
    """
    name = safe_first_name(first_name)
    intro = f"Hey {name}!" if name else "Hey!"
    base = f"{intro} I'm SIFRA, your AI fitness coach. How are you doing today?"

    if not context_available:
        return base
    if plan_error:
        return f"{base} I'm having trouble loading your workout plan right now. We can try again in a moment."
    if _workout_in_progress(current, status):
        return (
            f"{intro} Welcome back. I can see your workout is already in progress."
            " Ready to continue where we left off?"
        )

    workout = _planned_workout(plan)
    if workout:
        exercise = str(workout.get("exercise") or "your planned exercise").strip()
        sets = workout.get("sets")
        reps = workout.get("reps_target") or workout.get("reps")
        target = ""
        if sets and reps:
            target = f": {sets} {'set' if int(sets) == 1 else 'sets'} of {reps} reps"
        elif reps:
            target = f": {reps} reps"
        return (
            f"{base} I checked your plan - we've got {exercise} lined up{target}."
            " Ready to get started?"
        )

    return (
        f"{base} We don't have a workout plan yet."
        " Let's figure out a starting point based on your goals."
    )


async def _call_tool(tools_by_name: dict, name: str, arguments: dict) -> dict:
    tool = tools_by_name.get(name)
    if tool is None:
        raise LookupError(f"tool {name} is not available")
    result = await tool(arguments)
    return result if isinstance(result, dict) else {"ok": True, "data": str(result)}


async def collect_greeting_context(tools: list, workout_id: str | None = None) -> dict:
    """Invoke the real MCP read tools before the greeting is spoken."""
    by_name = {getattr(tool.info, "name", ""): tool for tool in tools}
    context: dict = {}
    try:
        plan = await _call_tool(by_name, "get_workout_plan", {})
        if plan.get("ok") is False:
            context["plan_error"] = str(plan.get("error") or "workout plan unavailable")
        else:
            context["plan"] = plan
    except Exception as exc:  # noqa: BLE001 - greeting must never crash a session
        context["plan_error"] = type(exc).__name__

    try:
        context["current"] = await _call_tool(by_name, "get_current_exercise", {})
    except Exception:  # noqa: BLE001
        context["current"] = None

    if workout_id:
        try:
            context["status"] = await _call_tool(
                by_name, "get_workout_status", {"workout_id": workout_id}
            )
        except Exception:  # noqa: BLE001
            context["status"] = None
    return context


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
                 workout_tools_available: bool = False,
                 user_first_name: str | None = None):
        self.user_first_name = safe_first_name(user_first_name)
        instructions = bridge.instructions()
        if self.user_first_name:
            instructions += f" The authenticated user's first name is {self.user_first_name}."
        super().__init__(instructions=instructions)
        self.bridge = bridge
        self.control_sender = control_sender
        self.workout_tools_available = workout_tools_available
        self._greeted = False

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
        # Exactly one greeting per new session. Reconnects and re-renders do
        # not call this again, and the guard makes a double call harmless.
        if self._greeted:
            return
        self._greeted = True

        if self.workout_tools_available:
            context = await collect_greeting_context(
                self.tools, self.bridge.context.workout_id
            )
            text = build_greeting(
                self.user_first_name, context_available=True, **context
            )
        else:
            text = build_greeting(self.user_first_name)

        try:
            self.session.say(text, add_to_chat_ctx=True)
        except Exception as exc:  # noqa: BLE001 - voice must not crash the session
            log_event(logger, "greeting_failed", error_type=type(exc).__name__)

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
