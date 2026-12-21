"""STT providers. Sarvam is an integration boundary for Stage 2."""
from __future__ import annotations

from app.config.settings import Settings
from app.providers.base import ProviderUnavailable, STTProvider


class MockSTT(STTProvider):
    name = "mock"

    async def transcribe(self, audio: bytes) -> str:
        return "I completed ten squats."


class SarvamSTT(STTProvider):
    name = "sarvam"

    def __init__(self, settings: Settings):
        settings.require("sarvam_api_key", "sarvam_stt_model")
        self.settings = settings

    async def transcribe(self, audio: bytes) -> str:  # pragma: no cover - stage 2
        raise ProviderUnavailable("Sarvam STT is wired in Stage 2 (LiveKit plugin required).")
