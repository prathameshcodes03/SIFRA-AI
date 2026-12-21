from app.config.settings import Settings
from app.voice.bridge import VoiceCoachBridge


def _active_bridge() -> VoiceCoachBridge:
    bridge = VoiceCoachBridge("bridge-test", Settings())
    bridge.coach.start_workout()
    bridge.coach.begin_exercise()
    assert bridge.context.stage == "EXERCISE_ACTIVE"
    return bridge


def test_pain_is_deterministic_and_stops():
    out = VoiceCoachBridge("s", Settings()).handle_user_text("I have a sharp pain in my knee")
    assert out.speak_verbatim is True
    assert out.reply.text.startswith("Stopping now")
    assert out.reply.safety.category == "pain"


def test_pause_command_pauses_code_owned_state():
    bridge = _active_bridge()
    out = bridge.handle_user_text("please pause for a moment")
    assert out.speak_verbatim is True
    assert bridge.context.stage == "PAUSED"


def test_normal_turn_is_left_to_the_llm_with_grounded_note():
    out = VoiceCoachBridge("s", Settings()).handle_user_text("Hello there")
    assert out.speak_verbatim is False
    assert "rep count=unavailable" in out.context_note
    assert "never invent" in out.context_note.lower()


def test_verified_reps_appear_in_note():
    bridge = VoiceCoachBridge("s", Settings())
    bridge.context.update(rep_count=7, exercise="squat")
    out = bridge.handle_user_text("How is my form looking?")
    assert out.speak_verbatim is False
    assert "verified reps=7" in out.context_note
    assert "exercise=squat" in out.context_note


def test_instructions_are_voice_oriented_and_grounded():
    text = VoiceCoachBridge("s", Settings()).instructions()
    assert "SIFRA" in text
    assert "one to three short" in text
    assert "never guess" in text.lower()


def test_pause_and_resume_tools_respect_state():
    bridge = VoiceCoachBridge("s", Settings())
    assert bridge.pause_workout()["ok"] is False  # IDLE cannot pause

    bridge = _active_bridge()
    paused = bridge.pause_workout("user asked")
    assert paused["ok"] is True and paused["stage"] == "PAUSED"
    assert bridge.pause_workout()["note"] == "already paused"
    resumed = bridge.resume_workout()
    assert resumed["ok"] is True and resumed["stage"] == "EXERCISE_ACTIVE"
    assert bridge.resume_workout()["ok"] is False  # nothing to resume


def test_end_workout_requires_confirmation():
    bridge = _active_bridge()
    refused = bridge.end_workout(confirm=False)
    assert refused["ok"] is False
    assert bridge.context.stage == "EXERCISE_ACTIVE"

    ended = bridge.end_workout(confirm=True)
    assert ended["ok"] is True and ended["stage"] == "COMPLETED"


def test_status_reports_unverified_facts_honestly():
    bridge = _active_bridge()
    status = bridge.status()
    assert status["stage"] == "EXERCISE_ACTIVE"
    assert status["rep_count"] is None
    assert status["rep_count_verified"] is False


def test_bridge_does_not_require_unused_text_provider_credentials():
    # The voice pipeline owns STT/LLM/TTS; the Stage 1 coach must not
    # construct (and demand credentials for) providers it never calls.
    bridge = VoiceCoachBridge("s", Settings(
        stt_provider="sarvam", llm_provider="sarvam", tts_provider="elevenlabs",
    ))
    out = bridge.handle_user_text("Hello SIFRA")
    assert out.speak_verbatim is False


def test_instructions_require_verified_completion_and_read_only_plans():
    text = VoiceCoachBridge("s", Settings()).instructions()
    assert "get_workout_status" in text
    assert "Congratulate only if the stored workout is completed" in text
    assert "cannot create, modify or save workouts" in text
    assert "Do not repeat your opening greeting" in text


def test_personality_and_time_grounding_rules():
    text = VoiceCoachBridge("s", Settings()).instructions()
    assert "playful" in text
    assert "cheeky" in text
    assert "serious coaching tone" in text
    assert "Never use sexual content" in text
    assert "get_current_time" in text
    assert "remaining reps" in text
