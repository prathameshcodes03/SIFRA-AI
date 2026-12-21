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


def test_greeting_without_context_is_only_an_introduction():
    from app.voice.agent import build_greeting

    text = build_greeting()
    assert text.startswith("Hey!")
    assert "SIFRA" in text and "AI fitness coach" in text
    assert "workout plan" not in text.lower()


def test_greeting_uses_verified_name_and_real_plan():
    from app.voice.agent import build_greeting

    plan = {"ok": True, "active": [{"exercise": "Squats", "sets": 1, "reps_target": 10}]}
    text = build_greeting("Prathamesh", plan=plan, context_available=True)
    assert text.startswith("Hey Prathamesh!")
    assert "Squats" in text
    assert "1 set of 10 reps" in text
    assert "Ready to get started" in text
    assert "what do you want to do" not in text.lower()


def test_greeting_handles_active_workout():
    from app.voice.agent import build_greeting

    current = {"ok": True, "available": True, "workout": {"completed": False}}
    text = build_greeting("Prathamesh", current=current, context_available=True)
    assert "Welcome back" in text
    assert "in progress" in text
    assert "Ready to continue" in text


def test_greeting_handles_no_plan_failure_and_missing_name():
    from app.voice.agent import build_greeting

    no_plan = build_greeting("Prathamesh", plan={"ok": True, "active": []},
                             context_available=True)
    assert "don't have a workout plan" in no_plan
    assert "goals" in no_plan

    failed = build_greeting("Prathamesh", plan_error="timeout", context_available=True)
    assert "trouble loading your workout plan" in failed
    assert "Squats" not in failed

    unnamed = build_greeting(
        None, plan={"ok": True, "active": [{"exercise": "Push-ups"}]},
        context_available=True,
    )
    assert unnamed.startswith("Hey!")
    assert "None" not in unnamed


def test_greeting_context_invokes_the_real_tools():
    import asyncio
    from types import SimpleNamespace
    from app.voice.agent import collect_greeting_context

    class FakeTool:
        def __init__(self, name, result):
            self.info = SimpleNamespace(name=name)
            self.result = result
            self.calls = []

        async def __call__(self, arguments):
            self.calls.append(arguments)
            return self.result

    plan = FakeTool("get_workout_plan", {"ok": True, "active": [{"exercise": "Squats"}]})
    current = FakeTool("get_current_exercise", {"ok": True, "available": False})
    status = FakeTool("get_workout_status", {"ok": True, "workout": {"completed": True}})

    context = asyncio.run(collect_greeting_context([plan, current, status], "w-1"))
    assert plan.calls == [{}]
    assert current.calls == [{}]
    assert status.calls == [{"workout_id": "w-1"}]
    assert context["plan"]["active"]


def test_greeting_context_reports_tool_failure_honestly():
    import asyncio
    from types import SimpleNamespace
    from app.voice.agent import build_greeting, collect_greeting_context

    class FailingTool:
        info = SimpleNamespace(name="get_workout_plan")

        async def __call__(self, arguments):
            raise RuntimeError("backend down")

    context = asyncio.run(collect_greeting_context([FailingTool()]))
    assert context["plan_error"] == "RuntimeError"
    text = build_greeting("P", context_available=True, **context)
    assert "trouble loading your workout plan" in text


def test_first_name_is_sanitized():
    from app.voice.agent import safe_first_name

    assert safe_first_name("Prathamesh") == "Prathamesh"
    assert safe_first_name("bad\nname") is None
    assert safe_first_name("A" * 41) is None


def test_on_enter_speaks_one_grounded_greeting_and_never_repeats():
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import PropertyMock, patch

    from livekit.agents import Agent

    from app.config.settings import Settings
    from app.voice.agent import SifraCoachAgent
    from app.voice.bridge import VoiceCoachBridge

    class FakeTool:
        def __init__(self, name, result):
            self.info = SimpleNamespace(name=name)
            self.result = result
            self.calls = []

        async def __call__(self, arguments):
            self.calls.append(arguments)
            return self.result

    class FakeSession:
        def __init__(self):
            self.said = []

        def say(self, text, **kwargs):
            self.said.append(text)

    plan = FakeTool("get_workout_plan",
                    {"ok": True, "active": [{"exercise": "Squats", "sets": 1, "reps_target": 10}]})
    current = FakeTool("get_current_exercise", {"ok": True, "available": False})
    status = FakeTool("get_workout_status", {"ok": True, "workout": {"completed": True}})

    bridge = VoiceCoachBridge("s", Settings())
    bridge.context.update(workout_id="w-1")
    agent = SifraCoachAgent(bridge, workout_tools_available=True,
                            user_first_name="Prathamesh")
    agent._tools = [plan, current, status]
    session = FakeSession()

    with patch.object(Agent, "session", new_callable=PropertyMock) as session_prop:
        session_prop.return_value = session
        asyncio.run(agent.on_enter())
        asyncio.run(agent.on_enter())  # reconnect/re-render must not greet twice

    assert len(session.said) == 1
    assert session.said[0].startswith("Hey Prathamesh!")
    assert "Squats" in session.said[0]
    assert plan.calls == [{}]
    assert current.calls == [{}]
    assert status.calls == [{"workout_id": "w-1"}]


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


def test_on_enter_does_not_crash_when_speech_fails():
    import asyncio
    from unittest.mock import PropertyMock, patch

    from livekit.agents import Agent

    from app.config.settings import Settings
    from app.voice.agent import SifraCoachAgent
    from app.voice.bridge import VoiceCoachBridge

    class FailingSession:
        def say(self, text, **kwargs):
            raise RuntimeError("tts down")

    agent = SifraCoachAgent(VoiceCoachBridge("s", Settings()), user_first_name="P")
    with patch.object(Agent, "session", new_callable=PropertyMock) as session_prop:
        session_prop.return_value = FailingSession()
        asyncio.run(agent.on_enter())  # must not raise
