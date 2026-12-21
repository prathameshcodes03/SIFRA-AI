"""The LiveKit agent that speaks as SIFRA.

Safety and workout state stay code-owned through the Stage 1 coach; the LLM
only writes the conversational wording when no guardrail fires.
"""
from __future__ import annotations

from collections.abc import AsyncIterable, AsyncIterator, Awaitable, Callable

from livekit.agents import Agent, AgentSession, FlushSentinel, StopResponse, function_tool
from livekit.agents.llm import ChatChunk, ChatContext, ChatMessage
from livekit.agents.voice.agent import ModelSettings
from livekit.agents.voice.room_io import TextInputEvent

from app.utils.logging import get_logger, log_event
from app.voice.bridge import VoiceCoachBridge

logger = get_logger(__name__)

ControlSender = Callable[[dict], Awaitable[None]]

GREETING = "Hi, I'm SIFRA, your fitness coach. What would you like to work on today?"
EMPTY_RESPONSE_FALLBACK = "I'm sorry, I didn't catch that. Could you say it again?"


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
    def __init__(self, bridge: VoiceCoachBridge, control_sender: ControlSender | None = None):
        super().__init__(instructions=bridge.instructions())
        self.bridge = bridge
        self.control_sender = control_sender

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
        # Deterministic greeting: always audible, independent of LLM latency.
        self.session.say(GREETING)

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
