"""Provider interfaces shared by the agent core."""
from __future__ import annotations

from abc import ABC, abstractmethod


class ProviderUnavailable(RuntimeError):
    """Raised when a provider is selected but cannot be constructed/used."""


class STTProvider(ABC):
    name: str = "base"

    @abstractmethod
    async def transcribe(self, audio: bytes) -> str: ...


class LLMProvider(ABC):
    name: str = "base"

    @abstractmethod
    def complete(self, messages: list[dict], tools: list[dict] | None = None) -> str: ...


class TTSProvider(ABC):
    name: str = "base"

    @abstractmethod
    async def synthesize(self, text: str) -> bytes: ...
