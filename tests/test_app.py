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
    assert client.get("/api/sessions").json()[0]["overall"] == 7.6


def test_unusable_feedback_is_kept_as_text():
    assert rubric.report("Good job {", "English") == ("Good job {", None, None)


def test_old_database_is_upgraded(tmp_path, monkeypatch):
    path = str(tmp_path / "old.db")
    with sqlite3.connect(path) as con:
        con.execute("CREATE TABLE sessions(id INTEGER PRIMARY KEY, "
                    "created TEXT DEFAULT CURRENT_TIMESTAMP, report TEXT)")
        con.execute("INSERT INTO sessions(report) VALUES ('old')")
    monkeypatch.setattr(coach, "DB", path)
    assert client.get("/api/sessions").json()[0] == {"created": ANY, "report": "old", "overall": None}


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
