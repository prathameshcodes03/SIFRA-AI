"""Streaming LiveKit provider builders for the voice worker.

The Stage 1 abstractions in ``app.providers`` remain the text-level provider
contract used by the coach orchestrator. This module builds the actual LiveKit
plugin objects that ``AgentSession`` streams microphone audio through.

Vaaya exposes an OpenAI-compatible surface at ``https://vaaya.ai/api/llm/v1``
(chat completions, audio transcriptions and audio speech), so the installed
LiveKit OpenAI plugin is used for all three legs. ElevenLabs remains an
optional TTS alternative. Sarvam is deprecated for voice: its Stage 1
text-level classes still exist, but nothing here imports its LiveKit plugin.
"""
from __future__ import annotations

from dataclasses import dataclass

from livekit.agents import llm, stt, tts, vad
from livekit.plugins import elevenlabs, openai as openai_plugin, silero

from app.config.settings import Settings
from app.providers.base import ProviderUnavailable

STT_ENV = "STT_PROVIDER"
LLM_ENV = "LLM_PROVIDER"
TTS_ENV = "TTS_PROVIDER"


@dataclass(frozen=True)
class VoiceProviders:
    """The streaming pipeline handed to ``AgentSession``."""

    stt: stt.STT
    llm: llm.LLM
    tts: tts.TTS
    vad: vad.VAD | None = None

    @property
    def label(self) -> str:
        return f"stt={type(self.stt).__name__} llm={type(self.llm).__name__} tts={type(self.tts).__name__}"


def build_vaaya_llm(settings: Settings) -> openai_plugin.LLM:
    settings.require("vaaya_api_key")
    return openai_plugin.LLM(
        model=settings.vaaya_llm_model,
        api_key=settings.vaaya_api_key,
        base_url=settings.vaaya_llm_base_url,
        temperature=settings.llm_temperature,
        max_completion_tokens=settings.llm_max_tokens,
    )


def build_vaaya_stt(settings: Settings) -> openai_plugin.STT:
    settings.require("vaaya_api_key")
    # use_realtime=False keeps the HTTP /audio/transcriptions path, which is
    # the documented Vaaya endpoint (no realtime websocket).
    return openai_plugin.STT(
        model=settings.vaaya_stt_model,
        api_key=settings.vaaya_api_key,
        base_url=settings.vaaya_llm_base_url,
        use_realtime=False,
    )


def build_vaaya_tts(settings: Settings) -> openai_plugin.TTS:
    settings.require("vaaya_api_key")
    # Vaaya returns 24 kHz mono WAV; the OpenAI plugin decodes raw audio
    # responses (non-SSE) and advertises the same sample rate.
    return openai_plugin.TTS(
        model=settings.vaaya_tts_model,
        voice=settings.vaaya_tts_voice,
        api_key=settings.vaaya_api_key,
        base_url=settings.vaaya_llm_base_url,
        response_format="wav",
        sample_rate=24000,
    )


def build_elevenlabs_tts(settings: Settings) -> elevenlabs.TTS:
    settings.require("elevenlabs_api_key", "elevenlabs_tts_voice_id")
    return elevenlabs.TTS(
        voice_id=settings.elevenlabs_tts_voice_id,
        model=settings.elevenlabs_tts_model,
        api_key=settings.elevenlabs_api_key,
    )


def build_silero_vad() -> silero.VAD:
    """Load the local Silero VAD (bundled ONNX model, no network needed)."""
    return silero.VAD.load()


VOICE_STT_PROVIDERS = {"vaaya": build_vaaya_stt}
VOICE_LLM_PROVIDERS = {"vaaya": build_vaaya_llm}
VOICE_TTS_PROVIDERS = {"vaaya": build_vaaya_tts, "elevenlabs": build_elevenlabs_tts}


def _build(registry, name: str, settings: Settings, env_var: str):
    try:
        builder = registry[name]
    except KeyError:
        supported = ", ".join(sorted(registry))
        raise ProviderUnavailable(
            f"{env_var}={name!r} is not supported by the voice worker; use one of: {supported}. "
            "The Stage 1 mock providers are text-only and cannot stream voice audio."
        ) from None
    return builder(settings)


def build_voice_providers(settings: Settings, *, include_vad: bool = True,
                          vad_instance: vad.VAD | None = None) -> VoiceProviders:
    """Build the real streaming pipeline selected by the environment.

    Raises ``MissingSettingError`` when credentials are missing and
    ``ProviderUnavailable`` when a text-only mock is selected for voice.
    """
    resolved_vad = vad_instance
    if resolved_vad is None and include_vad:
        resolved_vad = build_silero_vad()
    return VoiceProviders(
        stt=_build(VOICE_STT_PROVIDERS, settings.stt_provider, settings, STT_ENV),
        llm=_build(VOICE_LLM_PROVIDERS, settings.llm_provider, settings, LLM_ENV),
        tts=_build(VOICE_TTS_PROVIDERS, settings.tts_provider, settings, TTS_ENV),
        vad=resolved_vad,
    )


def voice_providers_available(settings: Settings) -> dict[str, bool]:
    """Selection map safe to log at startup (never touches credentials)."""
    return {
        "stt": settings.stt_provider in VOICE_STT_PROVIDERS,
        "llm": settings.llm_provider in VOICE_LLM_PROVIDERS,
        "tts": settings.tts_provider in VOICE_TTS_PROVIDERS,
    }
