"""Settings, read from app/.env (a variable already set in the environment wins)."""
import os
import re

_HERE = os.path.dirname(os.path.abspath(__file__))
_ENV = os.path.join(_HERE, ".env")
if os.path.exists(_ENV):
    for _line in open(_ENV, encoding="utf-8-sig"):
        _key, _eq, _val = _line.strip().partition("=")
        if _eq and not _key.startswith("#") and _val.strip():
            os.environ.setdefault(_key.strip(), _val.strip())

DATA_DIR = os.environ.get("DATA_DIR", os.path.join(_HERE, "..", "data"))
TODAY = os.environ.get("SCENARIO_DATE", "2026-12-18")  # DATA.md: treat "today" as 18 December 2026

# OCR, vision and audio run on the laptop (python -m app.ingest). On the server they run only if
# a file is missing from the cache and the tools are installed.
ALLOW_EXPENSIVE_PARSING = os.environ.get("ALLOW_EXPENSIVE_PARSING", "0" if os.environ.get("VERCEL") else "1") == "1"

DEFAULT_CHAIN = ",".join([
    "https://openrouter.ai/api/v1|nvidia/nemotron-3-ultra-550b-a55b:free|OPENROUTER_API_KEY",
    "https://openrouter.ai/api/v1|nvidia/nemotron-3.5-super-vl:free|OPENROUTER_API_KEY",
    "https://openrouter.ai/api/v1|z-ai/glm-5.3:free|OPENROUTER_API_KEY",
    "https://openrouter.ai/api/v1|google/gemma-4-31b-it:free|OPENROUTER_API_KEY",
    # Independent free quotas, used when OpenRouter's daily free cap is spent. Skipped while the key is empty.
    "https://api.groq.com/openai/v1|openai/gpt-oss-120b|GROQ_API_KEY",
    "https://api.groq.com/openai/v1|llama-3.3-70b-versatile|GROQ_API_KEY",
    "https://generativelanguage.googleapis.com/v1beta/openai|gemini-2.5-flash|GEMINI_API_KEY",
])
LLM_CHAIN = [m.split("|") for m in os.environ.get("LLM_CHAIN", DEFAULT_CHAIN).split(",") if m.count("|") == 2]
VISION_MODELS = os.environ.get("VISION_MODELS", "nvidia/nemotron-3.5-super-vl:free,google/gemma-4-31b-it:free,google/gemma-4-26b-a4b-it:free").split(",")


def _password_candidates():
    """Passwords quoted in the data room's own IT records, for files LaneSure stores protected (manual 10.4)."""
    found = []
    root = os.path.join(DATA_DIR, "documents")
    for dirpath, _, files in os.walk(root):
        for f in files:
            if f.lower().endswith((".csv", ".md", ".txt")):
                try:
                    data = open(os.path.join(dirpath, f), "rb").read()
                except OSError:
                    continue
                try:
                    raw = data.decode("utf-8")
                except UnicodeDecodeError:
                    raw = data.decode("cp1252", "replace")
                if "password" in raw.lower():
                    found += re.findall(r"[Pp]assword[^\n]{0,80}?[\"“']([^\"”'\s]{4,40})[\"”']", raw)
    return found


PASSWORD_CANDIDATES = _password_candidates()
