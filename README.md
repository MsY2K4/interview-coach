# Interview coach

Upload your CV and a job description, get a tailored CV and cover letter as Word files, practise a timed voice interview, and receive feedback with a 2-week plan.

**Stack:** Python, FastAPI, SQLite, vanilla JavaScript, Gemini or OpenRouter (free Gemma), edge-tts. English, French and Arabic.

## Run
    python -m venv .venv
    source .venv/bin/activate      # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    cp .env.example .env           # then add your API key
    uvicorn app:app --reload

Open http://localhost:8000. Voice calls need a Gemini key: `API_KEY` with `PROVIDER=gemini`, or `GEMINI_API_KEY` with OpenRouter.

## Voice
| Step | `PROVIDER=gemini` | `PROVIDER=openrouter` |
|---|---|---|
| Listening | audio goes to Gemini | audio goes to Gemini (browser speech recognition if there is no Gemini key) |
| Question | Gemini (same request) | Gemini (same request) |
| Speaking | edge-tts, browser voice if it fails | same |

One answer costs one AI request. OpenRouter's free models allow about 20 requests a minute and 50 a day
for an account that has bought less than $10 of credits (checked December 2026).

With `ELEVENLABS_API_KEY` set, ElevenLabs is the interviewer voice. `STT=elevenlabs` also uses it to transcribe.
If either fails, the app uses edge-tts or Gemini instead. Step timings show under the call.

## Feedback
Five criteria scored 1 to 5 in `rubric.py`; the mark out of 10 is computed by the app, not the model.

## Test
    pytest

## Layout
- `app.py`: API, AI calls, interview history
- `providers.py`: text model, speech-to-text, text-to-speech
- `rubric.py`: scoring criteria and report
- `documents.py`: reads CVs, writes Word files
- `static/index.html`: screen, microphone, timer

## Privacy and limits
CVs and call recordings are sent to your AI provider; free tiers may log them or use them to improve models.
Browser speech recognition may send your voice to the browser maker. edge-tts sends the interviewer's
questions to Microsoft; it is an unofficial client and can stop working.
There are no user accounts: run it for yourself. Add login and rate limits before putting it online.
