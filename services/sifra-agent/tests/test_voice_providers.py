import pytest
from livekit.plugins import elevenlabs

from app.config.settings import MissingSettingError, Settings
from app.providers.base import ProviderUnavailable
from app.voice.providers import build_elevenlabs_tts, build_voice_providers, voice_providers_available

VAAYA = dict(
    stt_provider="vaaya",
    llm_provider="vaaya",
    tts_provider="vaaya",
    vaaya_api_key="test-vaaya-key",
)


def test_mock_selection_is_rejected_for_voice():
    with pytest.raises(ProviderUnavailable) as exc:
        build_voice_providers(Settings(), include_vad=False)
    assert "STT_PROVIDER" in str(exc.value)


def test_unknown_provider_is_rejected():
    with pytest.raises(ProviderUnavailable):
        build_voice_providers(Settings(**{**VAAYA, "llm_provider": "nope"}), include_vad=False)


def test_deprecated_sarvam_is_not_in_the_voice_factory():
    # Sarvam's Stage 1 text classes remain, but the voice layer migrated to Vaaya.
    with pytest.raises(ProviderUnavailable):
        build_voice_providers(Settings(stt_provider="sarvam"), include_vad=False)


def test_elevenlabs_is_an_optional_tts_alternative():
    settings = Settings(
        **{**VAAYA, "tts_provider": "elevenlabs"},
        elevenlabs_api_key="test-eleven-key",
        elevenlabs_tts_voice_id="test-voice",
    )
    providers = build_voice_providers(settings, include_vad=False)
    assert isinstance(providers.tts, elevenlabs.TTS)


def test_elevenlabs_requires_credentials():
    with pytest.raises(MissingSettingError):
        build_elevenlabs_tts(Settings(tts_provider="elevenlabs", elevenlabs_api_key="k"))


def test_elevenlabs_accepts_local_env_aliases():
    s = Settings.from_env({
        "ELEVENLABS_API_KEY": "local-key",
        "ELEVENLABS_VOICE_ID": "local-voice",
    })
    assert s.elevenlabs_api_key == "local-key"
    assert s.elevenlabs_tts_voice_id == "local-voice"


def test_availability_map_matches_selection():
    assert voice_providers_available(Settings()) == {"stt": False, "llm": False, "tts": False}
    assert voice_providers_available(Settings(**VAAYA)) == {"stt": True, "llm": True, "tts": True}
