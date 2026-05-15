"""Voice message transcription via Groq Whisper (OpenAI-compatible endpoint)."""

import logging
import os
from typing import Optional

import httpx

log = logging.getLogger("argus.voice")

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
GROQ_WHISPER_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
GROQ_MODEL = "whisper-large-v3-turbo"


def voice_enabled() -> bool:
    return bool(GROQ_API_KEY)


async def transcribe(audio_bytes: bytes, filename: str = "voice.ogg") -> Optional[str]:
    """Transcribe an audio blob via Groq. Returns None on failure."""
    if not GROQ_API_KEY:
        return None
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}"}
    files = {"file": (filename, audio_bytes, "audio/ogg")}
    data = {"model": GROQ_MODEL}
    async with httpx.AsyncClient(timeout=60) as client:
        try:
            r = await client.post(
                GROQ_WHISPER_URL, headers=headers, files=files, data=data
            )
            r.raise_for_status()
            text = (r.json().get("text") or "").strip()
            return text or None
        except httpx.HTTPError as e:
            log.warning("Groq transcription failed: %s", e)
            return None
