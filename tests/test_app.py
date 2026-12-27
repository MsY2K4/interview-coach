import io
import json
import sqlite3
from unittest.mock import ANY

import httpx
from docx import Document
from fastapi.testclient import TestClient

import app as coach
import documents
import providers
import rubric

client = TestClient(coach.app)


def test_docx_round_trip():
    for text in ["# Sara\n## Skills\n- Python", "# سارة\n- بايثون"]:
        doc = client.post("/api/docx", json={"text": text})
        assert doc.status_code == 200
        read = client.post("/api/cv", files={"file": ("cv.docx", doc.content)})
        assert text.splitlines()[0][2:] in read.json()["text"]


def test_rejects_bad_file():
    assert client.post("/api/cv", files={"file": ("cv.exe", b"x")}).status_code == 400


def test_history(tmp_path, monkeypatch):
    monkeypatch.setattr(coach, "DB", str(tmp_path / "t.db"))
    client.post("/api/sessions", json={"text": "7/10"})
    assert client.get("/api/sessions").json()[0]["report"] == "7/10"


def test_missing_key(monkeypatch):
    monkeypatch.delenv("API_KEY", raising=False)
    assert client.post("/api/ai", json={"prompt": "hi"}).status_code == 500


def test_feedback_is_scored_and_saved(tmp_path, monkeypatch):
    monkeypatch.setattr(coach, "DB", str(tmp_path / "t.db"))
    scores = {k: {"score": s, "why": "ok"} for k, s in zip(rubric.CRITERIA, [5, 4, 3, 2, 9])}

    async def fake(prompt, audio=None, json_mode=False):
        return "```json\n" + json.dumps({"scores": scores, "plan": ["practise"]}) + "\n```"

    monkeypatch.setattr(providers, "generate", fake)
    body = {"job": "j", "cv": "c", "transcript": "Candidate: hi", "language": "French"}
    res = client.post("/api/feedback", json=body).json()
    assert res["overall"] == 7.6  # the out-of-range 9 counts as 5
    assert "Note globale: 7.6/10" in res["report"]
    saved = client.get("/api/sessions").json()[0]
    assert saved["overall"] == 7.6 and saved["transcript"] == "Candidate: hi"
    assert saved["scores"]["clarity"] == 5


def test_unusable_feedback_is_kept_as_text():
    assert rubric.report("Good job {", "English") == ("Good job {", None, None)


def test_old_database_is_upgraded(tmp_path, monkeypatch):
    path = str(tmp_path / "old.db")
    with sqlite3.connect(path) as con:
        con.execute("CREATE TABLE sessions(id INTEGER PRIMARY KEY, "
                    "created TEXT DEFAULT CURRENT_TIMESTAMP, report TEXT)")
        con.execute("INSERT INTO sessions(report) VALUES ('old')")
    monkeypatch.setattr(coach, "DB", path)
    assert client.get("/api/sessions").json()[0] == {"created": ANY, "report": "old", "overall": None, "transcript": None, "scores": None}


def fake_http(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(providers.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler)))

    async def no_wait(seconds):
        pass

    monkeypatch.setattr(providers.asyncio, "sleep", no_wait)


def test_busy_free_model_is_retried_then_backed_up(monkeypatch):
    seen = []

    def handler(request):
        seen.append(request.url.host)
        if request.url.host == "openrouter.ai":
            return httpx.Response(429, json={"error": {"message": "busy"}})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "Hello"}]}}]})

    fake_http(monkeypatch, handler)
    monkeypatch.setenv("PROVIDER", "openrouter")
    monkeypatch.setenv("API_KEY", "k")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert client.post("/api/ai", json={"prompt": "hi"}).status_code == 429
    assert seen == ["openrouter.ai"] * 2
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    assert client.post("/api/ai", json={"prompt": "hi"}).json() == {"text": "Hello"}


def test_voice_uses_gemini_with_openrouter(monkeypatch):
    seen = []

    def handler(request):
        seen.append(request.url.host)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "{}"}]}}]})

    fake_http(monkeypatch, handler)
    monkeypatch.setenv("PROVIDER", "openrouter")
    monkeypatch.setenv("API_KEY", "k")
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    assert client.get("/api/config").json()["audio_direct"] is True
    assert client.post("/api/ai", json={"prompt": "hi", "audio": "AAAA"}).status_code == 200
    assert seen == ["generativelanguage.googleapis.com"]


def test_cv_keeps_its_layout():
    text = "# Sara A\nData analyst\nsara@x.com\n## Skills\nLanguages: Python\n### Intern | 2024\n> Python\n- Built it"
    doc = Document(io.BytesIO(documents.build_docx(text)))
    assert [p.text for p in doc.paragraphs] == [
        "Sara A", "Data analyst", "sara@x.com", "Skills", "Languages: Python", "Intern | 2024", "Python", "Built it"]
    assert doc.paragraphs[1].alignment == 1  # centred header


def test_elevenlabs_voice_and_transcript(monkeypatch):
    seen = []

    def handler(request):
        seen.append((request.url.path, request.headers["xi-api-key"], request.read()))
        if "speech-to-text" in request.url.path:
            return httpx.Response(200, json={"text": " I use Python "})
        return httpx.Response(200, content=b"mp3")

    fake_http(monkeypatch, handler)
    for name, value in (("ELEVENLABS_API_KEY", "e"), ("TTS", "elevenlabs"), ("STT", "elevenlabs")):
        monkeypatch.setenv(name, value)
    assert client.post("/api/tts", json={"text": "Hi", "language": "English"}).content == b"mp3"
    res = client.post("/api/stt", json={"audio": "AAAA", "language": "French"})
    assert res.json() == {"text": "I use Python"}
    assert seen[0][0].startswith("/v1/text-to-speech/")
    assert b"eleven_flash_v2_5" in seen[0][2]
    assert b"scribe_v3" in seen[1][2] and b"answer.wav" in seen[1][2]


def test_key_alone_selects_elevenlabs_voice_only(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "e")
    monkeypatch.delenv("TTS", raising=False)
    monkeypatch.delenv("STT", raising=False)
    assert providers.eleven_key("TTS") == "e" and providers.eleven_key("STT") is None
    monkeypatch.setenv("TTS", "edge")
    assert providers.eleven_key("TTS") is None
