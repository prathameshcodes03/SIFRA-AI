"""LLM providers. Sarvam uses an OpenAI-compatible API in Stage 2."""
from __future__ import annotations

from app.config.settings import Settings
from app.providers.base import LLMProvider, ProviderUnavailable


class MockLLM(LLMProvider):
    name = "mock"

    def complete(self, messages: list[dict], tools: list[dict] | None = None) -> str:
        last = messages[-1]["content"] if messages else ""
        return f"(mock coach) I heard: {last}. Keep the movement controlled."


class SarvamLLM(LLMProvider):
    name = "sarvam"

    def __init__(self, settings: Settings):
        settings.require("sarvam_api_key", "sarvam_llm_model")
        self.settings = settings

    def complete(self, messages: list[dict], tools: list[dict] | None = None) -> str:  # pragma: no cover - stage 2
        raise ProviderUnavailable("Sarvam LLM is wired in Stage 2 after validating tool-calling support.")
