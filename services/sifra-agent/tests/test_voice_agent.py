from app.config.settings import Settings
from app.voice.agent import SifraCoachAgent, make_text_input_handler
from app.voice.bridge import VoiceCoachBridge


class _FakeSession:
    def __init__(self):
        self.said: list[str] = []
        self.generated: list[dict] = []

    async def interrupt(self):
        return None

    def say(self, text, **kwargs):
        self.said.append(text)

    def generate_reply(self, **kwargs):
        self.generated.append(kwargs)


def _text_event(text: str):
    from livekit.agents.voice.room_io import TextInputEvent
    return TextInputEvent(text=text)


def test_agent_exposes_coach_tools_and_instructions():
    agent = SifraCoachAgent(VoiceCoachBridge("agent-test", Settings()))
    names = sorted(tool.info.name for tool in agent.tools)
    assert names == ["end_workout", "get_coach_state", "get_current_time",
                     "pause_workout", "resume_workout"]
    assert "SIFRA" in agent.instructions


def test_agent_tools_send_room_controls():
    import asyncio

    sent = []

    async def sender(message):
        sent.append(message)

    bridge = VoiceCoachBridge("agent-test", Settings())
    bridge.coach.start_workout()
    bridge.coach.begin_exercise()
    agent = SifraCoachAgent(bridge, control_sender=sender)

    paused = asyncio.run(agent.pause_workout(reason="user asked"))
    assert paused["ok"] is True and paused["frontend_notified"] is True
    assert sent[-1] == {"type": "workout_control", "action": "pause", "reason": "user asked"}

    refused_end = asyncio.run(agent.end_workout(confirm=False))
    assert refused_end["ok"] is False
    assert sent[-1]["action"] == "pause"  # no control for an unconfirmed end

    ended = asyncio.run(agent.end_workout(confirm=True))
    assert ended["frontend_notified"] is True
    assert sent[-1]["action"] == "end"


def test_text_input_uses_guardrails():
    import asyncio

    bridge = VoiceCoachBridge("agent-test", Settings())
    handler = make_text_input_handler(bridge)

    session = _FakeSession()
    asyncio.run(handler(session, _text_event("I feel a sharp pain in my knee")))
    assert session.said and session.said[0].startswith("Stopping now")
    assert session.generated == []  # deterministic reply skips the LLM

    session = _FakeSession()
    asyncio.run(handler(session, _text_event("Hello SIFRA")))
    assert session.said == []
    assert session.generated and "rep count=unavailable" in session.generated[0]["instructions"]


def _collect(gen):
    import asyncio

    async def run():
        return [chunk async for chunk in gen]

    return asyncio.run(run())


def test_empty_model_stream_gets_a_spoken_fallback():
    from livekit.agents.llm import ChatChunk, ChoiceDelta

    from app.voice.agent import EMPTY_RESPONSE_FALLBACK, _guard_empty_response

    async def empty():
        yield ChatChunk(id="c1", delta=ChoiceDelta(role="assistant", content=""))

    out = _collect(_guard_empty_response(empty()))
    assert out[-1] == EMPTY_RESPONSE_FALLBACK


def test_non_empty_model_stream_is_untouched():
    from livekit.agents.llm import ChatChunk, ChoiceDelta

    from app.voice.agent import _guard_empty_response

    chunks = [
        ChatChunk(id="c1", delta=ChoiceDelta(role="assistant", content="Hello ")),
        ChatChunk(id="c1", delta=ChoiceDelta(role="assistant", content="there")),
    ]

    async def stream():
        for chunk in chunks:
            yield chunk

    assert _collect(_guard_empty_response(stream())) == chunks


def test_tool_call_only_stream_gets_no_fallback():
    from app.voice.agent import _guard_empty_response

    class _Delta:
        content = None
        tool_calls = [object()]

    class _Chunk:
        delta = _Delta()

    async def stream():
        yield _Chunk()

    assert len(_collect(_guard_empty_response(stream()))) == 1


def test_greeting_is_workout_aware_only_when_tools_exist():
    from app.voice.agent import greeting_action

    grounded = greeting_action(True)
    assert grounded["mode"] == "generate"
    assert "get_workout_plan" in grounded["instructions"]
    assert "Never invent" in grounded["instructions"]
    assert "cannot create or modify workouts" in grounded["instructions"]

    plain = greeting_action(False)
    assert plain["mode"] == "say"
    assert "workout plan" not in plain["text"].lower()


def test_greeting_uses_verified_name_and_active_workout_context():
    from app.voice.agent import greeting_action, safe_first_name

    action = greeting_action(True, "Prathamesh")
    assert "Prathamesh" in action["instructions"]
    assert "get_current_exercise" in action["instructions"]
    assert "get_workout_status" in action["instructions"]
    assert "what do you want to do today" in action["instructions"]  # explicitly forbidden
    assert "Do not repeat this greeting" in action["instructions"]
    assert "no plan yet" in action["instructions"]
    assert "could not load the plan" in action["instructions"]
    assert "already in progress" in action["instructions"]

    unnamed = greeting_action(True, None)
    assert "Do not invent a user name" in unnamed["instructions"]

    assert safe_first_name("Prathamesh") == "Prathamesh"
    assert safe_first_name("bad\nname") is None
    assert safe_first_name("A" * 41) is None
    assert greeting_action(False, "Prathamesh")["text"].startswith("Hey Prathamesh")


def test_current_time_uses_runtime_clock_and_timezone():
    from datetime import datetime, timezone
    from app.voice.agent import current_time_payload

    fixed = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
    payload = current_time_payload("Asia/Kolkata", now=fixed)
    assert payload["timezone"] == "Asia/Kolkata"
    assert payload["date"] == "2026-12-21"
    assert payload["time"] == "17:30"
    assert payload["day"] == "Monday"
    assert payload["utc_offset"] == "+0530"

    fallback = current_time_payload("Not/AZone", now=fixed)
    assert fallback["timezone"] == "Asia/Kolkata"
