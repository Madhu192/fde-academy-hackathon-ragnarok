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


@app.middleware("http")
async def restore_path(request, call_next):
    """On Vercel every path is rewritten to the one function (/api/index?__path=/original). Put the original path
    back so /ask, /docs and / route as they do on a laptop."""
    scope = request.scope
    path = scope.get("path", "")
    if path.startswith("/api/index"):
        from urllib.parse import parse_qsl, urlencode
        query = parse_qsl(scope.get("query_string", b"").decode(), keep_blank_values=True)
        original = next((v for k, v in query if k == "__path"), None)
        rest = [(k, v) for k, v in query if k != "__path"]
        new_path = original if original is not None else (path[len("/api/index"):] or "/")
        new_path = "/" + new_path.lstrip("/")
        scope["path"] = new_path
        scope["raw_path"] = new_path.encode()
        scope["query_string"] = urlencode(rest).encode()
    return await call_next(request)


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
    # Whether each provider key is set (true/false only, never the value), to diagnose a deploy without a key.
    keys = {k: bool(os.environ.get(k)) for k in ("OPENROUTER_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY")}
    return {"ok": True, "chunks": len(ASSISTANT.chunks), "model_keys_set": keys}


@app.get("/", response_class=HTMLResponse)
def home():
    page = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "index.html")
    if os.path.exists(page):
        return FileResponse(page)
    return HTMLResponse('<p>LaneSure claims-desk assistant. Try <a href="/docs">/docs</a>.</p>')


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
