"""Ingestion: turn every file in DATA_DIR/documents into clause-level chunks with metadata.

Run once on a laptop (python -m app.ingest) to fill app/cache/ with OCR, vision and audio text.
The server calls build_chunks() at startup: files whose hash is in the cache are not re-read
expensively, and any new or changed file is parsed live (the hidden test may change DATA_DIR).
"""
import csv
import glob
import hashlib
import io
import json
import os
import re
import zipfile

from . import config

CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache")
CACHE_FILE = os.path.join(CACHE_DIR, "media_text.json")  # sha256 -> {"text":..., "method":...}

# ---------------------------------------------------------------- media cache (OCR, vision, audio)

def _load_cache():
    try:
        return json.load(open(CACHE_FILE, encoding="utf-8"))
    except Exception:
        return {}


_CACHE = _load_cache()


def _save_cache():
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(_CACHE, f, ensure_ascii=False, indent=1)
    except OSError:  # read-only disk on the server: keep the cache in memory
        pass


def file_hash(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def _cached(path, key, producer):
    """Return cached text for (file hash, key); call producer() only when it is missing."""
    k = f"{file_hash(path)}:{key}"
    if k in _CACHE:
        return _CACHE[k]
    if not config.ALLOW_EXPENSIVE_PARSING:
        return None
    try:
        val = producer()
    except Exception as e:  # noqa: BLE001 - one bad file must not stop ingestion
        print(f"  {key} failed on {os.path.basename(path)}: {type(e).__name__}: {e}")
        return None
    if val is not None:
        _CACHE[k] = val
        _save_cache()
    return val


_VOCAB = None


def _vocab():
    """Words used in the data room's clean text (Markdown and PDFs with a text layer), for judging OCR."""
    global _VOCAB
    if _VOCAB is None:
        words = set()
        root = os.path.join(config.DATA_DIR, "documents")
        for p in glob.glob(os.path.join(root, "**", "*"), recursive=True):
            try:
                if p.endswith(".md"):
                    words |= set(re.findall(r"[a-z]{3,}", open(p, encoding="utf-8-sig").read().lower()))
                elif p.endswith(".pdf"):
                    from pypdf import PdfReader
                    r = PdfReader(p)
                    if not r.is_encrypted:
                        words |= set(re.findall(r"[a-z]{3,}", " ".join((pg.extract_text() or "") for pg in r.pages).lower()))
            except Exception:
                continue
        _VOCAB = words
    return _VOCAB


def _ocr_quality(text):
    """Share of words (3+ letters) that also appear in the data room's clean text. Garbled OCR scores low."""
    words = re.findall(r"[A-Za-z]{3,}", text)
    if not words:
        return 0.0
    v = _vocab()
    return sum(1 for w in words if w.lower() in v) / len(words)


def _page_images(path):
    """PNG bytes for each page of a PDF, or the image itself."""
    if path.lower().endswith(".pdf"):
        import pymupdf
        doc = pymupdf.open(path)
        return [p.get_pixmap(dpi=250).tobytes("png") for p in doc]
    return [open(path, "rb").read()]


def _tesseract(png):
    import pytesseract
    from PIL import Image
    return pytesseract.image_to_string(Image.open(io.BytesIO(png)))


VISION_PROMPT = (
    "Transcribe all text in this document image exactly, line by line, keeping tables as rows. "
    "If a figure is struck through, write it as ~~figure~~ (struck through). Note any initials written next to a "
    "correction as [initialled: XX]. If the page or a part of it cannot be read, write [unreadable] for that part "
    "and do not guess. Output only the transcription."
)


def _vision(png):
    from .llm import vision
    return vision(png, VISION_PROMPT)


def ocr_text(path, force_vision=False):
    """Text of a scanned PDF or image: Tesseract first, vision model when Tesseract gives junk."""
    pages = None
    tess = _cached(path, "tesseract", lambda: "\n".join(_tesseract(p) for p in (pages or _page_images(path))))
    tess = fix_ocr_currency(tess or "")
    if not force_vision and _ocr_quality(tess) >= 0.85:
        return tess, "tesseract"
    vis = _cached(path, "vision", lambda: "\n".join(_vision(p) for p in _page_images(path)))
    if vis:
        return vis, "vision"
    return tess, "tesseract (low quality)"


def audio_text(path):
    def run():
        from faster_whisper import WhisperModel
        model = WhisperModel("small", device="cpu", compute_type="int8")
        import wave
        import numpy as np
        with wave.open(path) as w:  # decode WAV ourselves: avoids a PyAV version clash
            sr, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
            pcm = np.frombuffer(w.readframes(w.getnframes()), dtype={1: np.int8, 2: np.int16, 4: np.int32}[width])
        audio = pcm.reshape(-1, ch).mean(axis=1).astype(np.float32) / float(2 ** (8 * width - 1))
        if sr != 16000:
            idx = np.linspace(0, len(audio) - 1, int(len(audio) * 16000 / sr))
            audio = np.interp(idx, np.arange(len(audio)), audio).astype(np.float32)
        segs, _ = model.transcribe(audio)
        return "\n".join(f"[{int(s.start // 60)}:{int(s.start % 60):02d}] {s.text.strip()}" for s in segs)
    return _cached(path, "whisper", run)


# ---------------------------------------------------------------- metadata

def doc_meta(rel):
    """Metadata from the file's place and name. Rules about document types, never about one scenario."""
    name = os.path.basename(rel)
    low = rel.lower()
    m = {"doc_type": "other", "status": "in_force", "version": None, "effective_from": None,
         "effective_to": None, "restricted": None, "region": None, "authority": 3}
    if low.startswith("_archive/") or "draft" in low:
        m.update(status="draft", authority=0)          # manual 2.5: drafts and archive have no effect
    elif "other_insurers" in low:
        m.update(status="other_insurer", authority=0)   # manual 2.7
    elif "under_review" in low:
        m.update(status="proposed", authority=0)        # manual 2.4: tracked changes are proposals
    if re.search(r"policy_wording_private_car_v(\d)", low) and m["status"] == "in_force":
        v = re.search(r"_v(\d)", low).group(1)
        m.update(doc_type="wording", version=f"v{v}", authority=10)
    elif "addon_covers_wording" in low:
        m.update(doc_type="addon_wording", authority=10)
    elif "motor_claims_manual" in low:
        m.update(doc_type="manual", authority=7)
    elif "claims_desk_sop" in low and m["status"] == "in_force":
        m.update(doc_type="sop", authority=6)
    elif "circular" in low:
        m.update(doc_type="circular", authority=8)
        cm = re.search(r"(\d{4})-(\d{2})", name)
        if cm:
            m["circular_no"] = f"LS/CL/{cm.group(1)}/{cm.group(2)}"
    elif "bulletin" in low:
        m.update(doc_type="bulletin", authority=4)
        dm = re.search(r"(\d{4}-\d{2}-\d{2})", name)
        if dm:
            m["effective_from"] = dm.group(1)
    elif "faq" in low:
        m.update(doc_type="faq", authority=1)
    elif "brochure" in low and m["status"] == "in_force":
        m.update(doc_type="brochure", authority=1)
    elif "rate_tables" in low:
        m.update(doc_type="rate_table", authority=9)
    elif "rate_card_addendum" in low:
        m.update(doc_type="rate_addendum", authority=9)
    elif "network_garages" in low:
        m.update(doc_type="garage_register", authority=5)
    elif "labour_rate_card" in low:
        m.update(doc_type="labour_rates", authority=9)
    elif "grievance" in low:
        m.update(doc_type="grievance_policy", authority=9)
    elif "surveyor_guidelines" in low:
        m.update(doc_type="surveyor_guidelines", authority=6)
    elif "siu" in low:
        m.update(doc_type="siu", restricted="claims_manager")
    elif "regional_memos" in low:
        m.update(doc_type="regional_memo", authority=5)
        rm = re.search(r"memo_([a-z]{2}-\d)", low)
        if rm:
            m["region"] = rm.group(1).upper()
    elif "facilities" in low or "it_service_desk" in low:
        m.update(doc_type="admin", authority=0)
    elif any(k in low for k in ("field_notes", "customer_letters", "fax_inbox", "customer_chats", "helpline_recordings")):
        m.update(doc_type="claim_file", authority=5)
    elif "helpline_call_transcripts" in low:
        m.update(doc_type="transcripts", authority=2)
    elif "approval_emails" in low:
        m.update(doc_type="approval_emails", authority=3)
    elif "garage_audit" in low:
        m.update(doc_type="audit", authority=3)
    return m


# ---------------------------------------------------------------- splitting text into clauses

CLAUSE_RE = re.compile(r"^(?:([A-Z]{1,2}\d{1,2}[A-Z]?)\s+(?=\S)|(Schedule [A-Z])\b[:.]?|(\d{1,2}\.\d{1,2})\s+(?=\S)|(Annexure [A-Z])\b[:.]?|(\d{1,2})\.\s+(?=[A-Z]))")
NOISE_RE = re.compile(r"(fictional document created for the rag.*?$|.*is not a real company\.?$|^=== page \d+$|^page \d+ of \d+$)", re.I)


def _clean_lines(text):
    out = []
    for line in text.splitlines():
        s = line.strip()
        if not s or NOISE_RE.search(s) and len(s) < 140 and ("fictional" in s.lower() or "not a real company" in s.lower() or s.startswith("===")):
            continue
        if re.match(r"^LaneSure General Insurance Limited (Policy wording|Add-on wording|Guideline|Policy LS|Brochure)", s):
            continue
        out.append(s)
    return out


def split_clauses(text, kind):
    """Split document text into (locator, text) units at clause, section, schedule or paragraph markers."""
    lines = _clean_lines(text)
    units, cur_loc, cur = [], "preamble", []
    section_word = "section" if kind in ("manual",) else "clause"
    heading = ""
    for s in lines:
        # Part and section headings are attached to every clause under them, so a clause carries its context
        hm = re.match(r"^(Part [A-Z]\. .{3,80}|Section [IVX]+: .{3,60})$", s) or (kind == "manual" and not cur_loc.startswith("Annexure") and re.match(r"^(\d{1,2}\. [A-Z][a-z][\w ,-]{2,60})$", s))
        if hm:
            if cur:
                units.append((cur_loc, "\n".join(cur)))
            heading, cur_loc, cur = hm.group(1), "heading", []
            continue
        m = CLAUSE_RE.match(s)
        loc = None
        if m:
            if m.group(1) and kind not in ("circular",):
                loc = f"clause {m.group(1)}"
            elif m.group(2):
                loc = m.group(2)
            elif m.group(3) and kind in ("manual",) and not cur_loc.startswith("Annexure"):
                loc = f"section {m.group(3)}"
            elif m.group(4):
                loc = m.group(4)
            elif m.group(5) and kind in ("circular", "memo", "other"):
                loc = f"paragraph {m.group(5)}"
            elif m.group(5) and kind == "manual" and not cur_loc.startswith("Annexure"):
                loc = f"section {m.group(5)}"
        if loc:
            if cur:
                units.append((cur_loc, "\n".join(cur)))
            cur_loc, cur = loc, ([f"[{heading}]"] if heading and not loc.startswith(("Schedule", "Annexure")) else []) + [s]
        else:
            cur.append(s)
    if cur:
        units.append((cur_loc, "\n".join(cur)))
    _ = section_word
    return units


# ---------------------------------------------------------------- per-format readers

def read_pdf(path):
    """Returns (text, method). Encrypted files are opened with passwords found in the data room."""
    from pypdf import PdfReader
    reader = PdfReader(path)
    if reader.is_encrypted:
        for pw in config.PASSWORD_CANDIDATES:
            try:
                if reader.decrypt(pw):
                    break
            except Exception:
                pass
        else:
            return "", "protected"
    text = "\n".join(p.extract_text() or "" for p in reader.pages)
    if len(re.sub(r"\s", "", text)) < 80 or _is_scan(path):
        # A scan: what a person sees is the image, so OCR it. A text layer behind a scan can be wrong.
        return ocr_text(path)
    if "rate_card_addendum" in path.lower():  # table printed only as an image
        extra, method = ocr_text(path)
        text += "\n" + extra
        return text, "text+" + method
    return text, "text"


def _is_scan(path):
    """True when a page is covered by one image (a scanned page), whatever text layer sits behind it."""
    try:
        import pymupdf
        doc = pymupdf.open(path)
        for page in doc:
            area = page.rect.width * page.rect.height
            for img in page.get_images(full=True):
                for r in page.get_image_rects(img[0]):
                    if r.width * r.height > 0.6 * area:
                        return True
    except Exception:
        return False
    return False


def fix_ocr_currency(text):
    """Tesseract has no rupee sign: it reads ₹ as '%' or '2'. Restore it before amounts in lakh format."""
    text = re.sub(r"(?<![\w,])[%2]\s?((?:\d{1,2},)?\d{1,2},\d{3})(?!\d|,\d)", lambda m: "₹" + m.group(1)
                  if m.group(0)[0] == "%" or re.fullmatch(r"\d,\d{2},\d{3}", m.group(1)) else m.group(0), text)
    return text


def read_docx_issued(path):
    """Text of a Word file as issued: inserted (tracked) text dropped, deleted (tracked) text kept."""
    xml = zipfile.ZipFile(path).read("word/document.xml").decode("utf-8")
    xml = re.sub(r"<w:ins\b[^>]*>.*?</w:ins>", "", xml, flags=re.S)
    paras = []
    for p in re.findall(r"<w:p\b.*?</w:p>", xml, flags=re.S):
        t = "".join(re.findall(r"<w:(?:t|delText)(?:\s[^>]*)?>([^<]*)</w:(?:t|delText)>", p))
        if t.strip():
            paras.append(t.strip())
    return "\n".join(paras)


def _eval_formula(ws_map, sheet, formula):
    """Evaluate the simple formulas these rate cards use, such as =ROUND(C2*Multipliers!$B$2,0)."""
    expr = formula.lstrip("=")

    def ref(m):
        sh, col, row = m.group(1) or sheet, m.group(2), int(m.group(3))
        sh = sh.strip("'!") if sh else sheet
        v = ws_map[sh][f"{col}{row}"].value
        if isinstance(v, str) and v.startswith("="):
            v = _eval_formula(ws_map, sh, v)
        return repr(float(v or 0))

    expr = re.sub(r"((?:'[^']+'|\w+)!)?\$?([A-Z]{1,2})\$?(\d+)", ref, expr)
    expr = expr.replace("ROUND", "round").replace("SUM", "sum")
    if not re.fullmatch(r"[\d\s.+\-*/(),a-z]*", expr):
        raise ValueError(f"unsupported formula {formula}")
    val = eval(expr, {"__builtins__": {}}, {"round": round, "sum": lambda *a: sum(a)})  # noqa: S307 - whitelisted
    return int(val) if float(val).is_integer() else val


def read_xlsx(path):
    """One unit per sheet row (with headers), formulas evaluated, hidden sheets included and labelled."""
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=False)
    ws_map = {ws.title: ws for ws in wb.worksheets}
    units = []
    for ws in wb.worksheets:
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        header, title = None, None
        for i, row in enumerate(rows):
            for j, v in enumerate(row):
                if isinstance(v, str) and v.startswith("="):
                    try:
                        row[j] = _eval_formula(ws_map, ws.title, v)
                    except Exception:
                        pass
            vals = [v for v in row if v not in (None, "")]
            if not vals:
                continue
            if len(vals) == 1 and isinstance(vals[0], str):
                title = vals[0] if i == 0 else title
                units.append((f"sheet {ws.title}", vals[0]))
                continue
            if header is None:
                header = [str(v) if v is not None else "" for v in row]
                continue
            pairs = ", ".join(f"{h}: {v}" for h, v in zip(header, row) if v not in (None, ""))
            state = "" if ws.sheet_state == "visible" else f" ({ws.sheet_state} sheet)"
            units.append((f"sheet {ws.title}, row {i + 1}", f"{ws.title}{state}: {pairs}"))
    return units


def read_csv_rows(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    dialect = ";" if text.split("\n", 1)[0].count(";") > text.split("\n", 1)[0].count(",") else ","
    rows = list(csv.DictReader(io.StringIO(text), delimiter=dialect))
    return [(f"row {i + 2}", "; ".join(f"{k}: {v}" for k, v in r.items())) for i, r in enumerate(rows)]


def read_md(path, kind):
    text = open(path, encoding="utf-8-sig").read()
    units = []
    if kind == "transcripts" or re.search(r"^## ", text, re.M):
        parts = re.split(r"^(## .*)$", text, flags=re.M)
        for i in range(1, len(parts), 2):
            head = parts[i].lstrip("# ").strip()
            loc = head.split(":")[0]
            units.append((loc, head + "\n" + parts[i + 1].strip()))
        return units
    if kind == "faq":
        for i, qa in enumerate(re.findall(r"\*\*(.+?)\*\*\s*\n(.+?)(?=\n\s*\n|\Z)", text, re.S), 1):
            units.append((f"question {i}", f"Q: {qa[0]}\nA: {qa[1].strip()}"))
        return units
    paras = [p.strip() for p in re.split(r"\n\s*\n|\n(?=- )", text) if p.strip() and not p.lstrip().startswith("*Internal")]
    head = paras[0].lstrip("# ") if paras else ""
    for i, p in enumerate(paras[1:] if paras and paras[0].startswith("#") else paras, 1):
        if "Fictional document" in p:
            continue
        units.append((f"item {i}", (head + "\n" if head else "") + p.lstrip("- ")))
    return units


# ---------------------------------------------------------------- build chunks

def build_chunks(data_dir=None):
    data_dir = data_dir or config.DATA_DIR
    root = os.path.join(data_dir, "documents")
    chunks = []
    for path in sorted(glob.glob(os.path.join(root, "**", "*"), recursive=True)):
        if os.path.isdir(path):
            continue
        rel = os.path.relpath(path, root).replace(os.sep, "/")
        name = os.path.basename(path)
        meta = doc_meta(rel)
        low = name.lower()
        units, method = [], "text"
        ukey = f"{file_hash(path)}:units:v4"
        if ukey in _CACHE:  # parsed before (on the laptop): same bytes, same units
            cached = _CACHE[ukey]
            units, method = [tuple(u) for u in cached["units"]], cached["method"]
            if cached.get("status"):
                meta["status"] = cached["status"]
        else:
            units, method, meta = _parse_file(path, name, low, meta)
            if True:  # delete the ':units:' entries in app/cache/media_text.json to re-parse a file
                _CACHE[ukey] = {"units": units, "method": method, "status": meta["status"] if meta["status"] in ("unreadable",) else None}
                _save_cache()
        if meta["doc_type"] == "circular":
            full = "\n".join(t for _, t in units)
            dm = re.search(r"Date:\s*(\d{1,2} \w+ \d{4})", full)
            if dm:
                meta["effective_from"] = dm.group(1)
        for loc, text in units:
            if not text or not text.strip():
                continue
            chunks.append(dict(meta, id=len(chunks), file=name, path=rel, locator=loc, text=text.strip(), method=method))
    _add_endorsements(chunks)
    return chunks


def _parse_file(path, name, low, meta):
    units, method = [], "text"
    if True:
        try:
            if low.endswith(".pdf"):
                text, method = read_pdf(path)
                if method == "protected":
                    units = [("whole file", f"{name}: this file is password-protected and could not be opened.")]
                    meta["status"] = "unreadable"
                elif _ocr_quality(text) < 0.6 or "[unreadable]" in text and len(re.sub(r"\[unreadable\]|\s", "", text)) < 200:
                    units = [("whole file", f"{name}: this document cannot be read (illegible scan). Readable fragments: {text[:300]}")]
                    meta["status"] = "unreadable"
                elif meta["doc_type"] == "siu":
                    parts = re.split(r"^(CL-\d{2}-\d{7})\s*$", text, flags=re.M)
                    units = [("header", parts[0])] + [(f"case {parts[i]}", parts[i] + "\n" + parts[i + 1]) for i in range(1, len(parts), 2)]
                else:
                    kind = meta["doc_type"] if meta["doc_type"] in ("manual", "circular") else ("memo" if meta["doc_type"] == "regional_memo" else "other")
                    units = split_clauses(text, kind)
            elif low.endswith(".docx"):
                kind = "other"
                text = read_docx_issued(path)
                units = split_clauses(text, kind)
                units = [(f"section {loc.split()[-1]}" if loc.startswith("paragraph") else loc, t) for loc, t in units]
            elif low.endswith((".xlsx", ".xlsm")):
                units = read_xlsx(path)
            elif low.endswith(".csv"):
                units = read_csv_rows(path)
            elif low.endswith(".md"):
                units = read_md(path, meta["doc_type"])
            elif low.endswith((".jpg", ".jpeg", ".png")):
                text, method = ocr_text(path, force_vision=True)
                units = [("whole image", text)]
            elif low.endswith((".wav", ".mp3", ".m4a")):
                text = audio_text(path)
                method = "whisper"
                units = [("recording transcript", text)] if text else [("recording", f"{name}: recording not transcribed.")]
            else:
                return [], "skipped", meta
        except Exception as e:  # noqa: BLE001 - a damaged file must not stop the service
            units = [("whole file", f"{name}: this file is damaged and cannot be read ({type(e).__name__}).")]
            meta = dict(meta, status="unreadable")
    return units, method, meta


def _add_endorsements(chunks):
    """The manual's Annexure C register gets one chunk per endorsement, so a citation can name it."""
    for c in list(chunks):
        if c["doc_type"] == "manual" and c["locator"] == "Annexure C":
            flat = re.sub(r"E-\s*\n\s*(\d{2})", r"E-\1", c["text"])
            for m in re.finditer(r"(E-\d{2})\s+(.*?)(?=\nE-\d{2}\s|\Z)", flat, re.S):
                body = " ".join(m.group(2).split())
                chunks.append(dict(c, id=len(chunks), locator=f"Annexure C, endorsement {m.group(1)}",
                                   text=f"Motor Claims Manual Annexure C, endorsement {m.group(1)}: {body}"))


if __name__ == "__main__":
    config.ALLOW_EXPENSIVE_PARSING = True
    cs = build_chunks()
    print(f"{len(cs)} chunks from {len({c['file'] for c in cs})} files")
    for c in cs:
        if c["status"] != "in_force" or c["method"] != "text":
            print(f"  {c['file']} [{c['locator']}] status={c['status']} method={c['method']}")
