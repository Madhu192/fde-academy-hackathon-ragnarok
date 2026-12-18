"""Retrieval recall@1/@5/@8 on our own reworded questions (eval/our_questions.jsonl), for several retrieval settings.

A question counts as a hit when one of its expected (file, locator) pairs is among the top-k chunks.
Run from the repository folder:  python eval/recall.py   (EMBED_BACKEND=fastembed for the local model)
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("ALLOW_EXPENSIVE_PARSING", "0")

import numpy as np  # noqa: E402

from app.assistant import Assistant  # noqa: E402

A = Assistant()
R = A.ret
QS = [json.loads(l) for l in open(os.path.join(os.path.dirname(__file__), "our_questions.jsonl"))]


def hit(chunks, expect):
    return any(any(f.lower() in c["file"].lower() and loc.lower() in c["locator"].lower() for f, loc in expect) for c in chunks)


def bm25_only(q, k, filtered):
    idx = [i for i, c in enumerate(R.chunks) if (not filtered or R.allowed(c, "claims_executive"))]
    from app.retrieval import tokens
    s = R.bm25.get_scores(tokens(q))
    return [R.chunks[i] for i in sorted(idx, key=lambda i: -s[i])[:k]]


def dense_only(q, k, filtered):
    import time
    if os.environ.get("EMBED_BACKEND", "openrouter") == "openrouter":
        time.sleep(3.5)  # stay under the free per-minute limit
    idx = [i for i, c in enumerate(R.chunks) if (not filtered or R.allowed(c, "claims_executive"))]
    sims = R.vecs[idx] @ R.query_vector(q)
    return [R.chunks[idx[j]] for j in np.argsort(-sims)[:k]]


def hybrid(q, k, filtered):
    if filtered:
        return R.search(q, "claims_executive", k=k)
    saved = R.allowed
    R.allowed = lambda c, role, include=(): True
    try:
        return R.search(q, "claims_executive", k=k)
    finally:
        R.allowed = saved


def hybrid_expand(q, k, filtered):
    hits = R.search(q, "claims_executive", k=k)
    return A.expand(hits, "claims_executive")


SETTINGS = [
    ("BM25 only, no metadata filter", bm25_only, False),
    ("BM25 only + metadata filter", bm25_only, True),
    ("Dense only + filter", dense_only, True),
    ("Hybrid RRF + filter", hybrid, True),
    ("Hybrid RRF + filter + cross-reference expansion", hybrid_expand, True),
]

if __name__ == "__main__":
    import collections
    backend = os.environ.get("EMBED_BACKEND", "openrouter")
    rows, kinds = [], collections.defaultdict(lambda: [0, 0])
    for k in (1, 5, 8):
        for name, fn, filt in SETTINGS:
            hits = [hit(fn(q["question"], k, filt), q["expect"]) for q in QS]
            missed = [q["id"] for q, h in zip(QS, hits) if not h]
            rows.append({"k": k, "setting": name, "hits": sum(hits), "n": len(QS), "missed": missed})
            print(f"[{backend}] recall@{k}  {name:50s} {sum(hits)}/{len(QS)} = {sum(hits) / len(QS):.0%}  missed: {' '.join(missed)}")
            if k == 5 and fn is hybrid and filt:
                for q, h in zip(QS, hits):
                    kinds[q.get("kind", "text PDF")][0] += h
                    kinds[q.get("kind", "text PDF")][1] += 1
    print("\nrecall@5 by source kind (hybrid + filter):")
    for kind, (h, n) in sorted(kinds.items()):
        print(f"  {kind:22s} {h}/{n}")
    json.dump({"backend": backend, "rows": rows, "by_kind_hybrid_at5": kinds},
              open(os.path.join(os.path.dirname(__file__), f"recall_results_{backend}.json"), "w"), indent=1)
