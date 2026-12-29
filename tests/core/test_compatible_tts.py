"""Contract tests for compatible TTS settings and speech transport."""

import json
import stat
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from mammamiradio.audio import compatible_tts, tts
from mammamiradio.core.config import SonicBrandSection
from mammamiradio.core.models import HostPersonality, StationState
from mammamiradio.core.tts_settings import CompatibleTTS, apply_settings, public_settings
from mammamiradio.hosts.ad_creative import AdVoice


def cast(name="Presenter"):
    return SimpleNamespace(
        hosts=[HostPersonality(name, "it-IT-IsabellaNeural", "")],
        ads=SimpleNamespace(
            voices=[AdVoice("Advertiser", "custom", "", engine="elevenlabs", edge_fallback_voice="it-IT-DiegoNeural")]
        ),
        sonic_brand=SonicBrandSection(sweeper_voice="it-IT-IsabellaNeural"),
        compatible_tts=CompatibleTTS(),
        tts_voice_defaults={},
    )


def test_name_based_mapping_survives_rename_and_restart(tmp_path):
    settings = CompatibleTTS().updated(
        {
            "endpoint": "http://speech:8000/v1/",
            "model": "tts-1",
            "api_key": "secret",
            "assignments": {
                "hosts": {"Presenter": "voice-a"},
                "ads": {"Advertiser": "voice-b"},
                "sweeper": {"Station announcer": "Default"},
            },
        }
    )
    settings.save(tmp_path, CompatibleTTS())
    settings = CompatibleTTS.load(tmp_path)
    assert settings.api_key == "secret"
    assert "secret" not in repr(settings)
    assert "secret" not in (tmp_path / "tts_settings.json").read_text().replace("secret_id", "")
    assert stat.S_IMODE((tmp_path / "tts_secrets.json").stat().st_mode) == 0o600
    config = cast()
    apply_settings(config, settings)
    assert (config.hosts[0].engine, config.hosts[0].voice) == ("openai_compatible", "voice-a")
    assert config.hosts[0].edge_fallback_voice == "it-IT-IsabellaNeural"
    assert config.ads.voices[0].voice == "voice-b"
    assert config.ads.voices[0].edge_fallback_voice == "it-IT-DiegoNeural"
    assert config.sonic_brand.sweeper_voice == "Default"
    assert "secret" not in json.dumps(public_settings(config))
    renamed = cast("New name")
    apply_settings(renamed, settings)
    assert renamed.hosts[0].engine == "edge"
    updated = settings.updated({"assignments": {"hosts": {"New name": "Other"}}})
    updated.save(tmp_path, settings)
    restored = cast()
    apply_settings(restored, CompatibleTTS.load(tmp_path))
    assert restored.hosts[0].voice == "voice-a"
    apply_settings(restored, updated.updated({"assignments": {"hosts": {"Presenter": ""}}}))
    assert restored.hosts[0].voice == "it-IT-IsabellaNeural"
    assert restored.ads.voices[0].voice == "voice-b"


def test_key_is_not_sent_to_changed_server():
    settings = CompatibleTTS("http://one/v1", "model", "secret")
    assert settings.updated({"endpoint": "http://two/v1"}).api_key == ""
    assert settings.updated({"model": "new"}).api_key == "secret"
    assert settings.updated({"api_key": ""}).api_key == ""


@pytest.mark.parametrize(
    "endpoint", ["file:///tmp/foo", "http://user:pass@server/v1", "http://server/v1?secret=yes", "http://server:bad"]
)
def test_endpoint_validation(endpoint):
    with pytest.raises(ValueError):
        CompatibleTTS().updated({"endpoint": endpoint, "model": "model"})


@pytest.mark.asyncio
async def test_speech_and_discovery_wire_contract(monkeypatch):
    settings = CompatibleTTS("http://speech/v1", "my-model", "test-token")
    seen = []

    def handler(request):
        seen.append(request)
        assert request.headers["Authorization"] == "Bearer test-token"
        if request.url.path.endswith("/voices"):
            return httpx.Response(200, json={"voices": ["voice-a", {"id": "voice-b"}, "voice-a"], "aliases": {}})
        assert json.loads(request.content) == {
            "model": "my-model",
            "voice": "voice-a",
            "input": "Hello",
            "response_format": "mp3",
        }
        return httpx.Response(200, content=b"audio")

    client = httpx.AsyncClient
    monkeypatch.setattr(
        compatible_tts.httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(handler), **kw)
    )
    assert await compatible_tts.voices(settings) == ["voice-a", "voice-b"]
    assert await compatible_tts.speech(settings, "Hello", "voice-a") == b"audio"
    assert [r.url.path for r in seen] == ["/v1/audio/voices", "/v1/audio/speech"]


@pytest.mark.asyncio
async def test_no_redirect_follow(monkeypatch):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(302, headers={"Location": "http://other/v1/audio/speech"})

    client = httpx.AsyncClient
    monkeypatch.setattr(
        compatible_tts.httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(handler), **kw)
    )
    with pytest.raises(httpx.HTTPStatusError):
        await compatible_tts.speech(CompatibleTTS("http://speech/v1", "model", "key"), "text", "voice")
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_compatible_render_uses_no_paid_voice_budget(tmp_path, monkeypatch):
    state = StationState(compatible_tts=CompatibleTTS("http://speech/v1", "model"))
    render = AsyncMock(return_value=tmp_path / "out.mp3")
    monkeypatch.setattr(tts, "synthesize_compatible", render)
    result = await tts.synthesize("text", "voice-a", tmp_path / "out.mp3", engine="openai_compatible", state=state)
    assert result == tmp_path / "out.mp3"
    assert state.tts_characters == 0
    assert render.await_args.args[:3] == (state.compatible_tts, "text", "voice-a")


def test_failed_settings_write_preserves_previous_secret_and_mapping(tmp_path, monkeypatch):
    from mammamiradio.core import tts_settings

    old = CompatibleTTS("http://speech/v1", "model", "old-key", {"hosts": {"Presenter": "old"}})
    old.save(tmp_path, CompatibleTTS())
    new = old.updated({"api_key": "new-key", "assignments": {"hosts": {"Presenter": "new"}}})
    write = tts_settings._write

    def fail_settings(path, data):
        if path.name == "tts_settings.json":
            raise OSError("disk full")
        write(path, data)

    monkeypatch.setattr(tts_settings, "_write", fail_settings)
    with pytest.raises(OSError):
        new.save(tmp_path, old)
    loaded = CompatibleTTS.load(tmp_path)
    assert loaded.api_key == "old-key"
    assert loaded.assignments["hosts"]["Presenter"] == "old"


def test_disable_preserves_assignments():
    config = cast()
    settings = CompatibleTTS("http://speech/v1", "model", "", {"hosts": {"Presenter": "voice-a"}})
    apply_settings(config, settings)
    disabled = settings.updated({"endpoint": "", "model": ""})
    apply_settings(config, disabled)
    assert config.hosts[0].engine == "edge"
    assert public_settings(config)["characters"][0]["voice"] == "voice-a"
    apply_settings(config, disabled.updated({"endpoint": "http://other/v1", "model": "tts"}))
    assert config.hosts[0].engine == "openai_compatible"
    assert config.hosts[0].voice == "voice-a"


@pytest.mark.requires_ffmpeg
@pytest.mark.asyncio
async def test_compatible_render_normalizes_audio_and_cleans_failed_response(tmp_path, monkeypatch):
    import subprocess

    # Synthetic test signal only; the server's MP3 response goes through the
    # actual station audio pipeline, not a normalization mock.
    fixture = tmp_path / "response.mp3"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-y", str(fixture)],
        check=True,
        timeout=20,
    )
    settings = CompatibleTTS("http://speech/v1", "model")
    output = tmp_path / "render.mp3"
    monkeypatch.setattr(tts, "compatible_speech", AsyncMock(return_value=fixture.read_bytes()))
    assert await tts.synthesize_compatible(settings, "Hello", "voice", output) == output
    assert output.stat().st_size > 0
    assert not output.with_suffix(".raw.mp3").exists()
    monkeypatch.setattr(tts, "compatible_speech", AsyncMock(return_value=b'{"error":"bad response"}'))
    with pytest.raises(subprocess.CalledProcessError):
        await tts.synthesize_compatible(settings, "Hello", "voice", output)
    assert not output.exists()
    assert not output.with_suffix(".raw.mp3").exists()


def test_environment_connection_preserves_saved_configuration(tmp_path, monkeypatch):
    saved = CompatibleTTS("http://saved/v1", "saved-model", "saved-key", {"hosts": {"Presenter": "voice-a"}})
    saved.save(tmp_path, CompatibleTTS())
    monkeypatch.setenv("OPENAI_COMPATIBLE_TTS_URL", "http://override/v1")
    monkeypatch.setenv("OPENAI_COMPATIBLE_TTS_MODEL", "override-model")
    monkeypatch.setenv("OPENAI_COMPATIBLE_TTS_API_KEY", "environment-key")
    config = cast()
    apply_settings(config, CompatibleTTS.load(tmp_path))
    assert config.compatible_tts.endpoint == "http://override/v1"
    assert config.compatible_tts.model == "override-model"
    assert config.compatible_tts.api_key == "environment-key"
    assert config.hosts[0].voice == "voice-a"
    assert public_settings(config)["environment_fields"] == ["api_key", "endpoint", "model"]
    assert "environment-key" not in json.dumps(public_settings(config))
    previous = config.compatible_tts_saved
    updated = previous.operator_update({"assignments": {"hosts": {"Presenter": "voice-b"}}})
    updated.save(tmp_path, previous)
    restored = CompatibleTTS.load(tmp_path)
    assert (restored.endpoint, restored.model, restored.api_key) == ("http://saved/v1", "saved-model", "saved-key")
    assert restored.assignments["hosts"]["Presenter"] == "voice-b"
    assert "environment-key" not in (tmp_path / "tts_secrets.json").read_text()


def test_environment_url_never_reuses_saved_key_for_another_server(monkeypatch):
    saved = CompatibleTTS("http://saved/v1", "model", "saved-key")
    monkeypatch.setenv("OPENAI_COMPATIBLE_TTS_URL", "http://different/v1")
    assert saved.with_environment().api_key == ""
    with pytest.raises(ValueError, match="managed by environment"):
        saved.operator_update({"api_key": "new-key"})
    monkeypatch.setenv("OPENAI_COMPATIBLE_TTS_API_KEY", "")
    assert saved.with_environment().api_key == ""


def test_partial_saved_connection_and_invalid_overrides_keep_assignments(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_COMPATIBLE_TTS_URL", "http://speech/v1")
    saved = CompatibleTTS().operator_update({"model": "model", "assignments": {"hosts": {"Presenter": "voice-a"}}})
    saved.save(tmp_path, CompatibleTTS())
    assert CompatibleTTS.load(tmp_path).with_environment().model == "model"
    monkeypatch.delenv("OPENAI_COMPATIBLE_TTS_URL")
    config = cast()
    apply_settings(config, CompatibleTTS.load(tmp_path))
    assert config.hosts[0].engine == "edge"
    assert public_settings(config)["characters"][0]["voice"] == "voice-a"
    assert public_settings(config)["configuration_error"]
    assert public_settings(config)["model"] == "model"
    monkeypatch.setenv("OPENAI_COMPATIBLE_TTS_API_KEY", "deployment-key")
    with pytest.raises(ValueError, match="requires OPENAI_COMPATIBLE_TTS_URL"):
        saved.with_environment()


def test_environment_model_only_and_explicit_disable(monkeypatch):
    saved = CompatibleTTS("http://speech/v1", "saved-model", "saved-key", {"hosts": {"Presenter": "voice"}})
    monkeypatch.setenv("OPENAI_COMPATIBLE_TTS_MODEL", "new-model")
    assert saved.with_environment().model == "new-model"
    assert saved.with_environment().api_key == "saved-key"
    monkeypatch.setenv("OPENAI_COMPATIBLE_TTS_URL", "")
    monkeypatch.setenv("OPENAI_COMPATIBLE_TTS_MODEL", "")
    config = cast()
    apply_settings(config, saved)
    assert config.compatible_tts.endpoint == ""
    assert config.compatible_tts.api_key == ""
    assert config.hosts[0].engine == "edge"
    assert config.compatible_tts_saved.api_key == "saved-key"
    assert public_settings(config)["characters"][0]["voice"] == "voice"
