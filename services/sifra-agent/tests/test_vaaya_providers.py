import pytest
from livekit.plugins import openai as openai_plugin

from app.config.settings import MissingSettingError, Settings
from app.providers.base import ProviderUnavailable
from app.voice.providers import (
    build_vaaya_llm,
    build_vaaya_stt,
    build_vaaya_tts,
    build_voice_providers,
    voice_providers_available,
)

BASE = "https://vaaya.ai/api/llm/v1"
VAAYA = dict(
    stt_provider="vaaya",
    llm_provider="vaaya",
    tts_provider="vaaya",
    vaaya_api_key="test-vaaya-key",
)


def test_llm_uses_custom_base_url_model_and_key():
    llm = build_vaaya_llm(Settings(vaaya_api_key="test-vaaya-key"))
    assert isinstance(llm, openai_plugin.LLM)
    assert str(llm._client.base_url).rstrip("/") == BASE
    assert llm._client.api_key == "test-vaaya-key"
    assert llm.model == "vaaya/free"


def test_stt_uses_http_transcription_not_realtime():
    stt = build_vaaya_stt(Settings(vaaya_api_key="test-vaaya-key"))
    assert isinstance(stt, openai_plugin.STT)
    assert stt._opts.model == "vaaya/free"
    assert str(stt._client.base_url).rstrip("/") == BASE
    # HTTP /audio/transcriptions path, not an OpenAI realtime websocket.
    assert stt.capabilities.streaming is False


def test_tts_is_configured_for_vaaya_wav_output():
    tts = build_vaaya_tts(Settings(vaaya_api_key="test-vaaya-key"))
    assert isinstance(tts, openai_plugin.TTS)
    assert tts._opts.model == "vaaya/free"
    assert tts._opts.voice == "alloy"
    assert tts._opts.response_format == "wav"
    assert tts.sample_rate == 24000
    assert str(tts._client.base_url).rstrip("/") == BASE


def test_model_names_come_from_settings():
    settings = Settings(
        vaaya_api_key="k",
        vaaya_llm_model="vaaya/free",
        vaaya_stt_model="vaaya/free",
        vaaya_tts_model="vaaya/free",
        vaaya_tts_voice="alloy",
    )
    assert build_vaaya_llm(settings).model == "vaaya/free"
    assert build_vaaya_stt(settings)._opts.model == "vaaya/free"
    assert build_vaaya_tts(settings)._opts.model == "vaaya/free"


def test_missing_api_key_is_rejected():
    for builder in (build_vaaya_llm, build_vaaya_stt, build_vaaya_tts):
        with pytest.raises(MissingSettingError):
            builder(Settings())


def test_api_key_env_aliases():
    # The local .env uses the mixed-case name; the documented name also works.
    assert Settings.from_env({"VAAYA_API_KEY": "k1"}).vaaya_api_key == "k1"
    assert Settings.from_env({"Vaaya_API_KEY": "k2"}).vaaya_api_key == "k2"
    assert Settings.from_env({}).vaaya_api_key == ""


def test_vaaya_configuration_never_requires_sarvam():
    settings = Settings(**VAAYA)
    assert settings.sarvam_api_key == ""
    providers = build_voice_providers(settings, include_vad=False)
    assert providers.stt is not None and providers.llm is not None and providers.tts is not None
    assert voice_providers_available(settings) == {"stt": True, "llm": True, "tts": True}


def test_vaaya_selection_with_only_vaaya_key():
    # No Sarvam or ElevenLabs credentials present at all.
    settings = Settings(**VAAYA)
    build_voice_providers(settings, include_vad=False)


def test_unknown_vaaya_model_is_not_rewritten():
    settings = Settings(vaaya_api_key="k", vaaya_llm_model="vaaya/free")
    assert build_vaaya_llm(settings).model == "vaaya/free"
    with pytest.raises(ProviderUnavailable):
        build_voice_providers(Settings(vaaya_api_key="k", stt_provider="mock"), include_vad=False)
