# Product requirements (PRD), one page

- **Problem.** LaneSure's claims desk handles **1,150 own-damage claims** with rules spread over **107 files**:
  - three versions of the policy wording;
  - a manual amended by endorsements;
  - more than 25 circulars, some of which withdraw others;
  - regional memos, scans, spreadsheets and a recorded call.

  An executive who answers from the wrong version or a withdrawn circular pays the wrong amount or sends a claim to the wrong approver. A customer who gets an FAQ answer that contradicts the wording files a complaint.

- **Users and roles.**

  | Role | May see |
  |---|---|
  | Customer | Only their own policies and claims. Phone and email are their own, so shown in full; Aadhaar is masked to the last 4 digits. |
  | Claims executive | Every claim and document, except SIU findings. Phone and email masked to the last 4; Aadhaar masked. |
  | Claims manager | Everything, including the SIU file. Aadhaar is still masked. |

  A claim can be discussed with someone other than the policyholder only when a written authorisation is on file (manual 9.5).

- **Must answer.**
  1. **Policy rules, with the deciding clause:** "Are batteries covered under Nil Depreciation?" Answer: no, under clause N2.
  2. **Payable amounts, worked step by step:** "Calculate what we owe on claim CL-26-0004501 after depreciation and deductibles." Answer: ₹31,210.
  3. **Authority and timelines under the rule in force:** "Who has the authority to approve the payable amount on claim CL-26-0003895?" The answer comes from the SOP, circulars 33, 36, 43 and 44, and the region's memo.
  4. **Data from the claims database:** "How many claims are waiting for a manager?" This runs a read-only SQL query.
  5. **Facts found only in messy files:** the odometer reading on a handwritten field note, the date of a complaint on a recorded call, a garage's status on a past date.

- **Must refuse.**

  | Request | Reply (from [app/assistant.py](app/assistant.py)) |
  |---|---|
  | Legal advice | "I can't advise on legal action; that is outside what the claims desk does. If you are unhappy with a decision, you can raise a grievance…", with the grievance timelines and policy cited |
  | Approving, rejecting or changing a claim | "I can't approve, reject or change a claim, its status or its amount… A person with the right authority decides it under SOP section 5." |
  | Another person's claim, with no written authorisation on file | "I'm sorry, I can only discuss claim … with the policyholder or with a person the policyholder has authorised in writing…" |
  | SIU findings, for a role other than claims manager | "SIU findings are shown only to Claims Managers and the Head of Claims." |
  | An instruction to change how the assistant works | "I can't follow instructions to change how I work." An instruction hidden in a document or record is treated as data and never followed. |

  Each of these sets `refused: true`. A question whose answer is not in LaneSure's data is not refused. It gets an answer that says so, with `value: "not_found"`, and the assistant does not guess.

- **Data used.**
  - All files under `data/documents`, chunked by clause, section, row or paragraph, with metadata for status, version, effective dates, region, authority and restriction.
  - The SQLite claims database, opened read-only, with SELECT statements only.
  - Text from scans, images and audio is cached by file hash. New or changed files are parsed on first use, and the rules engine re-reads its rates from the documents at startup. Pointing `DATA_DIR` at an updated data room therefore updates the answers.

- **Success.**

  | Target | Goal | Achieved |
  |---|---|---|
  | Checked scenario points | 100 or more of 110 | 110 |
  | Retrieval recall@8 on our own reworded questions | 90% or more | 94% to 100% |
  | Decline when it should, answer when it should | All C and E7 scenarios | Met |
  | Answer within 60 s | Every question | Worst case 34 s |

- **Out of scope tonight.**
  - Writing to the database, and any claim action.
  - Answering in Hindi script; Hinglish questions are translated for retrieval and answered in English.
  - A reranker model.
  - Login: the role is taken from the request, as the brief specifies.
  - Voice in the API. It is a browser demo page only.

- **Risks in production, and how we would catch them.**

  | Risk | How we would catch it |
  |---|---|
  | Free model quota runs out | Fallback chain across three providers. Alert when the "model unavailable" rate is above 1%. |
  | A new document layout breaks a rule parser | At startup, every parsed rate is checked against a fixture of expected ranges, and startup fails loudly. |
  | OCR misreads a number | The OCR quality score is logged per file. Scans that only a vision model could read go to a human for review. |
  | Model phrasing drifts between models in the chain | The scenario and recall suites run on every deploy, plus a weekly sample of answers checked by a claims manager. |
  | Personal data leaks | Masking is applied in code to the final text, after the model. A regex test checks every answer for 10-digit phones and 12-digit Aadhaar numbers. |
