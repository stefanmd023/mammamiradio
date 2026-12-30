"""The personal deployment preserves both features on the same data mount."""

import json
from pathlib import Path

from mammamiradio.core.config import load_config
from mammamiradio.core.tts_settings import CompatibleTTS
from mammamiradio.home.authorization import HomeAuthorizationMode
from mammamiradio.home.private_context import PRIVATE_CONTEXT_ENV, PRIVATE_CONTEXT_FILENAME, load_private_authorization


def test_private_mapping_and_speech_survive_restart(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    state = cache / "state"
    state.mkdir(parents=True)
    monkeypatch.setenv("MAMMAMIRADIO_CACHE_DIR", str(cache))
    monkeypatch.setenv(PRIVATE_CONTEXT_ENV, "true")
    for key in ("OPENAI_COMPATIBLE_TTS_URL", "OPENAI_COMPATIBLE_TTS_MODEL", "OPENAI_COMPATIBLE_TTS_API_KEY"):
        monkeypatch.delenv(key, raising=False)

    profile = state / PRIVATE_CONTEXT_FILENAME
    profile.write_text(json.dumps({"version": 1, "entities": ["switch.example_device"]}))
    profile.chmod(0o600)
    original_profile = profile.read_bytes()

    radio = str(Path(__file__).resolve().parents[2] / "radio.toml")
    default = load_config(radio)
    name = default.hosts[0].name
    settings = CompatibleTTS().updated(
        {
            "endpoint": "http://speech/v1",
            "model": "tts-1",
            "api_key": "test-key",
            "assignments": {"hosts": {name: "test-voice"}},
        }
    )
    settings.save(tmp_path, CompatibleTTS())

    for _ in range(2):
        config = load_config(radio)
        assert config.hosts[0].engine == "openai_compatible"
        assert config.hosts[0].voice == "test-voice"
        assert config.compatible_tts.api_key == "test-key"
        authorization = load_private_authorization(config.cache_dir / "state")
        assert authorization is not None
        assert authorization.mode == HomeAuthorizationMode.PRIVATE
        assert profile.read_bytes() == original_profile

    monkeypatch.setenv(PRIVATE_CONTEXT_ENV, "false")
    assert load_private_authorization(cache / "state") is None
    assert load_config(radio).hosts[0].voice == "test-voice"
