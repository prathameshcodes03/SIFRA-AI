from app.voice.usage import SessionUsage


class LLMMetrics:
    prompt_tokens = 120
    completion_tokens = 30
    reasoning_tokens = 12


class STTMetrics:
    audio_duration = 4.25


class TTSMetrics:
    characters_count = 48
    audio_duration = 2.5


def test_aggregates_exact_provider_usage():
    usage = SessionUsage()
    usage.record(LLMMetrics())
    usage.record(LLMMetrics())
    usage.record(STTMetrics())
    usage.record(TTSMetrics())
    summary = usage.summary()

    assert summary["llm_calls"] == 2
    assert summary["llm_prompt_tokens"] == 240
    assert summary["llm_completion_tokens"] == 60
    assert summary["llm_reasoning_tokens"] == 24
    assert summary["llm_total_tokens"] == 300
    assert summary["llm_usage_available"] is True
    assert summary["stt_audio_seconds"] == 4.25
    assert summary["stt_usage_available"] is True
    assert summary["tts_characters"] == 48
    assert summary["note"] is None


def test_missing_usage_is_reported_as_unavailable_not_estimated():
    summary = SessionUsage().summary()
    assert summary["llm_total_tokens"] == 0
    assert summary["llm_usage_available"] is False
    assert summary["stt_usage_available"] is False
    assert summary["note"] == "exact LLM token usage was not reported"


def test_zero_token_llm_metric_is_not_treated_as_available():
    class LLMMetrics:
        prompt_tokens = 0
        completion_tokens = 0
        reasoning_tokens = 0

    usage = SessionUsage()
    usage.record(LLMMetrics())
    assert usage.summary()["llm_usage_available"] is False


def test_summary_contains_no_conversation_content():
    usage = SessionUsage()
    usage.record(LLMMetrics())
    summary = usage.summary()
    assert "transcript" not in str(summary).lower()
    assert "prompt_text" not in summary
    assert "response" not in summary
