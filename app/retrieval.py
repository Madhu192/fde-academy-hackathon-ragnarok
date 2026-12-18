"""Hybrid retrieval: BM25 + dense vectors (fastembed, BGE-small), fused with Reciprocal Rank Fusion.

Metadata filters run BEFORE ranking: drafts, archive copies, tracked-change proposals, other insurers' papers
and unreadable files never reach the answer writer, and restricted files (SIU) reach only Claims Managers.
"""
import hashlib
import json
import os
import re

import numpy as np
from rank_bm25 import BM25Okapi

EMBED_BACKEND = os.environ.get("EMBED_BACKEND", "openrouter")  # "openrouter" (free API, nothing to bundle) or "fastembed" (local ONNX)
EMBED_MODEL = os.environ.get("EMBED_MODEL", "nvidia/nemotron-3.5-embed-1b:free" if EMBED_BACKEND == "openrouter" else "BAAI/bge-small-en-v1.5")
_VEC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache")

STOP = set("the a an of to in on for and or is are be by with what how much many does do i my me it this that at as from under".split())

# Words people use for the same idea, so a question in different words finds the clause (scenario F5 style).
SYNONYMS = {
    "rc": "registration certificate", "lost": "lost damaged cannot be produced", "zero": "nil",
    "zd": "nil depreciation", "dep": "depreciation", "tow": "towing", "towed": "towing", "flatbed": "towing",
    "hauled": "towing", "report": "intimate intimation", "reported": "intimated", "inform": "intimate",
    "bonus": "ncb", "garage": "garage network cashless", "katega": "depreciation", "kitna": "how much",
    "tyre": "tyres tubes batteries", "approve": "approval authority", "deadline": "time limit",
    "tell": "intimate", "notify": "intimate", "accident": "loss", "windscreen": "glass windshield",
    "sign": "approve", "contract": "wording", "loan": "financier", "bank": "financier", "suv": "engine capacity cc",
    "tier": "city tier", "discount": "ncb bonus", "court": "legal action", "photos": "photographs",
}


def tokens(text):
    # OCR breaks reference numbers across lines ("CL-\n26-0001886"); rejoin them so the number is one token.
    text = re.sub(r"\b([A-Z]{2,4}-)\s+(\d)", r"\1\2", text)
    toks = [t for t in re.findall(r"[a-z0-9]+(?:[-./][a-z0-9]+)*", text.lower()) if t not in STOP]
    out = []
    for t in toks:
        out.append(t)
        if t in SYNONYMS:
            out += SYNONYMS[t].split()
    return out


class Retriever:
    def __init__(self, chunks):
        self.chunks = chunks
        self.docs = [f"{c['file']} {c['locator']} {c['text']}" for c in chunks]
        self.bm25 = BM25Okapi([tokens(d) for d in self.docs])
        self.model = None
        self.vecs = self._vectors()

    def _embedder(self):
        if self.model is None:
            from fastembed import TextEmbedding
            self.model = TextEmbedding(EMBED_MODEL, cache_dir=os.environ.get("FASTEMBED_CACHE", os.path.join("/tmp", "fastembed")))
        return self.model

    def embed(self, texts, query=False, timeout=60):
        """Vectors for texts, from the configured backend."""
        if EMBED_BACKEND == "fastembed":
            m = self._embedder()
            return np.array(list(m.query_embed(texts) if query else m.embed(texts)), dtype=np.float32)
        from .llm import embed_api
        out = []
        for i in range(0, len(texts), 64):
            for attempt in range(6 if len(texts) > 1 else 1):
                try:
                    out += embed_api(EMBED_MODEL, texts[i:i + 64], timeout=timeout)
                    break
                except Exception:  # noqa: BLE001 - batch build on the laptop: wait out the per-minute limit
                    if attempt == 5 or len(texts) == 1:
                        raise
                    import time
                    time.sleep(10)
        return np.array(out, dtype=np.float32)

    def query_vector(self, q):
        if q not in self._qcache:
            try:
                v = self.embed([q], query=True, timeout=8)[0]
            except Exception:  # noqa: BLE001 - one retry through a per-minute limit, then the caller falls back to BM25
                import time
                time.sleep(2)
                v = self.embed([q], query=True, timeout=8)[0]
            self._qcache[q] = v / (np.linalg.norm(v) + 1e-9)
        return self._qcache[q]

    def _vectors(self):
        self._qcache = {}
        key = hashlib.sha256((EMBED_MODEL + json.dumps(self.docs)).encode()).hexdigest()[:16]
        path = os.path.join(_VEC_DIR, f"vectors_{key}.npy")
        if os.path.exists(path):
            return np.load(path)
        try:
            vecs = self.embed([d[:2000] for d in self.docs])
        except Exception as e:  # noqa: BLE001 - BM25 alone still works
            print(f"embeddings unavailable ({type(e).__name__}: {e}); BM25 only")
            return None
        vecs /= np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-9
        try:
            os.makedirs(_VEC_DIR, exist_ok=True)
            np.save(path, vecs)
        except OSError:
            pass
        return vecs

    def allowed(self, c, role, include=()):
        if c["status"] not in ("in_force",) and c["status"] not in include:
            return False
        if c.get("restricted") and c["restricted"] != role:
            return False
        return True

    def search(self, query, role="claims_executive", k=8, include=(), where=None):
        """Top-k chunks for the query among the chunks this role may see. `where` is an extra filter."""
        idx = [i for i, c in enumerate(self.chunks) if self.allowed(c, role, include) and (where is None or where(c))]
        if not idx:
            return []
        bm = self.bm25.get_scores(tokens(query))
        bm_rank = sorted(idx, key=lambda i: -bm[i])
        fused = {}
        for r, i in enumerate(bm_rank[:50]):
            fused[i] = fused.get(i, 0) + 1 / (60 + r)
        if self.vecs is not None:
            try:
                sims = self.vecs[idx] @ self.query_vector(query)
                for r, j in enumerate(np.argsort(-sims)[:50]):
                    fused[idx[j]] = fused.get(idx[j], 0) + 1 / (60 + r)
            except Exception as e:  # noqa: BLE001
                print(f"dense search failed: {e}")
        # Authority breaks near-ties: the wording beats the manual, which beats the FAQ (manual 2.1).
        ranked = sorted(fused, key=lambda i: -(fused[i] + 0.0004 * self.chunks[i]["authority"]))
        # Diversity: bulletins repeat the same reminders week after week; keep at most two, so they cannot
        # crowd out the clause that decides the answer.
        out, bulletins = [], 0
        for i in ranked:
            c = self.chunks[i]
            if c["doc_type"] == "bulletin":
                if bulletins >= 2 and not re.search(r"\bG-\d{3}\b", query):
                    continue
                bulletins += 1
            out.append(c)
            if len(out) == k:
                break
        return out

    def mentioning(self, pattern, role="claims_executive", include=("unreadable",)):
        """Every chunk whose text names a claim, survey or policy number: the claim file."""
        rx = re.compile(pattern, re.I)
        return [c for c in self.chunks if self.allowed(c, role, include) and (rx.search(c["text"]) or rx.search(c["file"]))]
