"""Persistent, name-keyed overrides for an operator's compatible speech server."""

from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

ENGINE = "openai_compatible"
CATEGORIES = ("hosts", "ads", "sweeper")
log = logging.getLogger(__name__)
ENV_FIELDS = {
    "endpoint": "OPENAI_COMPATIBLE_TTS_URL",
    "model": "OPENAI_COMPATIBLE_TTS_MODEL",
    "api_key": "OPENAI_COMPATIBLE_TTS_API_KEY",
}


def environment_fields():
    fields = {field for field, variable in ENV_FIELDS.items() if variable in os.environ}
    # A UI-managed secret must not be persisted against a different, saved URL.
    if "endpoint" in fields:
        fields.add("api_key")
    return sorted(fields)


def _string(value, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError("Invalid text field")
    return value.strip()


def _endpoint(value):
    value = _string(value, 2048).rstrip("/")
    if not value:
        return ""
    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except ValueError:
        raise ValueError("Invalid HTTP(S) API base URL") from None
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or any(c.isspace() for c in value)
    ):
        raise ValueError("Enter an HTTP(S) API base URL without credentials, query or fragment")
    return value


def _write(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w") as file:
            json.dump(data, file, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


@dataclass
class CompatibleTTS:
    endpoint: str = ""
    model: str = ""
    api_key: str = field(default="", repr=False)
    assignments: dict = field(default_factory=dict)
    secret_id: str = field(default="", repr=False)

    @classmethod
    def load(cls, root: Path):
        try:
            raw = json.loads((root / "tts_settings.json").read_text())
            if not isinstance(raw, dict):
                raise ValueError("Invalid settings")
            result = cls().updated(raw, allow_partial=True)
            result.secret_id = _string(raw.get("secret_id", ""), 128)
            if result.secret_id:
                secrets = json.loads((root / "tts_secrets.json").read_text())
                result.api_key = _string(secrets[result.secret_id], 4096)
            return result
        except FileNotFoundError:
            return cls()
        except (ValueError, KeyError, TypeError, OSError):
            log.warning("Compatible TTS settings could not be loaded; retaining station defaults")
            return cls()

    def updated(self, body: dict, *, allow_partial=False):
        endpoint = _endpoint(body.get("endpoint", self.endpoint))
        model = _string(body.get("model", self.model), 256)
        if not allow_partial and bool(endpoint) != bool(model):
            raise ValueError("Set both the API base URL and model, or leave both blank")
        key = self.api_key if endpoint == self.endpoint else ""
        if "api_key" in body:
            key = _string(body["api_key"], 4096)
        maps = {category: dict(self.assignments.get(category, {})) for category in CATEGORIES}
        changes = body.get("assignments", {})
        if not isinstance(changes, dict) or set(changes) - set(CATEGORIES):
            raise ValueError("Invalid voice assignments")
        for category, entries in changes.items():
            if not isinstance(entries, dict):
                raise ValueError("Invalid voice assignments")
            for name, voice in entries.items():
                if not isinstance(name, str) or not name or len(name) > 256:
                    raise ValueError("Invalid character name")
                voice = _string(voice, 256)
                if voice:
                    maps[category][name] = voice
                else:
                    maps[category].pop(name, None)
        return CompatibleTTS(endpoint, model, key, maps)

    def with_environment(self, *, allow_partial=False):
        overrides = {field: os.environ[var] for field, var in ENV_FIELDS.items() if var in os.environ}
        if overrides.get("api_key", "").strip() and not overrides.get("endpoint", "").strip():
            raise ValueError("OPENAI_COMPATIBLE_TTS_API_KEY requires OPENAI_COMPATIBLE_TTS_URL")
        return self.updated(overrides, allow_partial=allow_partial)

    def operator_update(self, body):
        if set(body) & set(environment_fields()):
            raise ValueError("Connection fields managed by environment variables cannot be changed here")
        saved = self.updated(body, allow_partial=True)
        saved.with_environment()  # Validate the effective connection before persisting.
        return saved

    def save(self, root: Path, previous):
        # Write the new secret before committing its reference. Retain the old
        # referenced secret until the settings switch succeeds, even on failure.
        secret_path = root / "tts_secrets.json"
        secrets = {previous.secret_id: previous.api_key} if previous.secret_id else {}
        self.secret_id = uuid4().hex if self.api_key else ""
        if self.secret_id:
            secrets[self.secret_id] = self.api_key
            _write(secret_path, secrets)
        _write(
            root / "tts_settings.json",
            {
                "endpoint": self.endpoint,
                "model": self.model,
                "assignments": self.assignments,
                "secret_id": self.secret_id,
            },
        )
        try:
            if self.secret_id:
                _write(secret_path, {self.secret_id: self.api_key})
            else:
                secret_path.unlink(missing_ok=True)
        except OSError:
            log.warning("Could not prune old compatible TTS credentials")


def root_for(config):
    return config.cache_dir.parent


def _cast(config):
    for category, characters in (("hosts", config.hosts), ("ads", config.ads.voices)):
        for character in characters:
            yield category, character.name, character, ("engine", "voice", "edge_fallback_voice")
    yield (
        "sweeper",
        "Station announcer",
        config.sonic_brand,
        ("sweeper_engine", "sweeper_voice", "sweeper_edge_fallback_voice"),
    )


def apply_settings(config, settings):
    config.compatible_tts_saved = settings
    config.compatible_tts_error = ""
    try:
        settings = settings.with_environment(allow_partial=True)
        if bool(settings.endpoint) != bool(settings.model):
            config.compatible_tts_error = "Set both the API base URL and model, or leave both blank"
    except ValueError as exc:
        # Keep the saved voice mappings; an invalid deployment override must not
        # prevent startup or send speech to an unintended endpoint.
        config.compatible_tts_error = str(exc)
        log.warning("Compatible TTS configuration is invalid; retaining station defaults")
        settings = CompatibleTTS(assignments=settings.assignments)
    for category, name, obj, attrs in _cast(config):
        key = (category, name)
        defaults = config.tts_voice_defaults.setdefault(key, tuple(getattr(obj, a) for a in attrs))
        engine, voice, fallback = defaults
        override = settings.assignments.get(category, {}).get(name)
        if settings.endpoint and settings.model and override:
            engine, voice, fallback = ENGINE, override, voice if engine == "edge" else fallback
        for attr, value in zip(attrs, (engine, voice, fallback), strict=True):
            setattr(obj, attr, value)
    config.compatible_tts = settings


def public_settings(config):
    settings = config.compatible_tts
    rows = []
    for category, name, obj, attrs in _cast(config):
        engine, voice, _ = config.tts_voice_defaults.get((category, name), tuple(getattr(obj, a) for a in attrs))
        rows.append(
            {
                "category": category,
                "name": name,
                "default_engine": engine,
                "default_voice": voice,
                "voice": settings.assignments.get(category, {}).get(name, ""),
            }
        )
    return {
        "endpoint": settings.endpoint,
        "model": settings.model,
        "has_api_key": bool(settings.api_key),
        "environment_fields": environment_fields(),
        "configuration_error": getattr(config, "compatible_tts_error", ""),
        "characters": rows,
    }
