"""Document numbers: find candidates, learn the project's numbering pattern, read fields out of it.

Every project numbers its documents differently (ABC-IN-SP-0001, 1234-50-IC-SPC-001, PRJ-ORG-ZZ-XX-DR-I-0001 ...).
Nothing here is hard-coded per project. Instead:

1. candidates(): every token that looks like a document number (3+ segments joined by - or _, letters and digits)
   in the file name, title block, header / footer and cover text.
2. learn(): group the candidates of the whole bid package by shape (segment count + letter/number per segment).
   For each frequent shape, look at every position: how many different values, letters or numbers, and how many
   of its values are known discipline / document-type codes (codes.yaml). That tells which position is the
   discipline code, which is the document type and which is the running number.
3. parse(): read a document number with the learned patterns -> {'disc': 'IN', 'type': 'SP', ...}.

A project can pin the pattern instead (project.yaml 'docno_regex' with named groups disc / type).
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

SEP = r"[-_]"
SEG = r"[A-Z0-9]{1,12}"
CAND_RE = re.compile(rf"(?<![A-Z0-9])({SEG}(?:{SEP}{SEG}){{2,9}})(?![A-Z0-9])")
REV_SEG = re.compile(r"^(REV|R)[0-9A-Z]{0,2}$|^REV$")
REV_RE = re.compile(r"(?:(?<![A-Z0-9])REV(?:ISION)?\.?\s*(?:NO\.?)?\s*[:.\-_]?\s*|[_\-\s]R(?=[0-9A-Z]{1,2}\b))([0-9]{1,2}[A-Z]?|[A-Z][0-9]?)(?![A-Z0-9])")
DATE_RE = re.compile(r"^(19|20)\d\d[-_](0?[1-9]|1[0-2])[-_]\d{1,2}$|^\d{1,2}[-_]\d{1,2}[-_](19|20)\d\d$")
JUNK = {"ISO", "IEC", "API", "ASME", "ANSI", "NFPA", "BS", "EN", "IEEE", "ISA", "DIN", "ASTM", "NACE", "JIS", "KS", "UL", "IP",
        "CL", "SCH", "DN", "NPS", "PN"}


def seg_class(s: str) -> str:
    if s.isdigit():
        return "N"
    if s.isalpha():
        return "A"
    return "X"


def split(docno: str) -> list[str]:
    return re.split(SEP, docno)


def shape(docno: str) -> str:
    """'A-A-A-N' style key (separators kept so ABC-IN_SP differs from ABC_IN_SP)."""
    parts = re.split(f"({SEP})", docno)
    return "".join(seg_class(p) if i % 2 == 0 else p for i, p in enumerate(parts))


def _clean(tok: str) -> str:
    segs = re.split(f"({SEP})", tok)
    vals, seps = segs[0::2], segs[1::2]
    # the number ends where the separator changes and a revision or a title word follows:
    #   XYZ-GN-SP-0001_REV0_PROJECT, ABC-IN-SP-0001_INSTRUMENT_SPEC
    for i in range(3, len(vals)):
        if seps[i - 1] != seps[0] and (REV_SEG.match(vals[i]) or vals[i].isalpha() and len(vals[i]) >= 4):
            vals, seps = vals[:i], seps[:i - 1]
            break
    # drop a trailing revision part: ..._REV, ..._R0, ..._RA  or a short tail after a different separator
    while len(vals) > 3:
        last = vals[-1]
        if len(vals) > 4 and vals[-2] in ("REV", "R") and len(last) <= 2:      # ..._REV_B
            vals, seps = vals[:-2], seps[:-2]
            continue
        if REV_SEG.match(last):
            vals, seps = vals[:-1], seps[:-1]
            continue
        main = Counter(seps[:-1]).most_common(1)[0][0] if len(seps) > 1 else seps[0]
        if seps[-1] != main and len(last) <= 2 or last.isalpha() and len(last) == 1 and vals[-2].isdigit():
            vals, seps = vals[:-1], seps[:-1]
            continue
        break
    out = vals[0]
    for s, v in zip(seps, vals[1:]):
        out += s + v
    return out


def ok_candidate(tok: str) -> bool:
    if not (7 <= len(tok) <= 60):
        return False
    segs = split(tok)
    if len(segs) < 3:
        return False
    if not re.search(r"[A-Z]", tok) or not re.search(r"\d", tok):
        return False
    if DATE_RE.match(tok):
        return False
    if segs[0] in JUNK:
        return False
    if all(len(s) == 1 for s in segs):
        return False
    if not any(len(s) >= 2 and s.isdigit() or (len(s) >= 3 and re.search(r"\d", s)) for s in segs):
        return False
    return True


def candidates(text: str, limit: int = 12) -> list[str]:
    """Document-number-like tokens in reading order, unique."""
    if not text:
        return []
    up = text.upper().replace("–", "-").replace("—", "-")
    out, seen = [], set()
    for m in CAND_RE.finditer(up):
        tok = _clean(m.group(1))
        if ok_candidate(tok) and tok not in seen:
            seen.add(tok)
            out.append(tok)
            if len(out) >= limit:
                break
    return out


REV_TAIL = re.compile(r"\d[_-]([A-Z])(?![A-Z0-9])")


def find_rev(*texts: str) -> str:
    """Revision from the first text that has one. The first text is the file name: there a single letter
    after the running number (ABC_IN_DS_001_A) also counts."""
    for i, t in enumerate(texts):
        if not t:
            continue
        m = REV_RE.search(t.upper())
        if m:
            return m.group(1)
        if i == 0:
            m = REV_TAIL.search(t.upper())
            if m:
                return m.group(1)
    return ""


# ---------------------------------------------------------------- learning the project's numbering

def _code_sets(codes: dict) -> tuple[dict, dict]:
    disc = defaultdict(set)
    for k, v in codes.get("disciplines", {}).items():
        for c in v.get("codes", []):
            disc[str(c).upper()].add(k)
    typ = defaultdict(set)
    for k, v in codes.get("doctypes", {}).items():
        for c in v.get("codes", []):
            typ[str(c).upper()].add(k)
    return disc, typ


def learn(numbers: list[str], codes: dict, min_share: float = 0.03, min_count: int = 3) -> list[dict]:
    """Patterns of a bid package. numbers = one or more candidate per file (best first)."""
    disc_codes, type_codes = _code_sets(codes)
    groups = defaultdict(list)
    for n in set(numbers):
        groups[shape(n)].append(n)
    total = sum(len(v) for v in groups.values()) or 1
    pats = []
    for key, nums in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        if len(nums) < min_count or len(nums) / total < min_share and len(nums) < 10:
            continue
        cols = list(zip(*[split(n) for n in nums]))
        fields = []
        for i, col in enumerate(cols):
            cnt = Counter(col)
            distinct = len(cnt)
            cls = Counter(seg_class(v) for v in col).most_common(1)[0][0]
            ds = sum(c for v, c in cnt.items() if v in disc_codes) / len(col)
            ts = sum(c for v, c in cnt.items() if v in type_codes) / len(col)
            fields.append({"pos": i, "cls": cls, "distinct": distinct, "top": cnt.most_common(8),
                           "disc_score": round(ds, 2), "type_score": round(ts, 2), "role": ""})
        _roles(fields, len(nums))
        pats.append({"shape": key, "count": len(nums), "share": round(len(nums) / total, 3), "example": sorted(nums)[0],
                     "fields": fields})
    return pats


def _roles(fields: list[dict], n: int) -> None:
    # running number: the numeric position with the most different values (usually the last numeric one)
    nums = [f for f in fields if f["cls"] in ("N", "X")]
    if nums:
        seq = max(nums, key=lambda f: (f["distinct"], f["pos"]))
        if seq["distinct"] >= max(2, n * 0.3):
            seq["role"] = "seq"
    # project / originator code: (almost) the same value everywhere
    for f in fields:
        if not f["role"] and len(fields) > 3 and f["top"] and f["top"][0][1] >= n * 0.9 and f["distinct"] <= 3:
            f["role"] = "project"
    # discipline and doc type: the pair of free code positions that best matches the dictionaries
    free = [f for f in fields if not f["role"] and f["cls"] in ("A", "X")]
    best, pair = 0.0, (None, None)
    for d in free + [None]:
        for t in free + [None]:
            if d is not None and d is t:
                continue
            s = (d["disc_score"] if d else 0) + (t["type_score"] if t else 0)
            # tie-break: discipline usually comes before the type
            if d and t and d["pos"] < t["pos"]:
                s += 0.01
            if s > best:
                best, pair = s, (d, t)
    d, t = pair
    if d and d["disc_score"] >= 0.3:
        d["role"] = "disc"
    if t and t["type_score"] >= 0.3:
        t["role"] = "type"
    for f in fields:
        if not f["role"]:
            if f["cls"] == "N" and f["distinct"] <= 30:
                f["role"] = "area"          # unit / area / system number
            elif f["cls"] == "N":
                f["role"] = "num"
            else:
                f["role"] = "code"


def parse(docno: str, patterns: list[dict], regex: str = "") -> dict:
    """Fields of one document number: {'disc': 'IN', 'type': 'SP', 'seq': '0001', 'shape': ...}."""
    if not docno:
        return {}
    if regex:
        m = re.match(regex, docno)
        if m:
            g = {k: v for k, v in m.groupdict().items() if v}
            g["shape"] = "regex"
            return g
    key = shape(docno)
    for p in patterns:
        if p["shape"] == key:
            segs = split(docno)
            out = {"shape": key}
            for f in p["fields"]:
                if f["role"] in ("disc", "type", "seq", "project", "area"):
                    out[f["role"]] = segs[f["pos"]]
            return out
    return {}


def pick(cands: list[tuple[str, str]], patterns: list[dict]) -> tuple[str, str]:
    """Choose a file's own document number. cands = [(number, source)] in priority order."""
    known = {p["shape"]: i for i, p in enumerate(patterns)}
    best = None
    for i, (n, src) in enumerate(cands):
        k = known.get(shape(n))
        if k is None:
            continue
        score = (0 if src == "파일명" else 1, k, i)
        if best is None or score < best[0]:
            best = (score, n, src)
    if best:
        return best[1], best[2]
    return cands[0] if cands else ("", "")
