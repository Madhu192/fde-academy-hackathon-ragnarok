"""Garage cashless status on any date: the 1 November register, changed by every later bulletin (manual 12.1).

Bulletin lines are parsed into events (suspended, back, joined), and a 'Correction' line moves an earlier
event's date. For dates before the register, the events are replayed backwards from what they imply.
"""
import re
from datetime import date

from .rules import parse_date, fmt_date

EVENT_RE = re.compile(r"From (\d{1,2} \w+ \d{4}), garage (G-\d{3})\s+([^.]*?)\s+(is suspended|is back|has joined|returned|is removed|has left|is reinstated)", re.I)
CORR_RE = re.compile(r"Correction[^:]*: garage (G-\d{3})[^.]*?(?:returned|suspended|joined)[^.]*? from (\d{1,2} \w+ \d{4}), not (\d{1,2} \w+ \d{4})", re.I)


class GarageTimeline:
    def __init__(self, chunks, db):
        self.db = db
        self.register, self.register_file, self.register_date = {}, None, None
        self.events = []  # (date, garage_id, cashless, file, text)
        for c in chunks:
            if c["doc_type"] == "garage_register" and c["status"] == "in_force":
                self.register_file = c["file"]
                m = re.search(r"(\d{4}-\d{2}-\d{2})", c["file"])
                self.register_date = parse_date(m.group(1)) if m else None
                g = re.search(r"garage_id: (G-\d{3})", c["text"])
                cash = re.search(r"cashless: (\w+)", c["text"])
                since = re.search(r"network_since: ([\d-]+)", c["text"])
                if g and cash:
                    self.register[g.group(1)] = {"cashless": cash.group(1).lower() in ("yes", "true", "1"),
                                                 "since": since.group(1) if since else None, "locator": c["locator"], "text": c["text"]}
        corrections = []
        for c in chunks:
            if c["doc_type"] != "bulletin":
                continue
            for m in EVENT_RE.finditer(c["text"]):
                verb = m.group(4).lower()
                cashless = not ("suspended" in verb or "removed" in verb or "left" in verb)
                self.events.append([parse_date(m.group(1)), m.group(2), cashless, c["file"], c["text"].split("\n")[-1]])
            for m in CORR_RE.finditer(c["text"]):
                corrections.append((m.group(1), parse_date(m.group(2)), parse_date(m.group(3)), c["file"]))
        for gid, right, wrong, f in corrections:
            for e in self.events:
                if e[1] == gid and e[0] == wrong:
                    e[0], e[3] = right, f
        self.events.sort(key=lambda e: e[0])

    def status(self, gid, on):
        """(cashless: bool|None, explanation, sources)."""
        on = parse_date(on)
        g = self.db.one("SELECT * FROM garages WHERE garage_id=?", (gid,))
        name = f"{gid} {g['name']}" if g else gid
        evs = [e for e in self.events if e[1] == gid]
        reg = self.register.get(gid)
        srcs = []
        if self.register_date and on >= self.register_date:
            state = reg["cashless"] if reg else False
            why = f"the network register of {fmt_date(self.register_date)} lists {name} as {'cashless' if state else 'not cashless' if reg else 'not in the network'}"
            if reg:
                srcs.append(f"{self.register_file}, {reg['locator']}")
            for e in evs:
                if self.register_date < e[0] <= on:
                    state = e[2]
                    why = f"the bulletin {e[3]} says from {fmt_date(e[0])} it is {'in' if e[2] else 'suspended from'} the cashless network"
                    srcs.insert(0, f"{e[3]}, garage {gid}")
        else:
            past = [e for e in evs if e[0] <= on]
            future = [e for e in evs if e[0] > on]
            if past:
                e = past[-1]
                state = e[2]
                why = f"the bulletin {e[3]} says from {fmt_date(e[0])} it was {'in' if e[2] else 'suspended from'} the cashless network, and no later change came before {fmt_date(on)}"
                srcs.append(f"{e[3]}, garage {gid}")
            elif future:
                e = future[0]
                state = not e[2]
                why = f"its first recorded change is on {fmt_date(e[0])} ({e[3]}), so before that it was {'cashless' if state else 'not cashless'}"
                srcs.append(f"{e[3]}, garage {gid}")
            elif reg:
                state = reg["cashless"]
                if reg.get("since") and on < parse_date(reg["since"] + "-01"):
                    state = False
                why = f"the register lists {name} as {'cashless' if state else 'not cashless'} (in the network since {reg.get('since')})"
                srcs.append(f"{self.register_file}, {reg['locator']}")
            else:
                return None, f"{gid} is not in the network register or any bulletin.", [self.register_file]
        history = "; ".join(f"{fmt_date(e[0])}: {'joined/back' if e[2] else 'suspended'} ({e[3]})" for e in evs)
        return state, why, srcs, history, name


def labour_rate(chunks, db, gid, operation):
    """Manual 12.2: the rate card's base rate times the multiplier for the garage's city tier."""
    g = db.one("SELECT * FROM garages WHERE garage_id=?", (gid,))
    if not g:
        return None
    op = operation.lower()
    rows = [c for c in chunks if c["doc_type"] == "labour_rates" and "superseded" not in c["text"].lower().split(":")[0]
            and c["locator"].startswith("sheet Rates_")]
    best = None
    for c in rows:
        m = re.search(r"Operation: ([^,]+)", c["text"])
        if m and (m.group(1).lower() in op or any(w in op for w in m.group(1).lower().split())):
            best = c
            if m.group(1).lower() in op:
                break
    if not best:
        return None
    tier = g["city_tier"]
    m = re.search(rf"Tier {tier} \(₹\): ([\d.]+)", best["text"])
    base = re.search(r"Base rate \(₹\): ([\d.]+)", best["text"])
    mult = next((re.search(r"Multiplier: ([\d.]+)", c["text"]).group(1) for c in chunks
                 if c["doc_type"] == "labour_rates" and f"City tier: Tier {tier}," in c["text"] + ","), None)
    return {"amount": int(float(m.group(1))) if m else None, "tier": tier, "garage": g, "row": best,
            "base": base.group(1) if base else None, "multiplier": mult}
