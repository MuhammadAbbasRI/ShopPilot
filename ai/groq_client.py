"""
ai/groq_client.py - the two Groq calls ShopPilot makes:
  chat_json()   an LLM answer as JSON (used by the parser)
  transcribe()  a voice note turned into text (Whisper)

Groq's API has the same shape as OpenAI's, so plain httpx is enough (no extra library).
Needs GROQ_API_KEY in the environment (Render: Environment tab, never in the repo).
"""
import json
import os

import httpx

BASE = "https://api.groq.com/openai/v1"
CHAT_MODEL = os.getenv("GROQ_CHAT_MODEL", "openai/gpt-oss-120b")
WHISPER_MODEL = os.getenv("GROQ_WHISPER_MODEL", "whisper-large-v3")
TIMEOUT = httpx.Timeout(60.0, connect=10.0)


class GroqError(RuntimeError):
    pass


def _key() -> str:
    key = os.getenv("GROQ_API_KEY", "")
    if not key:
        raise GroqError("GROQ_API_KEY is not set")
    return key


def chat_json(system: str, user: str) -> dict:
    """Ask the chat model and return its answer as a dict. Raises GroqError on failure."""
    body = {
        "model": CHAT_MODEL,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0,
        "response_format": {"type": "json_object"},
    }
    if CHAT_MODEL.startswith("openai/gpt-oss"):
        body["reasoning_effort"] = "low"          # fast answers; the task is simple extraction
    try:
        r = httpx.post(f"{BASE}/chat/completions", json=body, timeout=TIMEOUT,
                       headers={"Authorization": f"Bearer {_key()}"})
    except httpx.HTTPError as e:
        raise GroqError(f"Groq chat request failed: {e}") from e
    if r.status_code != 200:
        raise GroqError(f"Groq chat error {r.status_code}: {r.text[:300]}")
    content = r.json()["choices"][0]["message"].get("content") or ""
    try:
        return json.loads(content)
    except json.JSONDecodeError as e:
        raise GroqError(f"Groq answer was not JSON: {content[:200]}") from e


def transcribe(audio: bytes, filename: str = "voice.ogg", mime: str = "audio/ogg") -> str:
    """Turn a voice note into text (WhatsApp sends OGG/Opus, browsers WebM). Raises GroqError on failure."""
    prompt = ("Dukaan ka order, Urdu ya Roman Urdu mein: 2 darjan Samsung charger, "
              "ek Type-C cable, pankha, udhaar, Kamran bhai.")
    try:
        r = httpx.post(
            f"{BASE}/audio/transcriptions",
            headers={"Authorization": f"Bearer {_key()}"},
            data={"model": WHISPER_MODEL, "response_format": "json", "temperature": "0", "prompt": prompt},
            files={"file": (filename, audio, mime)},
            timeout=TIMEOUT,
        )
    except httpx.HTTPError as e:
        raise GroqError(f"Groq transcription request failed: {e}") from e
    if r.status_code != 200:
        raise GroqError(f"Groq transcription error {r.status_code}: {r.text[:300]}")
    return (r.json().get("text") or "").strip()
