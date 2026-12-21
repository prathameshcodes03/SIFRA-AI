from app.config.settings import MissingSettingError, Settings


def test_defaults_are_safe_and_mocked():
    s = Settings()
    assert s.stt_provider == s.llm_provider == s.tts_provider == "mock"
    assert s.max_concurrent_sessions == 5
    assert s.llm_temperature == 0.4


def test_env_overrides():
    s = Settings.from_env({"LLM_PROVIDER": "Sarvam", "MAX_CONCURRENT_SESSIONS": "2", "LLM_TEMPERATURE": "0.1"})
    assert s.llm_provider == "sarvam"
    assert s.max_concurrent_sessions == 2
    assert s.llm_temperature == 0.1


def test_require_raises_for_missing():
    try:
        Settings().require("sarvam_api_key")
    except MissingSettingError as e:
        assert "sarvam_api_key" in str(e)
    else:
        raise AssertionError("expected MissingSettingError")


def test_public_summary_never_contains_secrets():
    s = Settings.from_env({"SARVAM_API_KEY": "super-secret", "ELEVENLABS_API_KEY": "x", "LIVEKIT_API_SECRET": "y"})
    summary = s.public_summary()
    text = str(summary)
    assert "super-secret" not in text and "'x'" not in text and "'y'" not in text
    assert summary["sarvam_configured"] is True
