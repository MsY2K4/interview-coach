"""All calls to outside services: the AI models and text-to-speech."""
import asyncio
import os

import httpx

GEMINI_MODEL = "gemini-3.1-flash-lite"
OPENROUTER = "https://openrouter.ai/api/v1"
VOICES = {"English": "en-US-AndrewNeural", "French": "fr-FR-DeniseNeural", "Arabic": "ar-SA-HamedNeural"}
LANG_CODES = {"English": "en", "French": "fr", "Arabic": "ar"}
RETRY = {429, 500, 502, 503}


class AIError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def provider() -> str:
    return os.getenv("PROVIDER", "gemini")


def gemini_key() -> str | None:
    """Only Gemini can hear audio for free, so voice calls use it with either provider."""
    return os.getenv("API_KEY") if provider() == "gemini" else os.getenv("GEMINI_API_KEY")


async def post(url: str, headers: dict, payload: dict) -> httpx.Response:
    """POST with one retry: free endpoints often answer 429 or 503 for a moment."""
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            res = await client.post(url, headers=headers, json=payload)
            if res.status_code in RETRY:
                wait = res.headers.get("retry-after", "")
                await asyncio.sleep(min(int(wait), 8) if wait.isdigit() else 2)
                res = await client.post(url, headers=headers, json=payload)
    except httpx.HTTPError:
        raise AIError(502, "Could not reach the AI service. Try again.")
    if res.is_error:
        try:
            message = res.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            message = "AI request failed."
        raise AIError(res.status_code, message)
    return res


async def gemini(key: str, model: str, prompt: str, audio: str | None, json_mode: bool) -> str:
    parts = [{"text": prompt}]
    payload = {"contents": [{"parts": parts}]}
    if audio:
        parts.append({"inline_data": {"mime_type": "audio/wav", "data": audio}})
    if audio or json_mode:
        payload["generationConfig"] = {"responseMimeType": "application/json"}
    res = await post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                     {"x-goog-api-key": key}, payload)
    return "".join(p.get("text", "") for p in res.json()["candidates"][0]["content"]["parts"]
                   if not p.get("thought"))


async def generate(prompt: str, audio: str | None = None, json_mode: bool = False) -> str:
    direct = provider() == "gemini" or audio is not None
    key = gemini_key() if direct else os.getenv("API_KEY")
    if not key:
        name = "GEMINI_API_KEY" if audio and provider() != "gemini" else "API_KEY"
        raise AIError(500, f"Set {name} in the .env file and restart.")
    backup_model = os.getenv("GEMINI_MODEL", GEMINI_MODEL)
    try:
        if direct:
            model = os.getenv("MODEL", GEMINI_MODEL) if provider() == "gemini" else backup_model
            text = await gemini(key, model, prompt, audio, json_mode)
        else:
            try:
                res = await post(f"{OPENROUTER}/chat/completions", {"Authorization": f"Bearer {key}"},
                                 {"model": os.getenv("MODEL", "google/gemma-4-31b-it:free"),
                                  "messages": [{"role": "user", "content": prompt}]})
                text = res.json()["choices"][0]["message"]["content"]
            except AIError as e:
                backup = gemini_key()
                if not backup or e.status not in RETRY:
                    raise
                text = await gemini(backup, backup_model, prompt, None, json_mode)
    except (ValueError, KeyError, IndexError, TypeError):
        text = None
    if not text:
        raise AIError(502, "The AI service gave no usable answer. Try again.")
    return text


async def speak(text: str, language: str) -> bytes:
    """MP3 from edge-tts: free, no key, unofficial. The browser voice is the fallback."""
    try:
        import edge_tts

        voice = os.getenv("VOICE_" + LANG_CODES[language].upper(), VOICES[language])
        audio = b""
        async with asyncio.timeout(15):
            async for chunk in edge_tts.Communicate(text, voice).stream():
                if chunk["type"] == "audio":
                    audio += chunk["data"]
    except Exception:
        raise AIError(503, "Speech service unavailable.")
    if not audio:
        raise AIError(503, "Speech service unavailable.")
    return audio
