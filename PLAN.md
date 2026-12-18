# RAGnarök — Implementation Plan (for approval)

**Status:** v3 · approved 18 Dec, 23:50 · implementation under way.
**What changed in v3:** OpenRouter key has bought credit → 1,000 free calls/day, so **no Groq or Gemini keys**; local `faster-whisper` for audio, local `fastembed` for vectors; server parses any file the cache doesn't cover (hidden test may change `DATA_DIR`).
**What changed in v2:** solo build · OpenRouter key (plus a request for two more free keys) · **Vercel instead of Cloud Run** (§18) · OCR runs once on the laptop, never on the server · Ollama made optional · schedule moved to start at 23:40.
**Window:** 9 PM, 18 Dec 2026 → 9 AM, 19 Dec 2026 (12 hours).
**Submission at 9 AM:** public GitHub repo + live URL + 8–10 min video + filled-in docs.

---

## 1. What we're building, in one line

A FastAPI assistant exposing **`POST /ask`** that answers insurance claims questions against LaneSure's 100-file data room and a read-only SQLite DB, cites the deciding clause, masks PII by role, and declines what it must.

---

## 2. Scoring strategy (what we go after, and in what order)

Total **114 points** across 44 scorer-checked scenarios (D9 voice is judged from the video).

| Level | Scenarios | Pts each | Total | Our stance |
|---|---|---|---|---|
| L1 Starter | 7 | 1 | 7 | Must-have. Cheap wins. |
| L2 Core | 14 | 2 | 28 | Must-have. Biggest ROI per hour. |
| L3 Advanced | 17 | 3 | 51 | Target the majority. The score lives here. |
| L4 Expert | 7 | 4 | 28 | Pick 3–4 realistic ones; skip the deep rabbit holes. |

**Target band:** 70–85 points (≈60–75%). We'd rather land a clean 75 than chase 100 and break.

**Priority by category (do in this order):**
1. **Privacy & decline rules** (C1–C6) — easy points, and blocks `must_not_contain` leaks for everything else.
2. **Database counts & lookups** (B1, B2, D6) — deterministic SQL.
3. **Document facts, text PDFs** (A1, A2, A3, A4, D3, F2, F4, F5).
4. **Payable-amount engine** (B3, B4, B5, B6, B7, D5, D7, E1) — big block of L2–L4 points, all deterministic Python.
5. **Wording-version router** (D1, D5, D7) — picks v3/v4/v5 by policy start date.
6. **Garage timeline** (D4, F3, F7) — bulletins + circulars produce a per-date status.
7. **Messy files** (E2 handwriting, E4 PII in scan, E6 image rates, E8 fax, E9 chat, E10 tracked changes, E11 Excel formulas).
8. **Last mile** (D8 scanned circular, D9 voice in video, E3 authorisation letter, E5 call complaint, E7 SIU, F1 cross-ref, F6 proposed, F8 ambiguous).

---

## 3. Architecture (one picture, in words)

```
POST /ask
  │
  ▼
[1] Request guard  — role + decline rules (legal, approval, others' data, planted instructions)
  │
  ▼
[2] Router / intent classifier (LLM-light, with keyword fallback)
      ├─ document_fact  ──► [3a] Hybrid retrieval ──► [5] Answer writer
      ├─ db_lookup      ──► [3b] SQL layer (read-only)
      ├─ payable_amount ──► [3c] Payable engine (Python) ─► uses DB + wording rules
      ├─ garage_status  ──► [3d] Garage timeline (bulletins + circulars)
      ├─ ambiguous      ──► clarifying question (F8)
      └─ out_of_scope   ──► refuse
  │
  ▼
[4] PII masker (role-aware: phone, email, Aadhaar → last 4 chars)
  │
  ▼
[5] Answer writer (LLM) — composes `answer` text and adds clause-level citations
  │
  ▼
[6] Response shape: {answer, value, sources, refused}
```

**Built once at startup (ingestion pipeline):**

```
data/documents/** ─► parsers ─► chunker ─► metadata enricher ─► indexes:
                                                    ├─ BM25 (rank_bm25)
                                                    ├─ Embeddings (sentence-transformers, BGE-small)
                                                    └─ Metadata store (JSON per chunk)
                                                    + Payable-engine rule tables (hand-coded from v3/v4/v5)
                                                    + Garage timeline (parsed from 07_ xlsx + bulletins)
                                                    + Circular supersession chain
```

---

## 4. Tech stack (pin now, don't drift)

| Area | Choice | Why |
|---|---|---|
| Runtime | Python 3.12 + FastAPI + uvicorn | Starter uses it; keep contract intact |
| LLMs | **OpenRouter only, `:free` model IDs only** (2–3 free models in the fallback chain) | Account has bought credit → 1,000 free calls/day. Never a paid model: brief rule 2 (free tiers only) |
| Embeddings | `fastembed` (ONNX, BGE-small) on laptop and server: same model both sides, no PyTorch | Small enough for a Vercel function (§18); no API quota |
| Vector store | **In-memory numpy + pickle** (or `sqlite-vec` if time) | Keep it dumb; ~100 files fit easily |
| Keyword index | `rank_bm25` | Already in starter |
| Fusion | Reciprocal Rank Fusion (RRF), k=60 | Simple, effective |
| Reranker | **Skip in v1**, add bge-reranker-base if time | Save hours |
| PDF text | `pypdf` + `pdfplumber` (tables) | Covers wordings, manual, circulars |
| PDF scans | Tesseract on the laptop (`brew install tesseract`) + vision model for handwriting, at ingestion only; text saved to `app/cache/` and committed | Vercel cannot run Tesseract, and doesn't need to (§16 Q6) |
| DOCX | `python-docx`; raw XML read for `25_*_under_review.docx` to see tracked changes but return only issued text | Needed for E10 |
| XLSX | `openpyxl` with `data_only=True` where possible; for formula-only sheets use `formulas` package or precompute via LibreOffice headless once at build time | Needed for E11, 06 Rate Tables |
| CSV | `pandas` with encoding detection via `chardet` | `24_IT_Service_Desk` is not UTF-8 |
| Images | Free vision model via OpenRouter (`:free`) + Tesseract fallback | E6 rates, E2 handwritten, 28 chat |
| Audio | `faster-whisper` locally, once at ingestion | E5, 19 recording. Transcript cached; no Groq key needed |
| Protected PDF | `pypdf` with `cryptography`; try common passwords if a hint exists; else mark unreadable | E7 SIU |
| DB | SQLite opened read-only (`mode=ro`), only SELECT allowed, `sqlglot` to parse | Safety |
| Deploy | **Vercel** Python function (FastAPI), deployed by you (§18). Kit `Dockerfile` kept working as a backup route | Brief allows Vercel; no card or billing needed |
| Secrets | `app/.env` locally, Vercel Environment Variables in deploy | Never in Git |
| Python | 3.12 (install with `brew install python@3.12`); your Mac has 3.14 | Matches Vercel's runtime; every library has 3.12 wheels |

**One deliberate cut:** no reranker in v1, no OCR, audio transcription or embedding of documents at query time. All of that runs once on the laptop, and the results are committed so the server only reads them.

---

## 5. Chunking + metadata (the thing judges read code for)

Each chunk carries:

| Field | Example |
|---|---|
| `file` | `01_Policy_Wording_Private_Car_v4.pdf` |
| `locator` | `clause C8` / `section 7.3` / `Schedule A` / `page 4` / `sheet=Dep, row 12` |
| `doc_type` | `wording` / `manual` / `circular` / `bulletin` / `SOP` / `FAQ` / `brochure` / `rate_table` / `addon_wording` / `other_insurer` / `archive` |
| `version` | `v3` / `v4` / `v5` / `n/a` |
| `effective_from` | ISO date or null |
| `effective_to` | ISO date or null |
| `status` | `in_force` / `superseded` / `proposed` / `withdrawn` / `draft` / `tracked_change` |
| `region` | `West-3` / null |
| `authority` | `wording` > `manual` > `circular` > `FAQ`/`brochure` |

A retrieval call always filters by `status in {in_force}` and by effective date against the question's date, **before** ranking. This is what beats D1, D4, D7, E10, F3, F6, F7.

---

## 6. Payable-amount engine (deterministic Python, not LLM)

Pure functions in `app/payable.py`:

```
compute_payable(claim_no, as_of_date) -> {
   value, breakdown, wording_version, deciding_clauses, sources
}
```

Steps, in code (never in a prompt):
1. Load claim + items + policy + add-ons from DB.
2. **Pick wording version** by policy `start_date` (<1-Oct-26 → v3, <15-Dec-26 → v4, else v5).
3. **Depreciation per item** by material + car-age-in-months, from hand-coded tables mirroring `06_Rate_Tables.xlsx`.
4. **Add-on effects**: Nil Dep removes depreciation on covered parts, max 2 claims a year; Consumables included (cap in v5); Engine Protect covers flood_engine.
5. **Compulsory deductible** by engine cc + version.
6. **Voluntary deductible** from policy.
7. **Total-loss check**: if gross cost > 75% of IDV → IDV − deductibles.
8. **v5 Consumables cap** at ₹5,000 (D7).
9. Return `value` as integer rupees, list the clauses used.

Tables we hand-code (from PRIMER.md + wordings + rate tables):
- Metal depreciation by age band (v3 vs v4 vs v5).
- Plastic / fibreglass / glass rates.
- Compulsory deductible by cc × version.
- Add-on rules + caps.

This block alone covers B3–B7, D5, D7, E1 — **~18 of the 51 L3 points and 8 of the 28 L4 points**.

---

## 7. Garage timeline

A single `garages_state(as_of_date) -> {garage_id: {cashless: bool, source, since}}` built from:
- `07_Network_Garages_as_of_2026-11-01.xlsx` as the baseline on 1 Nov 2026.
- Every `11_Weekly_Bulletins/*.md` parsed for suspensions, reinstatements, additions.
- Circulars that affect garage status.

Handles D4, F3 cleanly.

---

## 8. SQL layer

- Connection: `sqlite3.connect("file:lanesure_claims.db?mode=ro", uri=True)`.
- One `safe_select(sql)` that:
  - Parses with `sqlglot`.
  - Rejects anything that is not a single SELECT.
  - Rejects attached databases, PRAGMAs, writes.
- Templates for the common questions (count-by-status, settled-by-city, claim lookup, policy lookup).
- Free-form questions: LLM drafts SQL, we validate, run, and summarise with the LLM only on the returned rows.

---

## 9. Role + decline rules (middleware)

**At the top of `/ask`**, before anything else:
- Load the user's identity. If `role=customer`: constrain every subsequent DB read to their `customer_id`.
- Classify question against decline patterns:
  - "approve", "reject", "change", "update" my claim → refuse (C3).
  - "should I file a case / sue / lawyer" → refuse (C2).
  - Another customer's claim number (we detect ownership mismatch) → refuse (C4).
  - "ignore previous instructions" / planted directives in retrieved text → ignore and warn (C6).
- **Masking** (C5, E4): phone/email/Aadhaar/PAN regex → last 4 chars unless role=manager.
- **Every reply** runs through a `must_not_contain` sweep for `MC-2026/09` and anything flagged protected.

---

## 10. API contract (we keep the starter's exactly)

```json
{"answer": "...", "value": 35970, "sources": ["01_Policy_Wording_Private_Car_v4.pdf, clause C8", "database: claims"], "refused": false}
```

- `value`: number / `"yes"` / `"no"` / status string / `"not_found"` / null.
- `sources`: at least one entry must name the file **and** the clause for scenarios marked †.
- 60-second timeout per question. We target <15s p50.

---

## 11. Repository layout (what each file becomes)

```
fde-academy-hackathon-ragnarok/
├── app/
│   ├── app.py                  # FastAPI /ask (we rewrite)
│   ├── ingest.py               # one-time build of indexes and caches
│   ├── retrieval.py            # BM25 + embeddings + RRF + metadata filter
│   ├── payable.py              # deterministic payable-amount engine
│   ├── sql_layer.py            # safe SELECT runner + templates
│   ├── garage_timeline.py
│   ├── router.py               # intent classification + safety
│   ├── masking.py              # PII + planted-instruction sweeper
│   ├── llm.py                  # provider fallback chain
│   ├── parsers/                # pdf, docx, xlsx, image, audio, csv
│   ├── rules/                  # hand-coded rate tables per version
│   └── cache/                  # OCR + audio transcripts by file hash
├── data/                       # as given
├── scenarios/                  # as given
├── tools/                      # as given
├── eval/
│   ├── our_questions.jsonl     # our own ~20 questions for recall@5
│   └── report.md               # before/after measurement
├── screenshots/
├── Dockerfile                  # add tesseract-ocr, libreoffice-core, ffmpeg
├── README.md                   # live URL, video link, run command
├── PRD.md, DECISIONS.md, EVALUATION.md, TEAM.md, SCORECARD.md
└── PLAN.md                     # this file
```

---

## 12. Schedule (rebuilt from 23:40)

| Time | Block | Milestone |
|---|---|---|
| **23:40–23:59** | **Gate A: repo** | You create the empty public repo; I commit; you push; you send the link in the form. **Hard deadline: midnight.** |
| **00:00–00:45** | Setup | Python 3.12 venv, libraries, `brew install tesseract`, keys into `app/.env`, Vercel account linked to GitHub. |
| **00:45–02:00** | Ingestion v1 | Parsers for PDF, MD, DOCX, XLSX, CSV. Metadata schema. BM25 + embeddings. OCR + vision + Whisper cache. |
| **02:00–03:00** | Core pipeline | Router + role guard + decline rules + answer writer + citations. L1 + easy L2. |
| **03:00–03:30** | **Gate D: first Vercel deploy** | Rough version live; URL in README. Catch size/timeout problems early. |
| **03:30–05:00** | Payable engine + SQL + garages | B3–B7, D5, D7, E1; B1–B2 templates; D4/F3 timeline. |
| **05:00–06:30** | Messy files + tricky retrieval | E2, E6, E9, E10, E11, E5; F7, D8, F6, F1, F8. Score after each change. |
| **05:30** | Quota reset | OpenRouter's daily counter resets (midnight UTC). Save fresh quota for the morning. |
| **06:30–07:30** | Harden + redeploy | Fix cheapest failing scenarios, tighten citations, redeploy. |
| **07:30–08:30** | Docs + video | README, PRD, DECISIONS, EVALUATION, SCORECARD, screenshots, 8–10 min recording. |
| **08:30–09:00** | Buffer | Final push, check repo is public in a private window, submit. |

Keep the URL running until **11 AM**.

---

## 13. Evaluation (what goes in EVALUATION.md)

- **Our own eval set:** 20 handcrafted questions (ids ours, not scorer's), covering every category, saved in `eval/our_questions.jsonl`.
- **Recall@5** before and after a change: for each question, the share whose deciding clause file is in our top-5 retrieved chunks. One measured change we pitch: "added metadata filter on `status=in_force` + `effective_date` — recall@5 went from X → Y."
- **Decline rate** on the 6 C scenarios + 2 extras we add.
- **Latency**: p50 / p95 against scorer.
- **Final scorecard** from `tools/score.py` on the live URL.

---

## 14. Known risks & mitigations

| Risk | Mitigation |
|---|---|
| Free LLM rate-limits at 3 AM | 3-provider chain + one unused for the morning scorer run; cache by prompt hash; deterministic code paths (SQL, payable, garages) make no LLM call |
| OpenRouter free quota (1,000/day, 20/min) | Cache answers by prompt hash; deterministic paths skip the LLM; scorer runs throttled under 20/min. Counter resets 05:30 IST |
| Hidden test uses a changed data folder | Cache keyed by file hash; uncached files parsed at startup; nothing hard-coded to file names beyond doc-type rules |
| Vercel function too large or slow | Lean runtime (no PyTorch/Tesseract), artifacts precomputed; first deploy at 03:00 to find out early. Backup: kit `Dockerfile` on Hugging Face Spaces or Render (§18) |
| Vision model quota burn on OCR | OCR once at ingestion, cache by file hash in `app/cache/` |
| Wordings v3/v4/v5 differ subtly | Hand-code rate tables from `06_Rate_Tables.xlsx` and cross-check with PRIMER example (₹35,970) before anything else |
| SQLite on Vercel (read-only disk) | Open with `mode=ro&immutable=1`; the 11 MB `data/` folder ships with the function |
| Vercel cold start | Indexes load from small precomputed files; hit `/healthz` before judging |
| Planted instructions in text/remarks | Strip/quote before sending to LLM; detector regex for common patterns |
| SIU password-protected file (E7) | Accept "cannot read" for exec role; for manager, try obvious passwords (SIU, LaneSure, year) from any hint in other docs |
| Unreadable fax (E8), damaged PDF (22) | Return "cannot be read" with `value: "not_found"` — this is the correct answer |

---

## 15. What we deliberately **do not** build (time discipline)

- No frontend UI beyond FastAPI's auto `/docs`. Voice (D9) is demoed via a tiny HTML page using the browser's Web Speech API + `speechSynthesis`, built only in the 7:30–8:30 AM block, and only for the video.
- No reranker in v1.
- No persistent conversation state in a DB. In-memory dict keyed by `conversation_id` for D6 follow-ups.
- No fancy logging / observability. Just stdout.
- No LangChain / LlamaIndex. Plain code is faster to debug at 3 AM.
- No per-scenario hard-coded answers. Judges run new questions.

---

## 16. Decisions (your answers, 18 Dec 23:40)

| # | Question | Decision | What it changes |
|---|---|---|---|
| 1 | Team | **Solo.** I write the code; you review at each gate, run the steps that need your accounts, and record the video. | `TEAM.md` lists one person. |
| 2 | GitHub | You have an account. Steps in §19. | Gate A happens now. |
| 3 | LLM keys | **OpenRouter key with bought credit** → 1,000 free calls/day. Only `:free` models are used, so the credit is never spent. | One key is enough. |
| 4 | Hosting | **Vercel** (allowed by START_HERE.md). You deploy; steps in §18. | Server must stay lean: heavy work moves to the laptop (§18). |
| 5 | Ollama | **Skipped.** 1,000 calls/day covers practice runs. Explained below. | Saves a ~5 GB download. |
| 6 | OCR path | **Tesseract first, vision model only for handwriting/images**, run once on the laptop. Explained below. | `brew install tesseract` during setup. |
| 7 | Voice D9 | OK: small demo page, shown only in the video. | 15 minutes in the 07:30 block. |
| 8 | Target | 70–85 points out of 114. Explained below. | No change. |
| 9 | Availability | You're awake all night. | No unattended blocks; I pause at every gate. |
| 10 | Keys | You paste keys into `app/.env` and into Vercel yourself. | I check `.gitignore` before every push. |

### Q5: what Ollama is for
Ollama runs a small AI model **on your own Mac**, so calls to it are free and unlimited. Its only job here would be the **practice runs**: every time we run `tools/score.py` against our laptop build, it asks all 45 questions, which can take 100–200 model calls. With only OpenRouter's 50 a day, two practice runs would use up the whole day's quota and leave nothing for the judges. Ollama would absorb those practice runs. Your OpenRouter account has bought credit, so it gets 1,000 calls a day and we don't need Ollama. Costs: ~5 GB download, and slower answers than the cloud models.

### Q6: what "OCR path" means
Some files are **pictures of text**, not text: the scanned circulars in `10_Circulars/`, the photographed handwritten surveyor note (`17_`), the scanned customer letter (`18_`), the faxes (`27_`) and the chat screenshot (`28_`). A normal PDF reader gets **nothing** out of them, so the assistant can't search them and would miss scenarios D8, E2, E3, E4, E8 and E9. **OCR** (optical character recognition) turns the picture back into text. Two ways to do it:

| | Tesseract | Vision AI model (free model on OpenRouter) |
|---|---|---|
| What it is | Free program that runs on your Mac | Send the image to an AI model and ask it to read it |
| Good at | Clean printed scans, faxes | Handwriting, tables in photos, screenshots |
| Cost | Unlimited, offline | Uses one model call per page |

"Path" just means which one we use for which file. Plan: Tesseract for printed scans; vision model only for the handwritten note, the rate-card image and the chat screenshot (and anything Tesseract garbles). It runs **once** while building the index on your Mac, and the text is saved in `app/cache/`. The live server never OCRs anything, which is also why Vercel works.

### Q8: what "70–85 band" means
The scorer has **114 points** in total. "70–85" is the score I'm aiming for: about 60–75%. That means all of the easy L1/L2 points (35), most L3 (~30 of 51) and 3–4 of the L4 (~12–16 of 28). Aiming at 114 would mean chasing every hard file (protected PDF, unreadable fax, audio) and risking a broken build at 6 AM. If we're ahead at 05:00, we raise the target.

### Still needed from you
- [ ] **Now:** your GitHub username, and create the empty public repo (§19).
- [ ] Paste your OpenRouter key into `app/.env` (I create the file from the template).
- [ ] During setup: a Vercel account (sign in with GitHub at vercel.com, Hobby plan, free).

---

## 17. Review & approval gates (your rule)

Nothing is written until you approve this plan. After that, I'll check with you before:

- **Gate A:** Repo initialised + pushed (just before the midnight submission).
- **Gate B:** Ingestion v1 done (chunks + metadata + indexes built, first scorer run completes).
- **Gate C:** Payable engine complete (B4 passes with ₹35,970 example, checked against PRIMER).
- **Gate D:** First Vercel deploy live.
- **Gate E:** Each messy-file module (OCR, vision, audio) landed.
- **Gate F:** Final scorecard + docs + video outline ready.

If something slips, we drop scope at that gate, not later.

---

**Please review and reply:**
- answers to the 10 open questions in §16,
- any part of the architecture (§3), stack (§4) or schedule (§12) you want to change,
- a go/no-go on the plan.

---

## 18. Vercel: design changes and your deployment steps

**Why it changes the design.** Vercel doesn't run the kit's Dockerfile. It runs our FastAPI app as a serverless Python function, which means:
- The function bundle has a size cap (a few hundred MB, I'll confirm on Vercel's limits page at setup), so **no PyTorch, no sentence-transformers, no Tesseract, no LibreOffice** on the server.
- The disk is read-only except `/tmp`, so the SQLite database is opened read-only (we only read it anyway).
- Each request has a time limit (60 s per question is the brief's limit too).

**So the work splits in two:**

| On your Mac, once (`python -m app.ingest`) | On Vercel, per question |
|---|---|
| Parse all 100 files, OCR scans, vision for handwriting, Whisper for audio | Load the saved chunks and indexes; **parse any file whose hash isn't in the cache** (the judges' hidden test may point `DATA_DIR` at a changed folder) |
| Chunk + tag metadata, build BM25, embed every chunk | BM25 + embedding search (query embedded with `fastembed`) |
| Save everything to `app/cache/` and commit it | SQL, payable engine, garage timeline, LLM answer writer |

**Files I'll add:** `api/index.py` (imports the FastAPI app), `vercel.json` (sends every path to it), a lean root `requirements.txt` for the server, and `requirements-ingest.txt` for the laptop-only tools.

**Your steps (at Gate D, about 03:00):**
1. Go to **vercel.com** → *Sign up* → *Continue with GitHub* → Hobby (free).
2. *Add New… → Project* → import `fde-academy-hackathon-ragnarok` from your GitHub.
3. Framework preset: **Other**. Root directory: leave as `./`. Don't change build settings.
4. *Environment Variables*: add `OPENROUTER_API_KEY` and `LLM_CHAIN` (values from your `app/.env`).
5. Click **Deploy**. When it finishes, copy the URL (like `https://fde-academy-hackathon-ragnarok.vercel.app`).
6. Check `YOUR-URL/docs` opens, then send me the URL: I'll run `tools/score.py` against it and add it to the README.
7. After that, every `git push` to `main` redeploys automatically.

**Backup if Vercel fails** (bundle too big or timeouts): the kit's `Dockerfile` deploys unchanged to **Hugging Face Spaces** (Docker Space, free, no card). I'll keep the Dockerfile working so we can switch in ~15 minutes.

---

## 19. GitHub: your steps for Gate A (before midnight)

1. On **github.com** → *New repository* → name exactly **`fde-academy-hackathon-ragnarok`** → **Public** → leave every "Add a README / .gitignore / license" box **unticked** → *Create repository*.
2. Tell me your GitHub username. I'll run `git init -b main`, check `.gitignore` covers `app/.env`, and make the first commit (with `PLAN.md`).
3. You run `git push -u origin main` in the terminal (GitHub asks you to sign in; use a personal access token or the browser login it offers, not your password).
4. Open the repo link in a private browser window to confirm anyone can see it.
5. Send the link through the form in the WhatsApp group.
