"""LLM access: a fallback chain of free OpenRouter models, with retries on rate limits and a prompt cache.

Only model IDs ending in ':free' are used (brief rule 2). Arithmetic never goes to the model.
"""
import base64
import hashlib
import json
import os
import re
import time

from . import config

_CACHE_PATH = os.path.join("/tmp" if os.environ.get("VERCEL") else os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache"), "llm_cache.json")
try:
    _CACHE = json.load(open(_CACHE_PATH, encoding="utf-8"))
except Exception:
    _CACHE = {}


def _save():
    try:
        os.makedirs(os.path.dirname(_CACHE_PATH), exist_ok=True)
        json.dump(_CACHE, open(_CACHE_PATH, "w", encoding="utf-8"), ensure_ascii=False)
    except OSError:
        pass


def _client(base_url, key_env, timeout=45):
    from openai import OpenAI
    key = os.environ.get(key_env, "") if key_env != "NONE" else "none"
    return OpenAI(base_url=base_url, api_key=key or "missing", timeout=timeout, max_retries=0)


def chat(system, user, max_tokens=2500, deadline=48.0, use_cache=True):
    """Return the first model's text reply, trying each model in turn. None when every model fails."""
    if os.environ.get("LLM_MOCK"):
        return None
    key = hashlib.sha256(f"{system}\n\n{user}".encode()).hexdigest()
    if use_cache and key in _CACHE:
        return _CACHE[key]
    start = time.time()
    for attempt in range(2):
        for base_url, model, key_env in config.LLM_CHAIN:
            if key_env != "NONE" and not os.environ.get(key_env):
                continue
            left = deadline - (time.time() - start)
            if left < 5:
                return None
            try:
                out = _client(base_url, key_env, timeout=min(left, 25)).chat.completions.create(
                    model=model, max_tokens=max_tokens, temperature=0,
                    extra_body={"reasoning": {"effort": "low", "exclude": True}},
                    messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
                text = (out.choices[0].message.content or "").strip()
                if text:
                    _CACHE[key] = text
                    _save()
                    return text
            except Exception as e:  # noqa: BLE001 - try the next model
                print(f"llm {model}: {type(e).__name__}: {str(e)[:120]}")
        time.sleep(2)
    return None


def _parse_json(text):
    text = re.sub(r"^```(?:json)?|```$", "", (text or "").strip(), flags=re.M)
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        try:
            return json.loads(re.sub(r",\s*([}\]])", r"\1", m.group(0)))
        except json.JSONDecodeError:
            return None


def chat_json(system, user, **kw):
    """chat() and parse the first JSON object in the reply. A reply that is not JSON is not cached, and is retried once."""
    start = time.time()
    budget = kw.pop("deadline", 48.0)
    for attempt in range(2):
        left = budget - (time.time() - start)
        if left < 8:
            return None
        text = chat(system, user if attempt == 0 else user + "\n\nReply with ONE valid JSON object only, no other text.",
                    deadline=left if attempt else min(left, 34.0), **kw)
        out = _parse_json(text)
        if out is not None:
            return out
        key = hashlib.sha256(f"{system}\n\n{user}".encode()).hexdigest()
        _CACHE.pop(key, None)
    return None


def vision(png_bytes, prompt, tries=3):
    """Read an image with a free vision model. Retries through per-minute rate limits."""
    b64 = base64.b64encode(png_bytes).decode()
    mime = "image/jpeg" if png_bytes[:3] == b"\xff\xd8\xff" else "image/png"
    for i in range(tries):
        for model in config.VISION_MODELS:
            try:
                out = _client("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", timeout=120).chat.completions.create(
                    model=model, max_tokens=3000, temperature=0,
                    extra_body={"reasoning": {"effort": "low", "exclude": True}},
                    messages=[{"role": "user", "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}]}])
                text = (out.choices[0].message.content or "").strip()
                if text:
                    return text
            except Exception as e:  # noqa: BLE001
                print(f"vision {model}: {type(e).__name__}: {str(e)[:100]}")
        time.sleep(10)
    raise RuntimeError("no vision model answered")
