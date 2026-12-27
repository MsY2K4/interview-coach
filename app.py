import json
import os
import sqlite3
from contextlib import closing
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Response, UploadFile
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import documents
import providers
import rubric

load_dotenv()
app = FastAPI(title="Interview coach")
DB = os.getenv("DB_PATH", "coach.db")
MAX_UPLOAD = 5 * 1024 * 1024


Language = Literal["English", "French", "Arabic"]


@app.exception_handler(providers.AIError)
async def ai_error(request, e: providers.AIError):
    return JSONResponse({"detail": e.message}, status_code=e.status)


class Prompt(BaseModel):
    prompt: str = Field(max_length=100_000)
    audio: str | None = Field(None, max_length=30_000_000)  # base64 WAV
    fast: bool = False  # live call: prefer the quicker model


class Text(BaseModel):
    text: str = Field(max_length=50_000)


class Audio(BaseModel):
    audio: str = Field(max_length=30_000_000)  # base64 WAV
    language: Language


class Speech(BaseModel):
    text: str = Field(min_length=1, max_length=2_000)
    language: Language


class Interview(BaseModel):
    job: str = Field(max_length=30_000)
    cv: str = Field(max_length=30_000)
    transcript: str = Field(min_length=1, max_length=60_000)
    language: Language


def db():
    con = sqlite3.connect(DB)
    con.execute("CREATE TABLE IF NOT EXISTS sessions(id INTEGER PRIMARY KEY, "
                "created TEXT DEFAULT CURRENT_TIMESTAMP, report TEXT)")
    # databases from the first version have no score columns
    have = {row[1] for row in con.execute("PRAGMA table_info(sessions)")}
    for column, kind in (("scores", "TEXT"), ("overall", "REAL"), ("transcript", "TEXT")):
        if column not in have:
            con.execute(f"ALTER TABLE sessions ADD COLUMN {column} {kind}")
    return con


def store(report: str, scores: dict | None = None, overall: float | None = None,
          transcript: str | None = None):
    with closing(db()) as con, con:
        con.execute("INSERT INTO sessions(report, scores, overall, transcript) VALUES (?, ?, ?, ?)",
                    (report, scores and json.dumps(scores), overall, transcript))


@app.get("/api/config")
def config():
    stt = bool(providers.eleven_key("STT"))
    return {"audio_direct": bool(providers.gemini_key()), "server_stt": stt,
            "server_tts": os.getenv("TTS", "edge") in ("edge", "elevenlabs")}


@app.post("/api/ai")
async def ai(body: Prompt):
    return {"text": await providers.generate(body.prompt, body.audio, fast=body.fast)}


@app.post("/api/stt")
async def stt(body: Audio):
    return {"text": await providers.transcribe(body.audio, body.language)}


@app.post("/api/tts")
async def tts(body: Speech):
    return Response(await providers.speak(body.text, body.language), media_type="audio/mpeg")


@app.post("/api/feedback")
async def feedback(body: Interview):
    answer = await providers.generate(
        rubric.prompt(body.job, body.cv, body.language, body.transcript), json_mode=True)
    report, scores, overall = rubric.report(answer, body.language)
    store(report, scores, overall, body.transcript)
    return {"report": report, "overall": overall}


@app.post("/api/cv")
def read_cv(file: UploadFile):
    data = file.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "The file is over 5 MB.")
    try:
        return {"text": documents.extract_text(file.filename or "", data)}
    except Exception as e:
        raise HTTPException(400, f"Could not read this file: {e}")


@app.post("/api/docx")
def make_docx(body: Text):
    return Response(documents.build_docx(body.text),
                    media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@app.post("/api/sessions")
def save_session(body: Text):
    store(body.text)
    return {"ok": True}


@app.get("/api/sessions")
def sessions():
    with closing(db()) as con:
        rows = con.execute("SELECT created, report, overall, transcript, scores FROM sessions ORDER BY id DESC LIMIT 20").fetchall()
    return [{"created": c, "report": r, "overall": o, "transcript": t, "scores": s and json.loads(s)}
            for c, r, o, t, s in rows]


app.mount("/", StaticFiles(directory=os.path.join(os.path.dirname(__file__), "static"), html=True))
