"""v13.19 산출근거 '3_IO근거' - every checklist item with the calculation it drives, numbers put in.

A. 체크리스트 설정별 산출식: one row per checklist item (all of them, also 기록용 / 미적용):
   current value, default, changed or not, "this value -> what x how many = IO" with this project's numbers,
   and what the other choices would give (direct count from the Typical table; plus the full re-calculation
   delta from sheet 9 when it was made).
B. 산출구분별 합계 gets the checklist IDs each origin came from (origin_ids).
C. 사람이 직접 지정한 것: checklist / cable settings changed from default, per-package connection,
   row decisions in STEP 4, symbol overrides, 'ONLY ONE' counts, plot edits, decision log.

Counting units of a typical: rows carry 'source / TYPICAL (IDs)' in basis; train / count copies point at
their original row through src_tag, so copies are counted too. Units = rows of the typical / points per unit.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict

HW = ("AI", "AO", "DI", "DO", "TC/RTD")
TYP_RE = re.compile(r"^(?P<src>.+?) / (?P<typ>[A-Z][A-Z0-9-]+) \((?P<ids>[^)]*)\)")
MAIN_RE = re.compile(r"^(?P<src>[^/]+) / (?P<typ>[A-Z][A-Z0-9-]+)$")        # drawn instrument = the typical's main point
ID_RE = re.compile(r"\b[A-H]\d{2}\b")
PKG_TYPICAL = {"전부 하드와이어": "PKG-HARDWIRED", "벤더PLC+통신": "PKG-COMM", "혼합": "PKG-HYBRID"}
SPARE_IDS = {"H01": ("AI", "TC/RTD"), "H02": ("AO",), "H03": ("DI",), "H04": ("DO",)}


def _hw(rows):
    return [r for r in rows if r.kind != "function" and r.io in HW and r.system not in ("-", "?")]


def _v(x):
    if isinstance(x, float) and x.is_integer():
        return str(int(x))
    return "" if x is None else str(x)


def _resolve(rows):
    """each HW row -> (typical, source key) of the original row it came from (copies included)."""
    by_tag = {}
    for r in rows:
        by_tag.setdefault(r.tag, r)
    out = []
    for r in _hw(rows):
        o, seen = r, 0
        while o.origin in ("트레인복제", "대수복제") and o.src_tag in by_tag and seen < 4:
            o, seen = by_tag[o.src_tag], seen + 1
        m = TYP_RE.match(o.basis or "")
        if m:
            out.append((r, m["typ"], m["ids"], False))
        else:
            mm = MAIN_RE.match(o.basis or "")
            out.append((r, mm["typ"] if mm else "", "", bool(mm)))
    return out


class _Ctx:
    def __init__(self, rows, concept):
        self.c = concept
        self.res = _resolve(rows)
        self.hw = [x[0] for x in self.res]
        self.typ_rows = Counter(t for _, t, _, main in self.res if t and not main)
        self.mains = Counter(t for _, t, _, main in self.res if t and main)
        self.pkg_src = Counter()                         # package typical -> rows that follow C01 (not Package_Concept)
        for r, t, ids, _ in self.res:
            if t.startswith("PKG-") and "C01" in ids:
                self.pkg_src[t] += 1

    def ppu(self, typ, values=None):
        """HW points per unit of a typical (main drawn point excluded), under current or given values."""
        return sum(q for p, q, _ in self.active(typ, values) if p.io in HW)

    def active(self, typ, values=None):
        c = self.c
        old = {}
        try:
            for k, v in (values or {}).items():
                old[k] = c.items[k]["value"]
                c.items[k]["value"] = v
            out = []
            for p in c.points:
                if p.typical != typ or (p.func == "{F}" and p.suffix == ""):
                    continue
                if c.cond_ok(p.cond):
                    q = c.qty(p.qty)
                    if q:
                        out.append((p, q, c.system(p.system)))
            return out
        finally:
            for k, v in old.items():
                c.items[k]["value"] = v

    def units(self, typ):
        if self.mains.get(typ):                          # drawn instruments / valves: one row = one unit
            return self.mains[typ]
        n = self.ppu(typ)
        return round(self.typ_rows.get(typ, 0) / n) if n else 0

    def c01_units(self):
        """package units that follow C01 (the rest are set one by one in Package_Concept)."""
        return sum(round(n / self.ppu(t)) for t, n in self.pkg_src.items() if self.ppu(t))

    def mention(self, iid):
        return sum(1 for r, _, ids, _m in self.res if iid in ID_RE.findall((r.basis or "") + " " + ids))


def _pt(p, q, sy):
    tag = p.func.replace("{F}", "본체").replace("{L}", "") + (p.suffix or "")
    return f"{tag} {p.io}{'×' + str(q) if q != 1 else ''}({sy})"


def _alts(it, c, iid):
    if it["type"] == "ON/OFF":
        return ["OFF" if str(it["value"]).upper() == "ON" else "ON"]
    if it["type"] == "선택":
        return [x for x in it["choices"] if x != str(it["value"])]
    v = it["value"] if isinstance(it["value"], (int, float)) else 0
    if iid in SPARE_IDS:
        return [round(max(0, v - 0.1), 2), round(v + 0.1, 2)]
    if iid == "H05":
        return [8, 32]
    return [v * 2, 0] if v else [1]


def _typ_lines(ctx, iid, values=None):
    """typicals that use this item: (text, hw total, comm total)."""
    c = ctx.c
    typs = []
    for p in c.points:
        blob = f"{p.cond} {p.qty} {p.system}"
        if re.search(rf"\b{iid}\b", blob) and p.typical not in typs:
            typs.append(p.typical)
    lines, tot, comm = [], 0, 0
    for t in typs:
        n = ctx.units(t)
        if not n:
            continue
        rel = [x for x in ctx.active(t, values) if re.search(rf"\b{iid}\b", f"{x[0].cond} {x[0].qty} {x[0].system}")]
        hw = sum(q for p, q, _ in rel if p.io in HW)
        cm = sum(q for p, q, _ in rel if p.io == "COMM")
        tot += n * hw
        comm += n * cm
        pts = " + ".join(_pt(p, q, sy) for p, q, sy in rel) or "해당 점 없음 (0점)"
        lines.append(f"{t} {n}개 × [{pts}] = {n * hw}점" + (f" · 통신 {n * cm}" if cm else ""))
    return lines, tot, comm, bool(typs)


def _spare(ctx, iid, rate):
    ios = SPARE_IDS[iid]
    cnt = Counter((r.system, r.io) for r in ctx.hw if r.origin != "스페어" and r.io in ios)
    parts, tot = [], 0
    for (sy, io), n in sorted(cnt.items()):
        k = math.ceil(n * rate - 1e-9)
        tot += k
        parts.append(f"{sy} {io} ceil({n} × {rate:.0%}) = {k}")
    return parts, tot


def _cards(ctx, ch):
    cnt = Counter((r.system, r.io) for r in ctx.hw)
    parts, tot = [], 0
    for (sy, io), n in sorted(cnt.items()):
        k = math.ceil(n / ch) if ch else 0
        tot += k
        parts.append(f"{sy} {io} ⌈{n}/{ch:g}⌉={k}")
    return parts, tot


def _special(ctx, iid, it, val):
    """(formula, IO now) for items that are not in the Typical table; None = generic."""
    c, hw = ctx.c, ctx.hw
    if iid in SPARE_IDS:
        p, t = _spare(ctx, iid, float(val or 0))
        return " · ".join(p) + f" → 스페어 {t}", t
    if iid == "H05":
        p, t = _cards(ctx, float(val or 16))
        return "카드 = 올림(시스템·IO별 점수 ÷ 채널) · " + " · ".join(p) + f" → 카드 {t}", None
    if iid == "B01":
        g = defaultdict(lambda: [0, set()])
        for r in hw:
            if r.origin == "트레인복제":
                g[r.basis][0] += 1
                g[r.basis][1].add(r.tag.split("-")[0])
        if str(val).upper() != "ON":
            return "OFF → 트레인 노트를 무시 (복제 0)", 0
        t = sum(v[0] for v in g.values())
        parts = [f"{b.split(' (')[0]}: 원본 {n // max(1, len(tr))}점 × 추가 트레인 {len(tr)} = {n}점" for b, (n, tr) in g.items()]
        return " · ".join(parts) + f" → {t}점" if parts else "트레인 노트 없음", t
    if iid == "B03":
        g = Counter(r.basis for r in hw if r.origin == "대수복제")
        if str(val).upper() != "ON":
            return "OFF → 'ONLY ONE IS SHOWN' 노트 무시 (복제 0)", 0
        parts = []
        for b, n in g.items():
            m = re.search(r"실제 (\d+)대", b)
            k = int(m.group(1)) if m else 2
            parts.append(f"{b.split(' (')[0]}: 원본 {n // max(1, k - 1)}점 × ({k}−1) = {n}점")
        return " · ".join(parts) + f" → {sum(g.values())}점" if parts else "해당 노트 없음", sum(g.values())
    if iid == "C01":
        tp = PKG_TYPICAL.get(str(val), "PKG-HYBRID")
        pc = sum(ctx.units(t) for t in ctx.typ_rows if t.startswith("PKG-")) or 0
        n = ctx.c01_units()
        pts = " + ".join(_pt(p, q, sy) for p, q, sy in ctx.active(tp) if p.io in HW) or "하드와이어 없음 (통신만)"
        return (f"{val} → {tp}: C01을 따르는 패키지 단위 {n}개 × [{pts}] = {n * ctx.ppu(tp)}점"
                f" (패키지 단위 전체 {pc}개 중 나머지는 Package_Concept에 개별 지정 → C01 영향 없음)"), n * ctx.ppu(tp)
    if iid == "D01":
        n = ctx.units(str(c.get("D01")))                # motors follow D01: same count, other typical
        pts = " + ".join(_pt(p, q, sy) for p, q, sy in ctx.active(str(val)) if p.io in HW)
        return f"모터 {n}대 × {val} [{pts}] = {n * ctx.ppu(str(val))}점", n * ctx.ppu(str(val))
    if iid == "A04":
        n = sum(1 for r in hw if (r.basis or "").startswith("A04"))
        return (f"{val}: 모터 하드와이어 신호를 통신으로 대체한 점 {n}" if str(val) != "하드와이어"
                else "하드와이어 → 모터 Run/Fault/Start/Stop을 하드와이어 DI/DO로 (모터 Typical D01)"), None
    return None


def _alt_text(ctx, iid, it, alt):
    """direct count of another value for this item (no full re-calculation)."""
    sp = _special(ctx, iid, it, alt)
    if iid in ("B01", "B03", "A04"):
        return None
    if sp is not None:
        f, n = sp
        if iid == "C01":                                 # "<alt> → TYP: …" - the row already starts with "<alt>이면"
            f = f.split(" → ", 1)[-1].split(" (패키지 단위 전체")[0]
        if iid == "D01":
            f = f.replace(f" × {alt} [", " × [")
        return f, n
    lines, tot, comm, used = _typ_lines(ctx, iid, {iid: alt})
    if not used:
        return None
    return " · ".join(lines) or "0점", tot


def explain_settings(rows, concept, sens_c=None):
    ctx = _Ctx(rows, concept)
    full = defaultdict(list)                              # re-calculated delta (sheet 9) when it was made
    if sens_c:
        base, items = sens_c
        for x in items:
            m = x["m"]
            if "오류" not in m:
                full[x["id"]].append(f"{_v(x['alt'])}: HW IO {m.get('HW IO', 0) - base['HW IO']:+d}")
    out = []
    for iid, it in concept.items.items():
        cur, dft = it["value"], it["default"]
        chg = _v(cur) != _v(dft)
        mark = f"사용자 변경 (기본 {_v(dft)} → {_v(cur)})" if chg else "기본값"
        st = it.get("status", "applied")
        if st in ("info", "planned"):
            out.append([iid, it["group"], it["name"], _v(cur), _v(dft), mark,
                        it.get("status_note") or (("기록용 - " if st == "info" else "미적용 - ") + (it.get("effect") or "")),
                        "", "바꿔도 IO 수량 변화 없음", "", it.get("effect", "")])
            continue
        sp = _special(ctx, iid, it, cur)
        if sp is not None:
            formula, now = sp
        else:
            lines, now, comm, used = _typ_lines(ctx, iid)
            if used:
                formula = " · ".join(lines) or "이 프로젝트에 해당 Typical 없음 (0점)"
            else:
                now = ctx.mention(iid) or None
                formula = f"{it.get('effect') or ''}" + (f" (이 항목을 근거로 한 IO {now}점)" if now else "")
        others = []
        for a in _alts(it, concept, iid):
            r = _alt_text(ctx, iid, it, a)
            if r is None:
                continue
            f, n = r
            d = (n - now) if isinstance(n, int) and isinstance(now, int) else None
            others.append(f"{_v(a)}이면 {f}" + (f" ({d:+d})" if d is not None else ""))
        out.append([iid, it["group"], it["name"], _v(cur), _v(dft), mark, formula,
                    now if now is not None else "", " / ".join(others) if others else "오른쪽 '전체 재계산' 칸 참고",
                    " · ".join(full.get(iid, [])) or ("(빠르게 모드 - 재계산 안 함)" if not sens_c else "변화 없음"),
                    it.get("effect", "")])
    return out


def origin_ids(rows):
    """origin -> checklist IDs its rows came from (for the 산출구분 table)."""
    g = defaultdict(Counter)
    for r, t, ids, _m in _resolve(rows):
        for i in ID_RE.findall((r.basis or "") + " " + ids):
            g[r.origin][i] += 1
    return {o: " · ".join(f"{i}({n})" for i, n in sorted(c.items())) for o, c in g.items()}


def manual_rows(concept, manual, s, defaults, names):
    """what a person set by hand: [구분, 대상, 원래 / 기본, 지금, 언제 · 누가, 영향 · 메모]."""
    out = []
    for k, name, v, d in concept.changed():
        out.append(["체크리스트", f"{k} {name}", _v(d), _v(v), "", "위 A 표에 산출식"])
    for p in concept.packages:
        if p.get("conn"):
            out.append(["패키지 연결 (Package_Concept)", f"{p['tag']} {p.get('name') or ''}".strip(), f"C01 {concept.get('C01')}",
                        f"{p['conn']} ({p.get('typical') or PKG_TYPICAL.get(p['conn'], '')})", "",
                        f"단위 수 {p['qty']}" if p.get("qty") else ""])
    vals = (s or {}).get("values", {})
    for k, v in vals.items():
        if k in defaults and _v(v) != _v(defaults[k]) and not str(k).startswith("_"):
            out.append(["케이블·JB·트레이·서포트 설정", f"{k} {names.get(k, '')}".strip(), _v(defaults[k])[:60], _v(v)[:60], "", ""])
    m = manual or {}
    dec = (m.get("overrides") or {}).get("decisions") or {}
    for dwg, n in (dec.get("only_one") or {}).items():
        out.append(["'ONLY ONE IS SHOWN' 대수", dwg, "노트 기본", f"실제 {n}대", "", f"B03 대수복제 = 원본 × ({n}−1)"])
    if dec.get("allowance"):
        out.append(["C09 Allowance (미개발 패키지)", "단위당", "", " · ".join(f"{k} {v}" for k, v in dec["allowance"].items()), "", ""])
    for key, e in (dec.get("rows") or {}).items():
        act = e.get("action", "")
        what = "인덱스에서 제외 (IO −1)" if act == "exclude" else ", ".join(
            f"{lab}={e[k2]}" for k2, lab in (("tag", "Tag"), ("io", "IO"), ("system", "System"), ("desc", "설명"), ("qty", "수량"))
            if e.get(k2) not in (None, "")) or "현행 확정"
        out.append(["STEP 4 행 결정", key.replace("|", " · "), "", what, e.get("at", ""), e.get("note") or e.get("text") or ""])
    ov = m.get("overrides") or {}
    for sid, e in (ov.get("symbols") or {}).items():
        out.append(["심볼 수정 (AI·직접)", sid, "", ", ".join(f"{k}={v}" for k, v in (e or {}).items() if not isinstance(v, (dict, list)))[:120], "", ""])
    for r in ov.get("rules") or []:
        out.append(["IO 규칙 추가", str(r.get("func") or r.get("code") or r)[:40], "", str(r)[:120], "", ""])
    for k, v in (m.get("plot") or {}).items():
        if isinstance(v, dict) and v:
            lab = {"jb_moves": "JB 직접 이동", "routes_edit": "경로 직접 수정", "tray_size": "트레이 크기 직접 지정",
                   "sup_over": "서포트 구간 직접 지정", "trench_tray": "트렌치↔트레이 바꿈"}.get(k, k)
            for kk, vv in list(v.items())[:200]:
                out.append([lab, str(kk), "자동", str(vv)[:120], "", ""])
    for e in m.get("log") or []:
        out.append(["결정 기록", e.get("what", ""), _v(e.get("before")), _v(e.get("after")), f"{e.get('at', '')} · {e.get('approved', '')}",
                    e.get("source", "")])
    return out
