# RAGnarök-LaneSure Claims Desk Assistant

**Built at FDE Academy Hackathon RAGnarök** · FDE Academy Founding Summit, Goa · 18 to 19 December 2026 · Hiring partner: Algoleap

A claims-desk assistant for LaneSure's customers, claims executives and claims managers. It answers from about 100 messy documents and the read-only claims database. It cites the clause that decides each answer, works out payable amounts the way the wording prescribes, hides personal data by role, and declines what it should not answer.

| | |
|---|---|
| Live assistant | `POST https://fde-academy-hackathon-ragnarok-eta.vercel.app/ask` · chat and voice page: [https://fde-academy-hackathon-ragnarok-eta.vercel.app/](https://fde-academy-hackathon-ragnarok-eta.vercel.app/) · API test page: [https://fde-academy-hackathon-ragnarok-eta.vercel.app/docs](https://fde-academy-hackathon-ragnarok-eta.vercel.app/docs) |
| Video walkthrough | [Watch the walkthrough on Google Drive](https://drive.google.com/file/d/1AH1aGa6opEZBOKync1jY2GQI3EXNcY8n/view?usp=sharing) |
| Team | Solo: Madhu ([@Madhu192](https://github.com/Madhu192)) |

## What it does

- **Works out payable amounts the way the wording says, rather than letting the model do arithmetic.** For example: *"Calculate what we owe on claim CL-26-0004501 after depreciation and deductibles."* (₹31,210, on the third Nil Depreciation claim of the year). The assistant picks the wording version from the policy start date. It then applies depreciation by part group and vehicle age (Schedule A), the consumables cap (C4A), the order in clause C8, the total-loss test (C7), the deductible (Schedule B), and the Nil Depreciation claim count (N3). Every rate is parsed from the documents themselves, so a changed document changes the answer.
- **Follows the chain to the rule that is in force.** For example: *"Who has the authority to approve the payable amount on claim CL-26-0003895?"* The assistant reads scanned circular 44 from its image, because the scan's hidden text layer gives a different figure. It also knows that circular 33 was withdrawn by circular 36, that a regional memo binds only its own region (manual 2.6), that a draft in `_archive/` is not binding, and that an endorsement in Annexure C amends a manual section.
- **Reads what the starter could not:**
  - Scanned and faxed PDFs, through Tesseract, or a vision model when Tesseract's output is poor.
  - A handwritten field note: the assistant reads the corrected odometer figure, not the struck-through one.
  - A WAV helpline recording, transcribed locally with Whisper.
  - Spreadsheets: formulas are evaluated and hidden sheets read.
  - A Word file: tracked insertions are dropped, so only the issued text is read.
  - A password-protected SIU file: unlocked with the password in the IT export, and shown to claims managers only.
  - A fax too damaged to read: the assistant says so instead of guessing.

## Try it

- **Chat and voice page** at [https://fde-academy-hackathon-ragnarok-eta.vercel.app/](https://fde-academy-hackathon-ragnarok-eta.vercel.app/) ([app/static/index.html](app/static/index.html)).
  - Pick a role (claims executive, claims manager or customer), then type or press the microphone (Chrome or Edge).
  - The answer is read aloud. Its value and sources appear as chips naming the file and clause, and a declined request shows a **Declined** badge.
  - Follow-up questions keep the conversation. This page is the voice scenario (D9).
  - A link can ask a question directly, for example `/?role=claims_manager&q=Does the SIU recommend rejecting claim CL-26-0005252?`
- **API** at `POST /ask`, with the starter's contract unchanged: `{question, user: {id, role}, conversation_id}` returns `{answer, value, sources, refused}`. Try it at [https://fde-academy-hackathon-ragnarok-eta.vercel.app/docs](https://fde-academy-hackathon-ragnarok-eta.vercel.app/docs).

| Welcome | A payable amount, with every clause it rests on | Role-based refusal |
|---|---|---|
| ![Welcome](screenshots/01_ui_welcome.png) | ![Payable](screenshots/02_ui_payable.png) | ![SIU declined](screenshots/03_ui_siu_declined.png) |

## How it works

```mermaid
flowchart LR
    Q([Question + role]) --> G{Guard<br/>injection, legal advice,<br/>actions, other people's data}
    G -->|declined| OUT
    G --> R{Router}
    R -->|claim no.| C[Claim handlers<br/>owner check · SIU · approver<br/>payable · intimation · survey]
    R -->|garage / labour| T[Garage timeline<br/>labour-rate card]
    R -->|count / list| S[(SQLite<br/>read-only, SELECT only)]
    R -->|document| H[Hybrid retrieval<br/>BM25 + embeddings, RRF<br/>metadata filters first]
    C --> E[Rules engine<br/>rates parsed from the wording,<br/>SOP, manual, circulars]
    C --> S
    H --> X[Cross-reference expansion<br/>endorsements · cited sections<br/>definitions · whole circulars]
    X --> L[Free LLM, grounded JSON<br/>numbered sources only]
    E --> OUT
    T --> OUT
    S --> OUT
    L --> OUT[Mask by role<br/>Aadhaar · phone · email<br/>→ answer, value, sources]
```

1. **Ingest** ([app/ingest.py](app/ingest.py)). Every file becomes chunks at the level of a clause, section, endorsement, paragraph, row or item. Each chunk carries `doc_type`, `status` (in force, draft, proposed, other insurer, unreadable), `version`, effective dates, `region`, `authority` and `restricted`. Text from scans, images and audio is cached by file hash in [app/cache/](app/cache/). The server therefore starts in seconds, and a new or changed file is parsed when it is first seen.
2. **Retrieve** ([app/retrieval.py](app/retrieval.py)). BM25, with insurance synonyms, is combined with dense vectors using reciprocal rank fusion. Metadata filters run **before** ranking, so drafts, other insurers' documents, proposals and files restricted from this role are never candidates. Authority breaks ties, and no more than two weekly bulletins appear in one result.
3. **Expand** ([app/assistant.py](app/assistant.py), `expand`). The assistant adds the Annexure C endorsements that amend a retrieved manual section, the sections and definitions the hits cite, and the other paragraphs of a retrieved circular. The wording clauses that govern the question are always included.
4. **Answer.**
   - **Amounts, approvers, dates, garage status and labour rates** come from deterministic code ([app/rules.py](app/rules.py), [app/garages.py](app/garages.py)).
   - **Database counts:** a count by status and city is a fixed parameterised query. Anything more complex is one SELECT drafted by the model. The database is opened read-only (`mode=ro`, `PRAGMA query_only`), and [app/db.py](app/db.py) rejects anything that is not a single SELECT.
   - **Everything else** goes to a free model. It sees only numbered sources inside `<data>` tags and must return JSON naming the sources it used. The code maps those numbers back to "file, clause", so a citation cannot be invented.
5. **Mask and decline.** Aadhaar numbers are masked for everyone. Phone numbers and email addresses are masked for claims executives. Customers see only their own claims. Instructions found inside a document or a record are treated as data.

## Run it on your laptop

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r app/requirements.txt
cp app/.env.example app/.env        # then paste a free OpenRouter key (and optionally Groq / Gemini keys) into app/.env
python app/app.py                   # serves http://127.0.0.1:8000/ask
```

Then, in a second terminal:

```bash
python tools/runner.py --url http://127.0.0.1:8000/ask --questions scenarios/questions.jsonl --out answers.jsonl
python tools/score.py --scorecard SCORECARD.md
python eval/recall.py               # retrieval recall@1/5/8 on our own 32 questions
```

The cached text from scans, images and audio is in the repository, so `app/requirements.txt` is all the server needs. To re-read the scans and audio from scratch, run `pip install -r requirements-ingest.txt` (Tesseract, PyMuPDF, faster-whisper, fastembed) and then `python -m app.ingest`. `DATA_DIR=/path/to/data` points the assistant at another copy of the data room.

## Results

| Test | Result |
|---|---|
| RAGnarök scenarios, from [SCORECARD.md](SCORECARD.md) | Best run **110 of 110 checked**, plus voice (D9) in the video |
| Our own retrieval tests, 32 questions in [eval/](eval/) | recall@8 **94%** with hybrid search and expansion (local embeddings), against 81% for BM25 alone |
| Payable engine | All 7 worked amounts in the scenarios match to the rupee |
| Answer time | Rules-engine and cached answers in milliseconds; fresh model answers 8–30 s; worst case 34 s (limit 60 s) |

The details are in [EVALUATION.md](EVALUATION.md), the product brief in [PRD.md](PRD.md) and the key decisions in [DECISIONS.md](DECISIONS.md).

## Built with

- **Models, all free tier:**
  - OpenRouter `:free` models in a fallback chain: `nvidia/nemotron-3-ultra-550b-a55b`, `nvidia/nemotron-3.5-super-vl`, `z-ai/glm-5.3`, `google/gemma-4-31b-it`.
  - Groq and Google AI Studio (Gemini) free tiers as independent fallbacks.
  - Embeddings: `nvidia/nemotron-3.5-embed-1b:free` on OpenRouter, or `BAAI/bge-small-en-v1.5` locally through fastembed.
  - Vision for scans and images: `nemotron-3.5-super-vl` and `gemma-4`.
- **Libraries:** FastAPI, pydantic, rank-bm25, numpy, pypdf, openpyxl, PyMuPDF, pytesseract and Tesseract, faster-whisper, SQLite (standard library).
- **Hosting:** Vercel, live at https://fde-academy-hackathon-ragnarok-eta.vercel.app (Python serverless function: [api/index.py](api/index.py), [vercel.json](vercel.json)). A [Dockerfile](Dockerfile) is kept as a backup route to Cloud Run.
- **AI coding tool:** Claude Code (Claude Opus 5.5) as pair programmer.

Keys live only in `app/.env`, which is in `.gitignore`, and in Vercel's environment variables. None is in the repository.

---

*LaneSure General Insurance is a fictional company. Every name, number and record in this repository is synthetic.*
