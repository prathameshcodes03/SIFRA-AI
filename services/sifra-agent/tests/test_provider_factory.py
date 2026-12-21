import pytest

from app.config.settings import MissingSettingError, Settings
from app.providers.base import ProviderUnavailable
from app.providers.factory import build_llm, build_stt, build_tts, providers_available
from app.providers.llm import MockLLM
from app.providers.stt import MockSTT
from app.providers.tts import MockTTS


def test_mock_selection():
    s = Settings()
    assert isinstance(build_stt(s), MockSTT)
    assert isinstance(build_llm(s), MockLLM)
    assert isinstance(build_tts(s), MockTTS)


def test_unknown_provider_rejected():
    with pytest.raises(ValueError):
        build_llm(Settings(llm_provider="nope"))


def test_missing_config_for_real_provider():
    with pytest.raises(MissingSettingError):
        build_llm(Settings(llm_provider="sarvam"))
    with pytest.raises(MissingSettingError):
        build_tts(Settings(tts_provider="elevenlabs"))
    with pytest.raises(MissingSettingError):
        build_stt(Settings(stt_provider="sarvam"))


def test_configured_real_provider_is_not_pretended_connected():
    s = Settings(sarvam_api_key="k", sarvam_stt_model="m", stt_provider="sarvam")
    provider = build_stt(s)
    import asyncio
    with pytest.raises(ProviderUnavailable):
        asyncio.run(provider.transcribe(b"audio"))


def test_availability_map_with_defaults():
    assert providers_available(Settings()) == {"stt": True, "llm": True, "tts": True}
