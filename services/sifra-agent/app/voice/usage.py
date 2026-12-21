"""Per-session provider usage aggregation.

LiveKit emits ``metrics_collected`` events carrying provider-reported values:
LLM prompt/completion/reasoning tokens, STT audio duration and TTS character
and audio duration. This tracker sums them for a concise diagnostics summary.

It never stores transcripts, prompts, responses or API keys, and it never
estimates token counts when the provider reported them.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class SessionUsage:
    llm_calls: int = 0
    llm_prompt_tokens: int = 0
    llm_completion_tokens: int = 0
    llm_reasoning_tokens: int = 0

    stt_calls: int = 0
    stt_audio_seconds: float = 0.0

    tts_calls: int = 0
    tts_characters: int = 0
    tts_audio_seconds: float = 0.0

    def record(self, metrics) -> None:
        """Aggregate one LiveKit metrics object (duck-typed by class name)."""
        name = type(metrics).__name__
        if name == "LLMMetrics":
            self.llm_calls += 1
            self.llm_prompt_tokens += int(getattr(metrics, "prompt_tokens", 0) or 0)
            self.llm_completion_tokens += int(getattr(metrics, "completion_tokens", 0) or 0)
            self.llm_reasoning_tokens += int(getattr(metrics, "reasoning_tokens", 0) or 0)
        elif name == "STTMetrics":
            self.stt_calls += 1
            self.stt_audio_seconds += float(getattr(metrics, "audio_duration", 0.0) or 0.0)
        elif name == "TTSMetrics":
            self.tts_calls += 1
            self.tts_characters += int(getattr(metrics, "characters_count", 0) or 0)
            self.tts_audio_seconds += float(getattr(metrics, "audio_duration", 0.0) or 0.0)

    def summary(self) -> dict:
        llm_total = self.llm_prompt_tokens + self.llm_completion_tokens
        llm_available = self.llm_calls > 0 and llm_total > 0
        stt_available = self.stt_calls > 0 and self.stt_audio_seconds > 0
        return {
            "llm_calls": self.llm_calls,
            "llm_prompt_tokens": self.llm_prompt_tokens,
            "llm_completion_tokens": self.llm_completion_tokens,
            "llm_reasoning_tokens": self.llm_reasoning_tokens,
            "llm_total_tokens": llm_total,
            "llm_usage_available": llm_available,
            "stt_calls": self.stt_calls,
            "stt_audio_seconds": round(self.stt_audio_seconds, 2),
            "stt_usage_available": stt_available,
            "tts_calls": self.tts_calls,
            "tts_characters": self.tts_characters,
            "tts_audio_seconds": round(self.tts_audio_seconds, 2),
            "note": None if llm_available else "exact LLM token usage was not reported",
        }
