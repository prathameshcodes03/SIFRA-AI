"""TTS providers. ElevenLabs is the primary boundary for Stage 2."""
from __future__ import annotations

from app.config.settings import Settings
from app.providers.base import ProviderUnavailable, TTSProvider


class MockTTS(TTSProvider):
    name = "mock"

    async def synthesize(self, text: str) -> bytes:
        return b"MOCK_AUDIO:" + text.encode()[:64]


class ElevenLabsTTS(TTSProvider):
    name = "elevenlabs"

    def __init__(self, settings: Settings):
        settings.require("elevenlabs_api_key", "elevenlabs_tts_voice_id")
        self.settings = settings

    async def synthesize(self, text: str) -> bytes:  # pragma: no cover - stage 2
        raise ProviderUnavailable("ElevenLabs TTS is wired in Stage 2 (streaming plugin).")
