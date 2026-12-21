"""Provider factories: the agent core never imports a concrete provider."""
from __future__ import annotations

from app.config.settings import Settings
from app.providers.base import LLMProvider, ProviderUnavailable, STTProvider, TTSProvider
from app.providers.llm import MockLLM, SarvamLLM
from app.providers.stt import MockSTT, SarvamSTT
from app.providers.tts import ElevenLabsTTS, MockTTS

STT_PROVIDERS = {"mock": lambda s: MockSTT(), "sarvam": SarvamSTT}
LLM_PROVIDERS = {"mock": lambda s: MockLLM(), "sarvam": SarvamLLM}
TTS_PROVIDERS = {"mock": lambda s: MockTTS(), "elevenlabs": ElevenLabsTTS}


def _build(registry, name: str, settings: Settings):
    try:
        factory = registry[name]
    except KeyError:
        raise ValueError(f"unknown provider {name!r}; choose from {sorted(registry)}") from None
    return factory(settings)


def build_stt(settings: Settings) -> STTProvider:
    return _build(STT_PROVIDERS, settings.stt_provider, settings)


def build_llm(settings: Settings) -> LLMProvider:
    return _build(LLM_PROVIDERS, settings.llm_provider, settings)


def build_tts(settings: Settings) -> TTSProvider:
    return _build(TTS_PROVIDERS, settings.tts_provider, settings)


def providers_available(settings: Settings) -> dict[str, bool]:
    out = {}
    for name, factory in (("stt", build_stt), ("llm", build_llm), ("tts", build_tts)):
        try:
            factory(settings)
            out[name] = True
        except (ProviderUnavailable, ValueError, RuntimeError):
            out[name] = False
    return out
