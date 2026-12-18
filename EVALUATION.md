# Evaluation

All the numbers below were produced by code in this repository: `tools/score.py` for the scenarios, and `python eval/recall.py` for retrieval.

## Scorecard

**Best run: 110 of 110 checked points** (commit `20b9207`). By level:

| Level | Points |
|---|---|
| 1 | 7 of 7 |
| 2 | 28 of 28 |
| 3 | 51 of 51 |
| 4 | 24 of 24 |

Voice (D9, 4 points) is not machine-checked; it is shown in the video.

Each change was scored with a full run, and every run is in the git history:

| Run | Commit | What changed | Points |
|---|---|---|---|
| 1 | `0a56f89` | First end-to-end pipeline: ingestion, hybrid retrieval, rules engine | 67 |
| 2 | `862a36f` | OCR of scanned pages from the image instead of the text layer; routing fixes; model chain | 100 |
| 3 | `20b9207` | Cross-reference expansion, authority labels on sources, wording slots | **110** |
| 4 | — | Part and section headings added to every chunk; local embeddings | 108 (E10: a short value with a qualifier was marked wrong, fixed) |
| 5 | `6e7ff60` | OpenRouter embeddings to fit Vercel's 250 MB limit | 106 (D2, F2) |
| 6 | `34c07af` | Bulletin cap, prompt rules for D2 and F2 | 93* |

\* Run 6 hit OpenRouter's 1,000-calls-a-day free cap partway through. Every scenario that failed (E9, F1, F2, F4, F5 and F6) failed with "model unavailable", not with a wrong rule. Each of them passed in run 3. That run is why the assistant now has a second and third free provider (Groq and Gemini) as fallbacks; see [DECISIONS.md](DECISIONS.md), decision 5. The current [SCORECARD.md](SCORECARD.md) is from the final run against the live URL.

## Retrieval

### Test set

[eval/our_questions.jsonl](eval/our_questions.jsonl) holds **32 questions written in our own words**, not copied from the scenarios. Each names the file and the clause, section, row or paragraph that decides it. Some questions are casual ("Are batteries covered by zero dep?"). Some ask about the same rule in different words ("How long does a policyholder on the newest contract have to tell us about an accident?"). Others need a cross-reference or a fact found only in a scan, image or recording.

A question is a hit when a chunk from the expected file, at the expected locator, is in the top k results for a claims executive. Run the test with:

```bash
EMBED_BACKEND=fastembed python eval/recall.py     # local bge-small embeddings
python eval/recall.py                             # OpenRouter nemotron embeddings (the deployed setting)
```

### Results (32 questions, local `bge-small` embeddings)

| Setting | recall@1 | recall@5 | recall@8 |
|---|---|---|---|
| BM25 only, no metadata filter | 11/32 (34%) | 24/32 (75%) | 25/32 (78%) |
| BM25 only + metadata filter | 10/32 (31%) | 25/32 (78%) | 26/32 (81%) |
| Dense only + filter | 10/32 (31%) | 22/32 (69%) | 27/32 (84%) |
| Hybrid RRF + filter | 15/32 (47%) | 26/32 (81%) | 29/32 (91%) |
| **Hybrid RRF + filter + cross-reference expansion** | 15/32 (47%) | **27/32 (84%)** | **30/32 (94%)** |

The deployed embeddings are OpenRouter's `nemotron-3.5-embed-1b`. On the first 22 questions they gave dense-only recall@5 of 91% and **hybrid recall@8 of 100%**, against 91% and 95% with `bge-small` ([eval/recall_results_openrouter_22q.json](eval/recall_results_openrouter_22q.json)).

Recall@1 is low by design. The assistant passes the top 8 chunks plus expansions to the model, so the deciding clause has to be in that set, not first. Often the top chunk is a summary (an FAQ answer or a bulletin) of the clause that decides.

### By kind of source (recall@5, hybrid + filter)

| Source kind | Questions | Hit at 5 | Note |
|---|---|---|---|
| Text PDF | 20 | 16 | Misses are all in the top 8 except Q12 and Q19 (see below) |
| Word (.docx) | 3 | 3 | Issued text only; tracked insertions dropped |
| Spreadsheet (.xlsx) | 3 | 3 | Formulas evaluated, hidden sheet read |
| Scanned PDF | 2 | 1 | Q24 found with circular expansion (below) |
| Image (.jpg, .png) | 2 | 1 | Q26 found at rank 6–8 after the OCR fix (below) |
| PDF with a table only in an image | 1 | 1 | Text layer plus OCR of the image |
| Audio (.wav) | 1 | 1 | Whisper transcript |

### Changes we measured, before and after

| Change | Before | After |
|---|---|---|
| Part and section headings prefixed to each chunk (22 questions, local embeddings) | hybrid@5 77%, @8 91% | hybrid@5 82%, @8 95% |
| Hybrid instead of BM25 alone (32 questions) | @8 81% | @8 91% |
| Cross-reference expansion: endorsements, cited sections, definitions, whole circulars (32 questions) | @8 91% | @8 94% |
| Metadata filter before ranking (BM25, 32 questions) | @5 75%, and drafts or other insurers' documents in the results | @5 78%, and none of them can be retrieved |

### Failures we found and fixed

- **A scan whose hidden text layer contradicts the image.** Scanned circular 44 has a text layer saying ₹1,60,000, while the image says ₹1,00,000. Text extraction alone would have given the wrong approval limit. The fix: when one image covers more than 60% of a page, we OCR the image and ignore the text layer (`_is_scan` in [app/ingest.py](app/ingest.py)).
- **The scope and the rule in different paragraphs** (Q24). Circular 41 states its scope (rainfall from 20 to 30 November) in paragraph 1 and its rule (30 days to intimate) in paragraph 2. Retrieval found the scope but not the rule. The fix: when one paragraph of a circular or memo is retrieved, its other paragraphs are added too. Q24 was a miss at 8 before the fix and is a hit after it.
- **A claim number split by OCR** (Q26). The chat screenshot's OCR put a line break inside "CL-⏎26-0001886", so BM25 never matched the claim number. The tokenizer now rejoins a reference prefix with the number that follows it.
- **OCR quality was overestimated.** Our first quality score (the share of characters that are letters) passed garbled text. It now measures the share of words found in the vocabulary of the clean documents. The fax scores 0.06 and is declared unreadable, with its readable fragments quoted. Scanned circular 33 scores 0.75 and is re-read with a vision model.

### Still missed

- **Q12**: "Can a Delhi regional memo raise the approval limit…" The deciding section is manual 2.6, but the memo itself outranks it. The approval rule is applied in code ([app/rules.py](app/rules.py), `approver`), so the answer is right even when retrieval misses.
- **Q19**: "Which city tier is Kolhapur?" The tier list is a single long Annexure E chunk, so the lookup is done in code ([app/garages.py](app/garages.py), `labour_rate`). Splitting the annexure by city is the fix.

## Our own tests

- **32 retrieval questions** in [eval/our_questions.jsonl](eval/our_questions.jsonl), chosen to cover every kind of source and every trap we found in the data room: version precedence, endorsements, regional memos, drafts and scans. Run them with `python eval/recall.py`.
- **[eval/ask_subset.py](eval/ask_subset.py)** re-asks selected scenario IDs against a running server, so one fix can be checked without spending a full run of model calls: `python eval/ask_subset.py D2 F2 F5`.
- **Payable engine.** The 7 worked amounts in the scenarios (B4 ₹35,970; B5 ₹12,800; B6 ₹2,74,000; B7 ₹31,210; D5 ₹31,590; D6 ₹19,940; E1 ₹1,09,200) are computed with no model call and match to the rupee.

## One improvement we measured

| What we changed | Points before | Points after | Kept? |
|---|---|---|---|
| OCR the image of a scanned page instead of trusting its text layer, plus routing fixes | 67 | 100 | Yes |
| Cross-reference expansion and authority labels on every source | 100 | 110 | Yes |
| Local ONNX embeddings swapped for OpenRouter embeddings (to fit Vercel's 250 MB limit) | 110 | 106 | Yes: the bundle went from 272 MB to under 250 MB, and recall@8 rose from 95% to 100% on 22 questions. Both lost scenarios were answer-wording issues, addressed in run 6 |

## Anything else we measured

- **Answer time.**
  - Rules-engine answers (payables, approvers, garages, counts, refusals) and cached prompts: under 50 ms.
  - Fresh model answers: 8–30 s, depending on which free model answers.
  - Worst case: 34 s, against the 60 s limit. Each question has a 48 s budget across the model chain, after which the assistant says it could not answer rather than time out.
- **Cost.** Zero: only free models (OpenRouter `:free`, the Groq free tier and the Gemini free tier) were called. One full scenario run uses about 150 model calls.
- **OCR.**
  - 9 files needed OCR, vision or audio transcription: 5 by Tesseract, 3 by a vision model and 1 by Whisper.
  - Scanned circular 33 (Tesseract quality 0.75), the handwritten field note and the fax were read by the vision model. The fax still scored too low (0.06) and is declared unreadable, with its legible fragments quoted.
  - Every extracted text is cached by file hash in `app/cache/media_text.json`, so the server never repeats this work.
