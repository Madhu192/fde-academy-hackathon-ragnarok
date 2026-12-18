"""RAGnarök claims-desk assistant: POST /ask (contract in hackathon/API.md).

Run (from the repository folder):
       pip install -r requirements.txt
       cp app/.env.example app/.env        then paste a free OpenRouter key into app/.env
       python app/app.py                   (or: uvicorn app.app:app --port 8000)
Test:  python tools/runner.py --url http://127.0.0.1:8000/ask --questions scenarios/questions.jsonl --out answers.jsonl
       python tools/score.py --scorecard SCORECARD.md
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi import FastAPI  # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from app.assistant import Assistant  # noqa: E402

ASSISTANT = Assistant()
app = FastAPI(title="LaneSure claims-desk assistant (RAGnarök)")


class User(BaseModel):
    id: str
    role: str


class Ask(BaseModel):
    question: str
    user: User
    conversation_id: str | None = None


@app.post("/ask")
def ask(req: Ask):
    return ASSISTANT.ask(req.question, req.user.model_dump(), req.conversation_id)


@app.get("/healthz")
def healthz():
    return {"ok": True, "chunks": len(ASSISTANT.chunks)}


@app.get("/", response_class=HTMLResponse)
def home():
    page = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "index.html")
    if os.path.exists(page):
        return FileResponse(page)
    return HTMLResponse('<p>LaneSure claims-desk assistant. Try <a href="/docs">/docs</a>.</p>')


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
