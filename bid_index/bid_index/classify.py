"""Classify scanned records: discipline x document type, instrumentation relevance, title, doc number, review flags.

Order of evidence (the strongest wins, every point is written down as a reason):
  1. the discipline / type code inside the document number (pattern learned from the whole package)
  2. words in the title, file name, file properties and cover (largest text)
  3. words in the original folder names
  4. words counted in the body (keyword counts from the scan)
  5. weak hints: file format (xlsx -> list), sheet size (A1 landscape -> drawing)

People correct rows in the index Excel; the corrections come back as overrides (always win) and, when the
same document-number code is corrected the same way twice, as a learned code (project.yaml 'code_map').
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import PurePosixPath

from . import docno
from .readers import is_drawing_paper
from .terms import flat, inst_score, matcher

W = {
    "code": 6.0,        # discipline / type code in the document number
    "code_loose": 2.0,  # a known code somewhere in the number (no learned pattern)
    "title": 3.0,       # one title word
    "title_long": 4.0,  # a title phrase of 2+ words
    "title_cap": 10.0,
    "tblock": 1.5,      # word in the title block / header (company names live there too: weaker)
    "tblock_cap": 4.0,
    "path": 2.0,
    "path_cap": 4.0,
    "body_cap": 3.0,    # body keyword counts: at most this much
    "ext": 1.5,
    "paper": 1.0,
    "pid_sheet": 6.0,   # P&ID words on a drawing-size sheet
}
SURE, MAYBE = 6.0, 3.0      # score for 높음 / 보통 confidence
REL_ORDER = ["핵심", "관련", "참고", "무관"]

TITLE_LABEL = re.compile(r"(?:DRAWING\s+|DOCUMENT\s+|DOC\.?\s+)?TITLE\s*[:.]?\s+(.{6,140}?)"
                         r"(?=\s+(?:DWG|DRAWING|DOC(?:UMENT)?\.?\s*NO|DOC\.?\s*NO|NO\.|SCALE|REV|SHEET|PROJECT|CLIENT|JOB)\b|\s*\||$)", re.I)


def _stem(name: str) -> str:
    return name.rsplit(".", 1)[0] if "." in name else name


def _name_rest(stem: str, dn: str) -> str:
    s = stem.upper()
    for n in sorted({dn, *docno.candidates(stem, 6)} - {""}, key=len, reverse=True):
        s = s.replace(n, " ")
    s = re.sub(r"(?<![A-Z0-9])REV(?:ISION)?\.?\s*[0-9A-Z]{0,2}(?![A-Z0-9])|(?<![A-Z0-9])R[0-9]{1,2}(?![A-Z0-9])", " ", s)
    s = re.sub(r"[_\-.]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    # back to the original case of the file name where possible
    m = re.search(re.escape(s).replace(r"\ ", r"[\s_\-.]+"), stem, re.I) if s else None
    return (m.group(0).replace("_", " ").strip() if m else s)


def make_title(r: dict, dn: str) -> tuple[str, str]:
    """(title, source)"""
    rest = _name_rest(_stem(r["name"]), dn)
    good_rest = len(re.findall(r"[A-Za-z가-힣]{2,}", rest)) >= 2 and len(rest) >= 8
    if good_rest:
        return rest[:160], "파일명"
    if r.get("meta") and r["meta"].upper() != dn:
        return r["meta"][:160], "파일 속성"
    if is_drawing_paper(r.get("paper", "")):
        m = TITLE_LABEL.search(r.get("tblock", ""))
        if m:
            return m.group(1).strip(" :|")[:160], "타이틀블록"
    big = [b for b in r.get("big", []) if dn not in b.upper() and re.search(r"[A-Za-z가-힣]{3}", b)]
    if big:
        return " / ".join(big[:2])[:160], "표지 큰 글자"
    if rest:
        return rest[:160], "파일명"
    return _stem(r["name"])[:160], "파일명"


class Classifier:
    def __init__(self, codes: dict, project: dict | None = None):
        self.codes = codes
        self.project = project or {}
        self.disc = codes.get("disciplines", {})
        self.types = codes.get("doctypes", {})
        self.rel = codes.get("relevance", {})
        cm = self.project.get("code_map", {}) or {}
        self.disc_codes = defaultdict(set)
        for k, v in self.disc.items():
            for c in v.get("codes", []):
                self.disc_codes[str(c).upper()].add(k)
        for c, k in (cm.get("disc") or {}).items():
            self.disc_codes[str(c).upper()] = {k}
        self.type_codes = defaultdict(set)
        for k, v in self.types.items():
            for c in v.get("codes", []):
                self.type_codes[str(c).upper()].add(k)
        for c, k in (cm.get("type") or {}).items():
            self.type_codes[str(c).upper()] = {k}
        self.m_disc = {k: matcher(v.get("title", [])) for k, v in self.disc.items()}
        self.m_path = {k: matcher(v.get("path", []) + v.get("title", [])) for k, v in self.disc.items()}
        self.m_type = {k: matcher(v.get("title", [])) for k, v in self.types.items()}
        self.disc_terms = {k: {flat(t) for t in v.get("title", [])} for k, v in self.disc.items()}
        self.pid_m = matcher(self.types.get("PID", {}).get("title", []))
        self.regex = self.project.get("docno_regex", "")
        self.patterns: list[dict] = []

    # ------------------------------------------------------------ whole package

    def learn_numbers(self, recs: list[dict]) -> list[dict]:
        nums = []
        for r in recs:
            if r.get("dup_of"):
                continue
            # file name candidates are the most reliable; title block / cover only the first two
            nums += [c for c, s in r.get("cands", []) if s == "파일명"][:2]
            nums += [c for c, s in r.get("cands", []) if s != "파일명"][:2]
        self.patterns = docno.learn(nums, {"disciplines": {k: {"codes": list({c for c, ks in self.disc_codes.items() if k in ks})}
                                                          for k in self.disc},
                                            "doctypes": {k: {"codes": list({c for c, ks in self.type_codes.items() if k in ks})}
                                                         for k in self.types}})
        return self.patterns

    def run(self, recs: list[dict], overrides: dict | None = None) -> list[dict]:
        if not self.patterns:
            self.learn_numbers(recs)
        overrides = overrides or {}
        out = []
        by_id = {}
        for r in recs:
            if r.get("dup_of") and r["dup_of"] in by_id:
                c = dict(by_id[r["dup_of"]])
                c.update(id=r["id"], src=r["src"], name=r["name"], dup_of=r["dup_of"],
                         review=["중복 파일 (같은 내용이 이미 있음)"], folder="")
            else:
                c = self.one(r)
            if r["kind"] == "archive":
                c.update(relevance="", rel_ev="압축 파일 - 안의 파일을 따로 분류", review=[], discipline=c["discipline"])
            ov = overrides.get(r.get("sha1") or "") or overrides.get(r["src"])
            if ov:
                self._apply_override(c, ov)
            by_id[r["id"]] = c
            out.append(c)
        return out

    # ------------------------------------------------------------ one file

    def one(self, r: dict) -> dict:
        cands = [tuple(x) for x in r.get("cands", [])]
        dn, dn_src = docno.pick(cands, self.patterns)
        fields = docno.parse(dn, self.patterns, self.regex)
        title, title_src = make_title(r, dn)
        rev = docno.find_rev(_stem(r["name"]), r.get("tblock", ""))
        kw = r.get("kw", {})
        inst = inst_score(kw, self.codes)

        d_score, d_ev = self._disc(r, dn, fields, title, kw, inst)
        t_score, t_ev = self._type(r, dn, fields, title)
        disc, d_conf = self._pick(d_score)
        dtype, t_conf = self._pick(t_score)
        rel, rel_ev = self._relevance(disc, dtype, inst)

        review = []
        if r["status"] in ("protected", "encrypted", "broken", "empty"):
            review.append("못 읽음: " + r.get("note", r["status"]))
        if not disc:
            review.append("공종을 정하지 못함")
        elif d_conf == "낮음":
            review.append("공종 근거 약함")
        code_d = fields.get("disc")
        if code_d and not self.disc_codes.get(code_d):
            review.append(f"모르는 공종코드 '{code_d}' (같은 코드 2건 이상 고치면 배움)")
        if code_d and disc and disc not in self.disc_codes.get(code_d, set()) and self.disc_codes.get(code_d):
            review.append(f"문서번호 공종코드 '{code_d}'와 제목 판단이 다름")
        if r.get("page_nos"):
            nums = [n for _, n in r["page_nos"]]
            review.append(f"묶음 PDF: 문서번호 {len(set(nums))}개 ({', '.join(nums[:3])}{' …' if len(nums) > 3 else ''})")
        if r["status"] == "scanned" and d_conf != "높음":
            review.append("스캔본 - 이름으로만 분류")

        return {
            "id": r["id"], "src": r["src"], "name": r["name"], "ext": r["ext"], "size": r["size"], "kind": r["kind"],
            "status": r["status"], "note": r.get("note", ""), "pages": r.get("pages", 0), "paper": r.get("paper", ""),
            "sha1": r.get("sha1", ""), "dup_of": r.get("dup_of"),
            "docno": dn, "docno_src": dn_src, "fields": fields, "rev": rev, "title": title, "title_src": title_src,
            "discipline": disc, "disc_conf": d_conf, "disc_ev": d_ev.get(disc, [])[:4] if disc else [],
            "disc_scores": {k: round(v, 1) for k, v in sorted(d_score.items(), key=lambda x: -x[1])[:3]},
            "doctype": dtype, "type_conf": t_conf, "type_ev": t_ev.get(dtype, [])[:4] if dtype else [],
            "relevance": rel, "rel_ev": rel_ev, "inst_score": inst,
            "inst_top": [f"{k}×{n}" for k, n in sorted(kw.items(), key=lambda x: -x[1]) if k in _inst_set(self.codes)][:6],
            "page_nos": r.get("page_nos", []), "review": review, "folder": "", "edited": [],
        }

    def _pick(self, score: dict) -> tuple[str, str]:
        if not score:
            return "", ""
        ranked = sorted(score.items(), key=lambda x: -x[1])
        top, s = ranked[0]
        second = ranked[1][1] if len(ranked) > 1 else 0
        if s < 2:
            return "", ""
        conf = "높음" if s >= SURE and s - second >= 2 else "보통" if s >= MAYBE and s > second else "낮음"
        return top, conf

    def _disc(self, r, dn, fields, title, kw, inst):
        score, ev = defaultdict(float), defaultdict(list)

        def add(k, w, why):
            score[k] += w
            ev[k].append(why)

        code = fields.get("disc")
        if code and self.disc_codes.get(code):
            ks = self.disc_codes[code]
            for k in ks:
                add(k, W["code"] / len(ks), f"문서번호 공종코드 '{code}'")
        elif dn and not fields:
            for seg in docno.split(dn)[1:-1]:
                for k in self.disc_codes.get(seg, ()):
                    if len(seg) >= 2:
                        add(k, W["code_loose"], f"문서번호 안의 코드 '{seg}'")
        text1 = " ".join([title, _stem(r["name"]), r.get("meta", ""), " ".join(r.get("big", []))])
        for k, m in self.m_disc.items():
            got = m.find(text1)
            if got:
                w = min(W["title_cap"], sum(W["title_long"] if " " in t else W["title"] for t in got))
                add(k, w, "제목·파일명: " + ", ".join(sorted(got)[:3]))
            got = m.find(r.get("tblock", ""))
            if got:
                add(k, min(W["tblock_cap"], W["tblock"] * len(got)), "타이틀블록·머리글: " + ", ".join(sorted(got)[:3]))
        parts = PurePosixPath(r["src"].replace("!/", "/")).parts[:-1]
        if parts:
            ptxt = " / ".join(_stem(p) if i == len(parts) - 1 and "." in p else p for i, p in enumerate(parts))
            for k, m in self.m_path.items():
                got = m.find(ptxt)
                if got:
                    add(k, min(W["path_cap"], W["path"] * len(got)), "원본 폴더: " + ", ".join(sorted(got)[:2]))
        for k, terms in self.disc_terms.items():
            n = sum(min(c, 5) for t, c in kw.items() if t in terms)
            if n >= 3:
                add(k, min(W["body_cap"], n / 8), f"본문 키워드 {n}회")
        if inst >= 20 and "INST" in self.disc:
            add("INST", min(W["body_cap"], inst / 40), f"계장 키워드 점수 {inst}")
        return score, ev

    def _type(self, r, dn, fields, title):
        score, ev = defaultdict(float), defaultdict(list)

        def add(k, w, why):
            score[k] += w
            ev[k].append(why)

        code = fields.get("type")
        if code and self.type_codes.get(code):
            ks = self.type_codes[code]
            for k in ks:
                add(k, W["code"] / len(ks), f"문서번호 종류코드 '{code}'")
        elif dn and not fields:
            for seg in docno.split(dn)[1:-1]:
                for k in self.type_codes.get(seg, ()):
                    if len(seg) >= 2:
                        add(k, W["code_loose"], f"문서번호 안의 코드 '{seg}'")
        text1 = " ".join([title, _stem(r["name"]), r.get("meta", ""), " ".join(r.get("big", []))])
        for k, m in self.m_type.items():
            got = m.find(text1)
            if got:
                w = min(W["title_cap"], sum(W["title_long"] if " " in t else W["title"] for t in got))
                add(k, w, "제목·파일명: " + ", ".join(sorted(got)[:3]))
            got = m.find(r.get("tblock", ""))
            if got:
                add(k, min(W["tblock_cap"], W["tblock"] * len(got)), "타이틀블록·머리글: " + ", ".join(sorted(got)[:3]))
        drawing = is_drawing_paper(r.get("paper", ""))
        if drawing:
            if self.pid_m.find(" ".join([title, r.get("tblock", ""), " ".join(r.get("big", []))])):
                add("PID", W["pid_sheet"], f"도면 크기({r['paper']}) + P&ID 표기")
            add("DWG", W["paper"], f"도면 크기 용지({r['paper']})")
        et = self.codes.get("ext_doctype", {}).get(r["ext"])
        if et:
            add(et, W["ext"], f"파일 형식 .{r['ext']}")
        return score, ev

    def _relevance(self, disc, dtype, inst) -> tuple[str, str]:
        R = self.rel
        dname = self.disc.get(disc, {}).get("name", disc)
        tname = self.types.get(dtype, {}).get("name", dtype)
        if disc in R.get("core_disciplines", []):
            return "핵심", f"공종 = {dname}"
        if dtype in R.get("core_doctypes", []):
            return "핵심", f"문서 종류 = {tname}"
        if dtype in R.get("related_doctypes", []):
            return "관련", f"문서 종류 = {tname}"
        if inst >= R.get("core_if_inst_score", 10 ** 9):
            return "핵심", f"{dname or '공종 미상'} 문서지만 계장 키워드 점수 {inst} (기준 {R.get('core_if_inst_score')})"
        if inst >= R.get("related_if_inst_score", 10 ** 9):
            return "관련", f"계장 키워드 점수 {inst} (기준 {R.get('related_if_inst_score')})"
        if disc in R.get("reference_disciplines", []):
            return "참고", f"공종 = {dname} (모든 공종 공통)"
        if dtype in R.get("reference_doctypes", []):
            return "참고", f"문서 종류 = {tname} (모든 공종 공통)"
        if inst >= R.get("reference_if_inst_score", 10 ** 9):
            return "참고", f"계장 키워드 점수 {inst}"
        return "무관", "계장 근거 없음" + (f" (계장 키워드 점수 {inst})" if inst else "")

    # ------------------------------------------------------------ corrections

    def _apply_override(self, c: dict, ov: dict):
        for k in ("discipline", "doctype", "relevance", "folder", "title", "docno", "rev"):
            v = ov.get(k)
            if v not in (None, ""):
                if c.get(k) != v:
                    c["edited"].append(k)
                c[k] = v
        if c["edited"]:
            c["review"] = [x for x in c["review"] if not x.startswith(("공종", "문서번호 공종코드"))]
            if "discipline" in c["edited"]:
                c["disc_conf"], c["disc_ev"] = "사람", ["사람이 고침"]
            if "doctype" in c["edited"]:
                c["type_conf"], c["type_ev"] = "사람", ["사람이 고침"]
            if "relevance" in c["edited"]:
                c["rel_ev"] = "사람이 고침"
            elif "discipline" in c["edited"] or "doctype" in c["edited"]:
                c["relevance"], c["rel_ev"] = self._relevance(c["discipline"], c["doctype"], c["inst_score"])


def _inst_set(codes: dict) -> set:
    return {flat(t) for v in codes.get("inst_terms", {}).values() for t in v}


def learn_codes(items: list[dict], min_votes: int = 2) -> dict:
    """Document-number codes that people corrected the same way at least twice -> project code_map."""
    votes = {"disc": defaultdict(Counter), "type": defaultdict(Counter)}
    for c in items:
        f = c.get("fields") or {}
        if "discipline" in c.get("edited", []) and f.get("disc"):
            votes["disc"][f["disc"]][c["discipline"]] += 1
        if "doctype" in c.get("edited", []) and f.get("type"):
            votes["type"][f["type"]][c["doctype"]] += 1
    out = {"disc": {}, "type": {}}
    for fld in out:
        for code, cnt in votes[fld].items():
            (k, n), *rest = cnt.most_common()
            if n >= min_votes and not (rest and rest[0][1] == n):
                out[fld][code] = k
    return out


def summary(items: list[dict]) -> dict:
    return {
        "relevance": Counter(c["relevance"] for c in items if not c.get("dup_of")),
        "discipline": Counter(c["discipline"] or "-" for c in items if not c.get("dup_of")),
        "review": sum(1 for c in items if c["review"] and not c.get("dup_of")),
    }
