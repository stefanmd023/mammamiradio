"""OpenAI-compatible speech and optional voice discovery; no vendor assumptions."""

import asyncio
import json

import httpx

from mammamiradio.core.tts_settings import CompatibleTTS

_MAX_AUDIO = 10 * 1024 * 1024
_MAX_VOICES = 512 * 1024


async def _request(settings: CompatibleTTS, path, *, payload=None, limit):
    if settings is None or not settings.endpoint:
        raise ValueError("Configure the speech API first")
    headers = {"Authorization": f"Bearer {settings.api_key}"} if settings.api_key else {}
    async with asyncio.timeout(15):
        async with (
            httpx.AsyncClient(follow_redirects=False, timeout=12) as client,
            client.stream(
                "POST" if payload is not None else "GET",
                settings.endpoint + path,
                headers=headers,
                json=payload,
            ) as response,
        ):
            response.raise_for_status()
            result = bytearray()
            async for chunk in response.aiter_bytes():
                result.extend(chunk)
                if len(result) > limit:
                    raise ValueError("Speech API response too large")
            if not result:
                raise ValueError("Empty speech API response")
            return bytes(result)


async def speech(settings, text, voice):
    return await _request(
        settings,
        "/audio/speech",
        payload={
            "model": settings.model,
            "input": text,
            "voice": voice,
            "response_format": "mp3",
        },
        limit=_MAX_AUDIO,
    )


async def voices(settings):
    raw = json.loads(await _request(settings, "/audio/voices", limit=_MAX_VOICES))
    if not isinstance(raw, (list, dict)):
        raise ValueError("Invalid voice discovery response")
    entries = raw if isinstance(raw, list) else raw.get("voices", raw.get("data", []))
    if not isinstance(entries, list):
        raise ValueError("Voice discovery response is not a list")
    result = []
    for entry in entries:
        name = entry
        if isinstance(entry, dict):
            name = entry.get("id", entry.get("name"))
        if isinstance(name, str) and name and len(name) <= 256:
            result.append(name)
    if isinstance(raw, dict) and isinstance(raw.get("aliases"), dict):
        result.extend(name for name in raw["aliases"] if name and len(name) <= 256)
    return list(dict.fromkeys(result))
