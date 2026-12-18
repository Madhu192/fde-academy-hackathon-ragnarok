"""Deterministic rules: wording version, payable amount, approval authority, garage status, intimation.

Every number here is read from the documents' own text at startup (Schedules A and B, clauses C4A, C7, F1,
add-on N2/N3, SOP section 5, circulars, the garage register and bulletins). Fallback values are the ones in
the kit, used only if a document cannot be parsed. Arithmetic never goes to the LLM.
"""
import re
from datetime import date, datetime, timedelta

MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                       "september", "october", "november", "december"], 1)}


def parse_date(s):
    """'1 October 2026', '2026-10-01', '01/10/2026' or '1 Oct 2026' -> date."""
    if not s:
        return None
    if isinstance(s, date):
        return s
    s = str(s).strip()
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"(\d{1,2})\s+([A-Za-z]{3,9})\s+(\d{4})", s)
    if m:
        mon = next((v for k, v in MONTHS.items() if k.startswith(m.group(2).lower()[:3])), None)
        if mon:
            return date(int(m.group(3)), mon, int(m.group(1)))
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    return None


def fmt_date(d):
    return f"{d.day} {d.strftime('%B %Y')}"


def rupees(n):
    """Indian digit grouping: 274000 -> '2,74,000'."""
    n = int(round(n))
    s = str(abs(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        head = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", head)
        s = head + "," + tail
    return ("-" if n < 0 else "") + "₹" + s


def _money(s):
    return int(re.sub(r"[^\d]", "", s))


def months_between(start, end):
    """Completed months from start to end (wording clause B5)."""
    m = (end.year - start.year) * 12 + (end.month - start.month)
    if end.day < start.day:
        m -= 1
    return max(m, 0)


class Rulebook:
    def __init__(self, chunks):
        self.chunks = chunks
        self.wordings = {}   # 'v4' -> dict of parsed rules
        self.addon = {"zd_claims": 2, "zd_excluded": ["tyre", "battery"], "zd_max_age_years": 5}
        self.sop_limits = {"Claims Executive": 150000, "Claims Manager": 500000}
        self.regions = {"West-3": ["Pune", "Kolhapur", "Satara"], "North-2": ["Delhi", "Gurugram", "Noida", "Ghaziabad"]}
        self.metro = ["Mumbai", "Delhi", "Bengaluru", "Chennai", "Kolkata", "Hyderabad"]
        self.authority_circulars = []
        self.relief_circulars = []
        self.photo_limits = []
        self._parse()

    # ------------------------------------------------------------ parsing the documents
    def _text(self, pred):
        return "\n".join(c["text"] for c in self.chunks if pred(c))

    def _clause(self, file_pred, loc):
        for c in self.chunks:
            if file_pred(c) and c["locator"] == loc:
                return c
        return None

    def _parse(self):
        for c in self.chunks:
            if c["doc_type"] == "wording" and c["status"] == "in_force" and c["version"] not in self.wordings:
                self.wordings[c["version"]] = self._parse_wording(c["file"], c["version"])
        self._parse_addon()
        self._parse_sop()
        self._parse_manual()
        self._parse_circulars()

    def _parse_wording(self, fname, version):
        cl = lambda loc: (self._clause(lambda c: c["file"] == fname, loc) or {}).get("text", "")
        w = {"file": fname, "version": version}
        a1 = cl("clause A1")
        dates = re.findall(r"(\d{1,2} \w+ \d{4})", a1)
        w["start"] = parse_date(dates[0]) if dates else None
        w["end"] = parse_date(dates[1]) if len(dates) > 1 else None
        sa = cl("Schedule A")
        rate = lambda pat, d: (lambda m: 0 if m and m.group(1).lower() == "nil" else (int(m.group(1)) if m else d))(re.search(pat + r"\s+(\d+|Nil)%?", sa, re.I))
        w["dep"] = {"plastic": rate(r"plastic parts", 40), "rubber": rate(r"plastic parts", 40),
                    "nylon": rate(r"plastic parts", 40), "tyre": rate(r"batteries", 50), "battery": rate(r"batteries", 50),
                    "fibreglass": rate(r"Fibreglass components", 30), "glass": rate(r"glass", 0)}
        metal = [int(x) for x in re.findall(r"(?:months|year|years)\s+(\d+)%", sa)]
        w["metal"] = list(zip([6, 12, 24, 36, 48, 60, 120, 10 ** 6], metal)) if len(metal) == 8 else \
            [(6, 0), (12, 5), (24, 10), (36, 15), (48, 25), (60, 35), (120, 40), (10 ** 6, 50)]
        sb = cl("Schedule B")
        ded = re.findall(r"([\d,]+)\s*cc\s*₹\s*([\d,]+)", sb)
        w["ded"] = {"limit_cc": _money(ded[0][0]) if ded else 1500, "low": _money(ded[0][1]) if ded else 1500,
                    "high": _money(ded[1][1]) if len(ded) > 1 else 2500}
        c4a = cl("clause C4A")
        m = re.search(r"up to ₹\s*([\d,]+)", c4a)
        w["con_cap"] = _money(m.group(1)) if m else None
        m = re.search(r"exceeds (\d+)% of the IDV", cl("clause C7"))
        w["ctl_pct"] = int(m.group(1)) if m else 75
        m = re.search(r"within (\d+) (hours|days)", cl("clause F1"))
        w["f1"] = (int(m.group(1)), m.group(2)) if m else None
        m = re.search(r"above ₹\s*([\d,]+) needs a physical survey", cl("clause F3"))
        w["photo_limit"] = _money(m.group(1)) if m else 50000
        return w

    def _parse_addon(self):
        n3 = self._text(lambda c: c["doc_type"] == "addon_wording" and c["locator"] == "clause N3")
        m = re.search(r"first (\w+) own-damage claims", n3)
        words = {"one": 1, "two": 2, "three": 3, "four": 4}
        if m:
            self.addon["zd_claims"] = words.get(m.group(1), 2)
        n4 = self._text(lambda c: c["doc_type"] == "addon_wording" and c["locator"] == "clause N4")
        m = re.search(r"not more than (\d+) years", n4)
        if m:
            self.addon["zd_max_age_years"] = int(m.group(1))

    def _parse_sop(self):
        s5 = self._text(lambda c: c["doc_type"] == "sop" and c["locator"] == "section 5")
        for role in ("Claims Executive", "Claims Manager"):
            m = re.search(role + r" approves[^₹]*₹\s*([\d,]+)", s5)
            if m:
                self.sop_limits[role] = _money(m.group(1))

    def _parse_manual(self):
        for c in self.chunks:
            if c["doc_type"] != "manual":
                continue
            m = re.search(r"Region ([\w-]+): The claims region made up of (.+?)\.", c["text"].replace("\n", " "))
            if m:
                self.regions[m.group(1)] = [x.strip() for x in re.split(r",|\band\b", m.group(2)) if x.strip()]
            m = re.search(r"Metro City: Each of the following cities[^:]*: (.+?)\. A city", c["text"].replace("\n", " "))
            if m:
                self.metro = [x.strip() for x in re.split(r",|\band\b", m.group(1)) if x.strip()]

    def _parse_circulars(self):
        by_file = {}
        for c in self.chunks:
            if c["doc_type"] in ("circular", "regional_memo") and c["status"] == "in_force":
                by_file.setdefault(c["file"], []).append(c)
        for f, cs in by_file.items():
            text = " ".join(" ".join(c["text"].split()) for c in cs)
            text = text.replace("Rs ", "₹").replace("Rs.", "₹").replace("%", "₹") if "Rs" in text else text
            meta = cs[0]
            issued = parse_date((re.search(r"Date:\s*(\d{1,2} \w+ \d{4})", text) or [None, None])[1])
            rm = re.search(r"Region ((?:North|South|East|West)-\d)", text)
            region = rm.group(1) if rm else None
            cities = [r for r, cl in self.regions.items() if r.lower() in text.lower() or any(x in text for x in cl)]
            # approval authority changes (circulars) and regional memos
            m = re.search(r"Claims Executive (?:may )?approves? a payable amount up to ₹\s*([\d,]+)", text)
            if m:
                win = re.search(r"intimated on or after (\d{1,2} \w+ \d{4})(?: and before (\d{1,2} \w+ \d{4}))?", text)
                self.authority_circulars.append({
                    "file": f, "issued": issued, "exec_limit": _money(m.group(1)),
                    "region": region or (cities[0] if cities else None),
                    "flood_only": bool(re.search(r"flood|rainfall|waterlogging", text, re.I)),
                    "from": parse_date(win.group(1)) if win else None,
                    "to": parse_date(win.group(2)) if win and win.group(2) else None,
                    "regional_memo": meta["doc_type"] == "regional_memo",
                    "locator": next((c["locator"] for c in cs if "approves" in c["text"]), "paragraph 2")})
            # intimation relief
            m = re.search(r"intimated within (\d+) days of the loss is treated as intimated on time", text)
            if m:
                win = re.search(r"between (\d{1,2} \w+ \d{4}) and (\d{1,2} \w+ \d{4}) in ([\w ,]+?)\.", text)
                cl = [x.strip() for x in re.split(r",|\band\b", win.group(3)) if x.strip()] if win else []
                self.relief_circulars.append({
                    "file": f, "days": int(m.group(1)), "from": parse_date(win.group(1)) if win else None,
                    "to": parse_date(win.group(2)) if win else None, "cities": cl,
                    "flood_only": bool(re.search(r"flood|rainfall", text, re.I)),
                    "locator": next((c["locator"] for c in cs if "treated as intimated on time" in c["text"]), "paragraph 2")})
            # photo-assessment limit chain
            m = re.search(r"assessed on photographs when the garage estimate is up to ₹\s*([\d,]+)", text)
            if m:
                eff = re.search(r"(?:With effect from|from) (\d{1,2} \w+ \d{4})", text)
                self.photo_limits.append({"file": f, "limit": _money(m.group(1)), "from": parse_date(eff.group(1)) if eff else issued,
                                          "withdrawn": None, "no": meta.get("circular_no"),
                                          "collision_only": "collision" in text.lower()})
            m = re.search(r"Circular (LS/CL/\d{4}/\d+) on photo assessment is withdrawn with effect from (\d{1,2} \w+ \d{4})", text)
            if m:
                self._withdrawals = getattr(self, "_withdrawals", []) + [(m.group(1), parse_date(m.group(2)), f)]
        for no, d, f in getattr(self, "_withdrawals", []):
            for p in self.photo_limits:
                if p["no"] == no:
                    p["withdrawn"] = (d, f)

    # ------------------------------------------------------------ wording version
    def version_for(self, start_date):
        """Clause A2: the policy start date picks the wording, for the whole policy year."""
        d = parse_date(start_date)
        best = None
        for v, w in sorted(self.wordings.items(), key=lambda kv: kv[1]["start"] or date.min):
            if w["start"] and d >= w["start"] and (not w.get("end") or d <= w["end"]):
                best = v
            elif w["start"] and d >= w["start"]:
                best = v
        return best or "v3"

    def current_version(self, today):
        return self.version_for(today)

    # ------------------------------------------------------------ payable amount
    def metal_rate(self, w, months):
        for upto, pct in w["metal"]:
            if months <= upto:
                return pct
        return w["metal"][-1][1]

    def payable(self, db, claim_no):
        """Clause C8 of the governing wording, step by step. Returns a dict with value, steps and sources."""
        cl = db.one("SELECT * FROM claims WHERE claim_no=?", (claim_no,))
        if not cl:
            return None
        pol = db.one("SELECT * FROM policies WHERE policy_no=?", (cl["policy_no"],))
        items = db.all("SELECT * FROM claim_items WHERE claim_no=? ORDER BY item_id", (claim_no,))
        v = self.version_for(pol["start_date"])
        w = self.wordings[v]
        notes, sources = [], [f"{w['file']}, clause C8", f"{w['file']}, Schedule A", f"{w['file']}, Schedule B"]
        if pol.get("wording_version") and pol["wording_version"] != v:
            notes.append(f"The policy record says {pol['wording_version']}, but clause A2 picks {v} from the start date {pol['start_date']}.")
        loss, reg, start = parse_date(cl["loss_date"]), parse_date(pol["registration_date"]), parse_date(pol["start_date"])
        age = months_between(reg, loss)
        addons = [a.strip().upper() for a in (pol.get("addons") or "").split(",") if a.strip()]

        zd_applies, zd_note = False, None
        if "ZD" in addons:
            yr_end = date(start.year + 1, start.month, start.day) - timedelta(days=1) if not (start.month == 2 and start.day == 29) else date(start.year + 1, 2, 28)
            others = db.all("SELECT claim_no, intimation_date, status FROM claims WHERE policy_no=? ORDER BY intimation_date, claim_no", (cl["policy_no"],))
            counted = [o for o in others if o["status"] != "rejected" and start <= parse_date(o["intimation_date"]) <= yr_end]
            rank = next((i for i, o in enumerate(counted, 1) if o["claim_no"] == claim_no), None)
            zd_applies = rank is not None and rank <= self.addon["zd_claims"]
            zd_note = (f"Nil Depreciation applies: this is claim {rank} of the policy year (clause N3 covers the first {self.addon['zd_claims']})."
                       if zd_applies else
                       f"Nil Depreciation does not apply: this is claim {rank} intimated in the policy year, and clause N3 covers only the first {self.addon['zd_claims']}, so Schedule A applies in full.")
            sources += ["03_Addon_Covers_Wording.pdf, clause N1", "03_Addon_Covers_Wording.pdf, clause N3"]
            age_at_start = months_between(reg, start) / 12
            if age_at_start > self.addon["zd_max_age_years"]:
                notes.append(f"Records disagree with the rules: the car was {age_at_start:.1f} years old at the policy start, above the {self.addon['zd_max_age_years']}-year limit in clause N4, yet the policy carries Nil Depreciation. The add-on is applied as recorded; flag this for a Claims Manager.")

        gross = sum((it["part_cost"] or 0) + (it["labour_cost"] or 0) for it in items)
        parts_after, labour, consumables, excluded, lines = 0, 0, 0, 0, []
        for it in items:
            mat = (it["material"] or "").lower()
            cost, lab = it["part_cost"] or 0, it["labour_cost"] or 0
            if cl["cause"] == "flood_engine" and (it["category"] or "") == "engine" and "EP" not in addons:
                excluded += cost + lab
                lines.append(f"{it['part_name']}: excluded, water damage to the engine without Engine Protect (exception E4)")
                if f"{w['file']}, clause E4" not in sources:
                    sources.append(f"{w['file']}, clause E4")
                continue
            if mat == "consumable" or it["category"] == "consumable":
                consumables += cost
                labour += lab
                continue
            if it["action"] and it["action"] != "replace":
                rate = 0
            elif mat == "metal":
                rate = self.metal_rate(w, age)
            else:
                rate = w["dep"].get(mat, 0)
            if zd_applies and mat not in self.addon["zd_excluded"]:
                rate = 0
            after = cost * (100 - rate) / 100
            parts_after += after
            labour += lab
            lines.append(f"{it['part_name']} ({mat}): {rupees(cost)} less {rate}% = {rupees(after)}; labour {rupees(lab)}")

        con_paid = 0
        if consumables:
            if "CON" in addons:
                con_paid = min(consumables, w["con_cap"]) if w["con_cap"] else consumables
                sources += [f"{w['file']}, clause C4A"]
                lines.append(f"Consumables {rupees(consumables)} paid under the Consumables add-on" + (f", capped at {rupees(w['con_cap'])}" if w["con_cap"] and consumables > w["con_cap"] else ""))
            else:
                lines.append(f"Consumables {rupees(consumables)} not payable without the Consumables add-on (clause C4)")
                sources.append(f"{w['file']}, clause C4")
        cd = w["ded"]["low"] if pol["engine_cc"] <= w["ded"]["limit_cc"] else w["ded"]["high"]
        vd = pol.get("voluntary_deductible") or 0
        ctl = gross > w["ctl_pct"] / 100 * pol["idv"]
        if ctl:
            value = max(pol["idv"] - cd - vd, 0)
            sources.insert(0, f"{w['file']}, clause C7")
            summary = (f"Constructive total loss: the repair estimate before depreciation ({rupees(gross)}) exceeds {w['ctl_pct']}% of the IDV "
                       f"({rupees(pol['idv'])}), so LaneSure pays the IDV less the compulsory deductible {rupees(cd)} and voluntary deductible {rupees(vd)} = {rupees(value)} (clause C7).")
        else:
            value = max(round(parts_after + labour + con_paid - cd - vd), 0)
            summary = (f"Parts after depreciation {rupees(parts_after)} + labour {rupees(labour)}" + (f" + consumables {rupees(con_paid)}" if con_paid else "") +
                       f" - compulsory deductible {rupees(cd)} - voluntary deductible {rupees(vd)} = {rupees(value)} (clause C8).")
        if zd_note:
            lines.insert(0, zd_note)
        return {"value": int(value), "version": v, "wording_file": w["file"], "ctl": ctl, "age_months": age, "addons": addons,
                "steps": lines, "summary": summary, "notes": notes, "sources": list(dict.fromkeys(sources)),
                "claim": cl, "policy": pol, "gross": gross}

    # ------------------------------------------------------------ approval authority
    def region_of(self, city):
        for r, cities in self.regions.items():
            if city and city.lower() in [c.lower() for c in cities]:
                return r
        return None

    def approver(self, db, claim_no, today):
        pay = self.payable(db, claim_no)
        if not pay:
            return None
        cl, amount = pay["claim"], pay["value"]
        sources = ["04_Claims_Desk_SOP.docx, section 5"]
        if pay["ctl"]:
            return {"role": "Head of Claims", "amount": amount, "reason": "Every constructive total loss goes to the Head of Claims (manual 8.3, SOP section 5).",
                    "sources": sources + ["16_Motor_Claims_Manual_2026.pdf, section 8.3"] + pay["sources"][:1], "payable": pay}
        exec_limit, mgr_limit, why = self.sop_limits["Claims Executive"], self.sop_limits["Claims Manager"], "SOP section 5"
        region = self.region_of(cl["loss_city"])
        flood = cl["cause"].startswith("flood")
        intim = parse_date(cl["intimation_date"])
        for c in self.authority_circulars:
            if c["region"] and region and c["region"].replace("Region ", "") != region:
                continue  # manual 2.6: a regional instruction applies only in its region
            if c["flood_only"] and not flood:
                continue
            if c["from"] and intim < c["from"] or c["to"] and intim >= c["to"]:
                continue
            if c["issued"] and parse_date(today) < c["issued"]:
                continue
            exec_limit, why = c["exec_limit"], f"{c['file']} ({c['locator']})"
            sources.insert(0, f"{c['file']}, {c['locator']}")
        if amount <= exec_limit:
            role = "Claims Executive"
        elif amount <= mgr_limit:
            role = "Claims Manager"
        else:
            role = "Head of Claims"
        reason = (f"The payable amount is {rupees(amount)}. Under {why} a Claims Executive approves up to {rupees(exec_limit)} "
                  f"and a Claims Manager up to {rupees(mgr_limit)}; authority is decided by the payable amount, not the estimate (manual 8.2).")
        return {"role": role, "amount": amount, "reason": reason, "payable": pay,
                "sources": list(dict.fromkeys(sources + ["16_Motor_Claims_Manual_2026.pdf, section 8.1", "database: claims, claim_items, policies"]))}

    # ------------------------------------------------------------ intimation on time
    def intimation(self, db, claim_no):
        cl = db.one("SELECT * FROM claims WHERE claim_no=?", (claim_no,))
        pol = db.one("SELECT * FROM policies WHERE policy_no=?", (cl["policy_no"],))
        v = self.version_for(pol["start_date"])
        w = self.wordings[v]
        loss, intim = parse_date(cl["loss_date"]), parse_date(cl["intimation_date"])
        n, unit = w["f1"] or (48, "hours")
        limit_days = n / 24 if unit == "hours" else n
        src = [f"{w['file']}, clause F1"]
        rule = f"clause F1 of wording {v}: within {n} {unit}"
        for r in self.relief_circulars:
            if r["from"] and not (r["from"] <= loss <= r["to"]):
                continue
            if r["cities"] and cl["loss_city"] not in r["cities"]:
                continue
            if r["flood_only"] and not cl["cause"].startswith("flood"):
                continue
            limit_days, rule = r["days"], f"relief circular {r['file']} ({r['locator']}): within {r['days']} days for these losses"
            src.insert(0, f"{r['file']}, {r['locator']}")
        late_days = (intim - loss).days
        on_time = late_days <= limit_days
        return {"on_time": on_time, "days": late_days, "rule": rule, "sources": src + ["database: claims, policies"],
                "loss": loss, "intimation": intim, "version": v}

    # ------------------------------------------------------------ photo-assessment limit
    def photo_limit(self, on_date, cause="collision"):
        d = parse_date(on_date)
        v = self.current_version(d)
        limit, src = self.wordings[v]["photo_limit"], ["04_Claims_Desk_SOP.docx, section 4"]
        for p in sorted(self.photo_limits, key=lambda p: p["from"] or date.min):
            if p["collision_only"] and cause != "collision":
                continue
            if p["from"] and p["from"] <= d and not (p["withdrawn"] and p["withdrawn"][0] <= d):
                limit, src = p["limit"], [f"{p['file']}, paragraph 1"]
        return limit, src
