# Decision log

## Decision 1: Amounts, approvers and dates are computed in code from rules parsed out of the documents; the model never does arithmetic
- **Context:** A payable amount depends on several things together:
  - the wording version, chosen by policy start date;
  - depreciation by part group and vehicle age, counted in completed months;
  - the consumables cap and the order of steps in clause C8;
  - the total-loss test, the deductible, and how many Nil Depreciation claims are left.

  One wrong step gives a wrong rupee figure, and the scorer checks the figure exactly.
- **Options:**
  1. Ask the model to calculate from retrieved clauses.
  2. Hard-code the rates.
  3. Parse the rates and limits from the documents, then apply them in Python.
- **Chosen because:** Option 3 is exact and still follows the data. All 7 worked amounts match to the rupee. A changed document (a new Schedule A, a new circular limit) changes the answer without any change to the code.  A model asked to do multi-step rupee arithmetic can drop a step or round, and nothing would catch it.
- **Trade-off:** The parsers expect LaneSure's clause numbering, such as "Schedule A" and "C4A". A wording with a different layout would need a parser update.
- **Revisit when:** The documents come in many layouts. Then we would extract the rules with a model once at ingestion, check them by hand, and keep the deterministic engine.

## Decision 2: Chunk at the level of a clause, section or row, and filter on metadata before ranking, not after
- **Context:** The data room holds:
  - three versions of the policy wording;
  - drafts in `_archive/` and an SOP under review;
  - other insurers' wordings with the same clause numbers (C4A, F1);
  - regional memos that bind only one region;
  - an SIU file for managers only.

  If any of these can be retrieved, the model may quote it.
- **Options:**
  1. Fixed-size chunks, with the model told which documents to ignore.
  2. Rank everything, then drop bad hits.
  3. Clause-level chunks with `status`, `version`, `region`, `authority` and `restricted`, filtered before ranking.
- **Chosen because:**
  - Every scenario with a decoy (F4 other insurer, F6 proposed endorsement, the archive trap, E7 SIU) passed once the filter came before ranking.
  - Filtering before ranking also keeps all 8 result slots for valid chunks: on 32 questions, BM25 recall@5 went from 75% to 78%.
  - Clause-level chunks let every citation name the deciding clause.
- **Trade-off:** A question about a draft or a proposal has to go through a separate path, and nothing ranks those documents for the model.
- **Revisit when:** Users need to compare a proposal with the rule in force. Then the filter would become a labelled second retrieval pass.

## Decision 3: Hybrid BM25 + embeddings with RRF, then follow cross-references
- **Context:**
  - Customers write "zero dep" where the wording says "Nil Depreciation".
  - Staff write clause numbers and claim numbers, which embeddings handle badly.
  - The manual amends sections through an endorsement register in Annexure C.
- **Options:**
  1. BM25 only.
  2. Embeddings only.
  3. Hybrid with reciprocal rank fusion, then deterministic expansion: endorsements, cited sections, definitions, and the other paragraphs of a circular.
- **Chosen because:**
  - On 32 questions, recall@8 was 81% with BM25 alone, 84% with dense alone, 91% with hybrid, and 94% with hybrid plus expansion.
  - On the scorecard, expansion took the score from 100 to 110 (F1 endorsement E-07, F2 manual against wording).
- **Trade-off:**
  - Each question needs one embedding call. If it fails, retrieval falls back to BM25 alone.
  - Expansion adds up to 7 chunks, which makes the prompt longer and the answer slower.
- **Revisit when:** The corpus grows past a few thousand chunks. Then a cross-encoder reranker would be worth its latency.

## Decision 4: OCR the image of a scanned page, not its text layer, and measure OCR quality against the corpus vocabulary
- **Context:** Scanned circular 44 has a hidden text layer that says ₹1,60,000, while the image says ₹1,00,000. Any pipeline that trusts `pdf.extract_text()` gets the approval limit wrong (scenario E1).
- **Options:**
  1. Trust the text layer when it exists.
  2. OCR every page.
  3. OCR any page that is mostly one image, and send low-quality OCR to a vision model.
- **Chosen because:**
  - Option 3 fixes circular 44 and scanned circular 33.
  - It also declares the fax unreadable (quality 0.06) instead of passing on garbage.
  - Text PDFs still use their exact text.
  - Every OCR result is cached by file hash, so the server never repeats it.
- **Trade-off:**
  - Ingestion takes a few minutes on a laptop.
  - Vision calls count against the free quota.
  - A new scan in a changed data room is read only where OCR tools are installed. Vercel uses the cache.
- **Revisit when:** Scans become common. Then a self-hosted OCR model would remove the dependence on the quota.

## Decision 5: Free OpenRouter models in a fallback chain, with Groq and Gemini free tiers as independent quotas; hosted on Vercel
- **Context:**
  - The rules allow free tiers only.
  - OpenRouter's free models allow 1,000 calls a day on an account that has bought credit.
  - One full scenario run uses about 150 calls.
  - At 01:15 we used up the day's cap, and run 6 lost 17 points to "model unavailable" (EVALUATION.md).
- **Options:**
  1. One provider, with fewer test runs.
  2. A local model through Ollama, which can't run on Vercel.
  3. Several free providers in one chain, each with its own quota.
- **Chosen because:**
  - One provider is a single point of failure for the judges' own questions.
  - The chain tries four OpenRouter models, then Groq, then Gemini. It skips any provider without a key, and caches answers to repeated prompts.
  - Vercel was chosen because it deploys for free straight from GitHub. To fit it, we dropped the local ONNX embedder (272 MB bundle, over the 250 MB limit) for OpenRouter's free embedding model. Recall@8 on our first 22 questions rose from 95% to 100%.
- **Trade-off:**
  - Different models in the chain phrase answers differently.
  - Embeddings still depend on OpenRouter, and fall back to BM25 when it is rate-limited.
- **Revisit when:** It goes to production. Then a paid model with a service agreement, a model pinned per release, and an evaluation run on every change.
