"""Validated environment configuration. No secret is ever logged."""
from __future__ import annotations

import os
from typing import Mapping

from pydantic import BaseModel


class MissingSettingError(RuntimeError):
    """Raised when an operation needs a setting that is not configured."""


class Settings(BaseModel):
    app_env: str = "development"
    log_level: str = "INFO"

    livekit_url: str = ""
    livekit_api_key: str = ""
    livekit_api_secret: str = ""
    livekit_agent_name: str = "sifra-voice-coach"

    vaaya_api_key: str = ""
    vaaya_llm_model: str = "vaaya/free"
    vaaya_stt_model: str = "vaaya/free"
    vaaya_tts_model: str = "vaaya/free"
    vaaya_tts_voice: str = "alloy"
    vaaya_llm_base_url: str = "https://vaaya.ai/api/llm/v1"

    backend_url: str = "http://127.0.0.1:3000"
    user_timezone: str = "Asia/Kolkata"

    # Legacy (deprecated): retained for Stage 1 text-level compatibility only.
    sarvam_api_key: str = ""
    sarvam_stt_model: str = ""
    sarvam_stt_mode: str = "transcribe"
    sarvam_language: str = "en-IN"
    sarvam_llm_model: str = "sarvam-105b-conversations"
    sarvam_llm_base_url: str = "https://api.sarvam.ai/v1"

    elevenlabs_api_key: str = ""
    elevenlabs_tts_voice_id: str = ""
    elevenlabs_tts_model: str = "eleven_multilingual_v2"

    stt_provider: str = "mock"
    llm_provider: str = "mock"
    tts_provider: str = "mock"

    max_concurrent_sessions: int = 5
    llm_temperature: float = 0.4
    llm_max_tokens: int = 512

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        e = env if env is not None else os.environ

        def get(name: str, default: str = "") -> str:
            return (e.get(name) or default).strip()

        return cls(
            app_env=get("APP_ENV", "development"),
            log_level=get("LOG_LEVEL", "INFO").upper(),
            livekit_url=get("LIVEKIT_URL"),
            livekit_api_key=get("LIVEKIT_API_KEY"),
            livekit_api_secret=get("LIVEKIT_API_SECRET"),
            livekit_agent_name=get("LIVEKIT_AGENT_NAME", "sifra-voice-coach"),
            # The local .env spells the key "Vaaya_API_KEY"; accept both.
            vaaya_api_key=get("VAAYA_API_KEY") or get("Vaaya_API_KEY"),
            vaaya_llm_model=get("VAAYA_LLM_MODEL", "vaaya/free"),
            vaaya_stt_model=get("VAAYA_STT_MODEL", "vaaya/free"),
            vaaya_tts_model=get("VAAYA_TTS_MODEL", "vaaya/free"),
            vaaya_tts_voice=get("VAAYA_TTS_VOICE", "alloy"),
            vaaya_llm_base_url=get("VAAYA_LLM_BASE_URL", "https://vaaya.ai/api/llm/v1"),
            backend_url=get("SIFRA_BACKEND_URL") or get("BACKEND_URL", "http://127.0.0.1:3000"),
            user_timezone=get("USER_TIMEZONE", "Asia/Kolkata"),
            sarvam_api_key=get("SARVAM_API_KEY"),
            sarvam_stt_model=get("SARVAM_STT_MODEL"),
            sarvam_stt_mode=get("SARVAM_STT_MODE", "transcribe"),
            sarvam_language=get("SARVAM_LANGUAGE", "en-IN"),
            sarvam_llm_model=get("SARVAM_LLM_MODEL", "sarvam-105b-conversations"),
            sarvam_llm_base_url=get("SARVAM_LLM_BASE_URL", "https://api.sarvam.ai/v1"),
            # Accept both the documented names and the shorter ones used locally.
            elevenlabs_api_key=get("ELEVENLABS_API_KEY") or get("ELEVEN_API_KEY"),
            elevenlabs_tts_voice_id=get("ELEVENLABS_TTS_VOICE_ID") or get("ELEVENLABS_VOICE_ID"),
            elevenlabs_tts_model=get("ELEVENLABS_TTS_MODEL", "eleven_multilingual_v2"),
            stt_provider=get("STT_PROVIDER", "mock").lower(),
            llm_provider=get("LLM_PROVIDER", "mock").lower(),
            tts_provider=get("TTS_PROVIDER", "mock").lower(),
            max_concurrent_sessions=int(get("MAX_CONCURRENT_SESSIONS", "5")),
            llm_temperature=float(get("LLM_TEMPERATURE", "0.4")),
            llm_max_tokens=int(get("LLM_MAX_TOKENS", "512")),
        )

    def require(self, *names: str) -> None:
        missing = [n for n in names if not getattr(self, n, "")]
        if missing:
            raise MissingSettingError(f"missing required settings: {', '.join(missing)}")

    def public_summary(self) -> dict:
        """Configuration view safe for logs/health (never secrets)."""
        return {
            "app_env": self.app_env,
            "stt_provider": self.stt_provider,
            "llm_provider": self.llm_provider,
            "tts_provider": self.tts_provider,
            "livekit_configured": bool(self.livekit_url and self.livekit_api_key),
            "livekit_agent_name": self.livekit_agent_name,
            "vaaya_configured": bool(self.vaaya_api_key),
            "vaaya_llm_model": self.vaaya_llm_model,
            "sarvam_configured": bool(self.sarvam_api_key),
            "sarvam_language": self.sarvam_language,
            "elevenlabs_configured": bool(self.elevenlabs_api_key),
            "max_concurrent_sessions": self.max_concurrent_sessions,
        }
