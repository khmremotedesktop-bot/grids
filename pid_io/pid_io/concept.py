"""Concept checklist (engineering assumptions) -> extra index rows.

The checklist workbook is the single source of truth for typicals: the
`Typical_Points` sheet lists one row per IO point, with an optional quantity
taken from a checklist ID and a condition on checklist values. The engine
expands exactly those rows, so whatever the workbook's Typicals summary
shows is what lands in the index - one IO point = one index row.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import openpyxl

from .directopen import load_workbook

PKG_TYPICAL = {"전부 하드와이어": "PKG-HARDWIRED", "벤더PLC+통신": "PKG-COMM", "혼합": "PKG-HYBRID"}

# How far each checklist item is wired into the calculation. Items not listed
# here change the IO. 'info' items are recorded only; 'planned' items need a
# reading the tool cannot make yet and are shown as 미적용 so nobody expects
# the numbers to move.
ITEM_STATUS = {
    "C02": ("info", "기록용 - IO 수량에 영향 없음"),
    "C03": ("info", "케이블로 연결 - STEP 6 '패키지 PLC 통신 케이블'이 이 값을 따름 (IO 수량에는 영향 없음)"),
    "B02": ("planned", "미적용 - 노트 없는 시트의 트레인 태그 규칙 정의 필요"),
    "B04": ("planned", "미적용 - HOLD 표기와 계기 연결 인식 필요"),
    "B05": ("planned", "미적용 - FUTURE/SPARE 표기 인식 필요"),
    "D02": ("planned", "미적용 - 장비리스트(모터 kW) 연동 필요"),
    "D05": ("planned", "미적용 - Standby 기동 Typical 정의 필요"),
    "D07": ("planned", "미적용 - 팬 장비 인식 필요"),
    "G04": ("planned", "미적용 - 유량계 통신 Typical 정의 필요"),
    "K08": ("info", "기록용 - IO 수량에 영향 없음"),
    "H06": ("info", "케이블로 연결 - STEP 6 IS / Non-IS(JB·멀티·트레이 분리)가 이 값을 따름. '위험지역 계기 IS'는 "
                    "위험지역 구분도가 없어 전부 Non-IS로 계산 (가정). IO 수량에는 영향 없음"),
}


# v13.21 screen wording (instrument engineers' words). Each project keeps its own checklist workbook,
# so names / explanations are replaced here by ID when read; values, choices and IDs stay as they are.
LABELS = {
    "A02": (None, "ON: GD · FD · 경보 IO를 F&G 시스템으로 따로 셈"),
    "B01": ("동일 트레인 노트 적용", "ON: 'TRAIN 12~18 ARE IDENTICAL TO TRAIN 11' 같은 노트가 있으면 그 시트 IO를 트레인 수만큼 반영"),
    "B02": ("노트 없는 시트의 트레인 수", "노트가 없을 때 쓸 트레인 수"),
    "B06": ("벤더 공급 범위 경계선 인식 (1점쇄선 · 점선)", "경계 안 계기는 패키지 연결 방식(C01)대로 IO를 셈"),
    "B10": (None, "Off-page로 반복 표기된 태그는 한 번만 셈"),
    "C05": ("패키지 ESD Trip 명령 (DO, 대당)", None),
    "C06": ("패키지 ESD Trip 상태 (DI, 대당)", None),
    "C07": ("패키지 DCS 상태 - Run / Fault / Common Alarm (DI, 대당)", None),
    "C08": ("패키지 DCS 명령 - Start / Permissive (DO, 대당)", None),
    "H05": ("IO 카드당 채널 수", "카드 수 = 점수 ÷ 채널, 올림"),
}
LABEL_FIX = [("운전/Trip 점", "운전/Trip 신호")]          # phrases fixed inside explanations

# v13.24 MOV (motor operated valve). Older checklist workbooks have no MOV row, so the item and its
# typical points are added here when missing; the chosen value lives in concept_values.json.
# 440 V power is electrical scope (MCC -> actuator) and is not counted. MOV signals do not go via MCC.
MOV_DIRECT, MOV_COMM, MOV_COMM_ESD = "직접 하드와이어", "통신 루프", "통신+ESD 하드와이어"
MOV_ITEM = dict(name="MOV 제어 신호 연결", type="선택", value=MOV_DIRECT, default=MOV_DIRECT,
                choices=[MOV_DIRECT, MOV_COMM, MOV_COMM_ESD],
                effect="직접 하드와이어: DCS ↔ 액추에이터 DO 2 (열기 · 닫기) + DI 4 (열림 · 닫힘 · 고장 · 원격) / "
                       "통신 루프: Modbus · Profibus 통신 1점 / 통신+ESD: 통신 1점 + ESD 닫기 DO 1. "
                       "동력 440 V는 전기 범위라 세지 않음",
                basis="", status="applied", status_note="")
MOV_POINTS = [
    ("{F}", "", "MOV 열기 명령", "DCS", "DO", f"E06={MOV_DIRECT}"),
    ("{F}", "-C", "MOV 닫기 명령", "DCS", "DO", f"E06={MOV_DIRECT}"),
    ("{L}LSO", "", "열림 (Opened)", "DCS", "DI", f"E06={MOV_DIRECT}"),
    ("{L}LSC", "", "닫힘 (Closed)", "DCS", "DI", f"E06={MOV_DIRECT}"),
    ("{F}", "-FLT", "고장 (Fault)", "DCS", "DI", f"E06={MOV_DIRECT}"),
    ("{F}", "-REM", "원격 선택 (Remote)", "DCS", "DI", f"E06={MOV_DIRECT}"),
    ("{F}", "", "MOV 통신 (루프)", "DCS", "COMM", f"E06<>{MOV_DIRECT}"),
    ("{F}", "-ESD", "ESD 닫기 (하드와이어)", "ESD", "DO", f"E06={MOV_COMM_ESD}"),
]
E_GROUP = "E. On/Off 밸브 · MOV (XV/SDV/BDV/MOV)"

# v13.25 K: signals from other disciplines (electrical / HVAC / fire). They are not on the P&ID, so the
# user enters how many units there are; each unit gets the points of its IF- typical below.
# Points per unit are an ASSUMPTION (the reference index has none of these) - shown on screen and in
# the index basis column so the company standard can be checked. Default 0 = nothing changes.
K_GROUP = "K. 타부서 인터페이스 (전기 · HVAC · 소방)"
IF_HW, IF_COMM = "하드와이어", "통신(ECMS)"
_NUM = dict(type="숫자", value=0, default=0, choices=[], basis="가정 - 회사 기준 확인", status="applied", status_note="")
K_ITEMS = [
    ("K01", dict(_NUM, name="UPS 대수", effect="1대당 DI 3: 공통 경보 · 바이패스 운전 · 배터리 저전압 → DCS")),
    ("K02", dict(_NUM, name="DC 충전기 대수", effect="1대당 DI 2: 충전기 고장 · AC 전원 상실 → DCS")),
    ("K03", dict(_NUM, name="배전반 · 변압기 공통 경보 (면수)", effect="1면당 DI 1: 공통 경보 → DCS")),
    ("K04", dict(type="선택", value=IF_HW, default=IF_HW, choices=[IF_HW, IF_COMM], name="전기 신호 연결 방식 (K01~K03)",
                 effect="통신(ECMS)이면 K01~K03 DI 대신 ECMS 통신 1점", basis="", status="applied", status_note="")),
    ("K05", dict(_NUM, name="HVAC 룸 수", effect="1룸당 DI 2: HVAC 운전 · 고장 → DCS / DO 1: 가스 감지 시 HVAC 정지 · 댐퍼 닫힘 → F&G (A02 OFF면 ESD)")),
    ("K06", dict(_NUM, name="화재수신반 (FACP) 대수", effect="1대당 DI 2: 화재 경보 · 수신반 고장 → F&G (A02 OFF면 ESD)")),
    ("K07", dict(_NUM, name="소화설비 (Deluge · 가스소화) 대수", effect="1대당 DI 2: 방출 확인 · 고장 / DO 1: 방출 명령 → F&G (A02 OFF면 ESD)")),
    ("K08", dict(type="선택", value="범위 밖 (통신 공종)", default="범위 밖 (통신 공종)",
                 choices=["범위 밖 (통신 공종)", "IO 있음 - 별도 협의"], name="통신 설비 (CCTV · PAGA · 전화)",
                 effect="IO 없음. 범위 경계를 적어 두는 칸", basis="", status="info", status_note="기록용 - IO 수량에 영향 없음")),
]
# (typical, unit item, tag prefix, name, [(suffix, desc, system, io, cond)]); system '@FG' = F&G, or ESD when A02 OFF
IF_TYPICALS = [
    ("IF-UPS", "K01", "UPS", "UPS", [("-CA", "UPS 공통 경보", "DCS", "DI", f"K04={IF_HW}"),
                                    ("-BYP", "UPS 바이패스 운전", "DCS", "DI", f"K04={IF_HW}"),
                                    ("-BL", "UPS 배터리 저전압", "DCS", "DI", f"K04={IF_HW}")]),
    ("IF-BC", "K02", "BC", "DC 충전기", [("-FLT", "충전기 고장", "DCS", "DI", f"K04={IF_HW}"),
                                       ("-ACF", "충전기 AC 전원 상실", "DCS", "DI", f"K04={IF_HW}")]),
    ("IF-SWGR", "K03", "SWGR", "배전반 · 변압기", [("-CA", "배전반 · 변압기 공통 경보", "DCS", "DI", f"K04={IF_HW}")]),
    ("IF-HVAC", "K05", "HVAC", "HVAC 룸", [("-RUN", "HVAC 운전", "DCS", "DI", ""), ("-FLT", "HVAC 고장", "DCS", "DI", ""),
                                         ("-SD", "HVAC 정지 · 댐퍼 닫힘 (가스 감지)", "@FG", "DO", "")]),
    ("IF-FACP", "K06", "FACP", "화재수신반", [("-FA", "화재 경보", "@FG", "DI", ""), ("-FLT", "수신반 고장", "@FG", "DI", "")]),
    ("IF-FS", "K07", "FS", "소화설비", [("-REL", "소화 방출 확인", "@FG", "DI", ""), ("-FLT", "소화설비 고장", "@FG", "DI", ""),
                                     ("-CMD", "소화 방출 명령", "@FG", "DO", "")]),
]
# v13.26 Fieldbus (G01 = Fieldbus): DCS transmitters (and, if chosen, control valves) become FF devices on
# H1 segments. Segments per system = ceil(devices / G06); one H1 port per segment.
FF_ALL = "DCS 전송기 + 제어밸브"
G_FF_ITEMS = [
    ("G06", dict(type="숫자", value=12, default=12, choices=[], name="Fieldbus 세그먼트당 계기 수",
                 effect="G01 = Fieldbus일 때. 세그먼트 수 = 계기 수 ÷ 이 값, 올림 (시스템별). H1 포트 1개 = 세그먼트 1개 = "
                        "디바이스 커플러(FF JB) 1개 + 트렁크 케이블 1가닥",
                 basis="보통 8~16대 (세그먼트 전원 · 제어 주기 여유). 12 = 흔히 쓰는 설계값", status="applied", status_note="")),
    ("G07", dict(type="선택", value="DCS 전송기", default="DCS 전송기", choices=["DCS 전송기", FF_ALL],
                 name="Fieldbus로 받는 계기", effect="G01 = Fieldbus일 때. SIS(ESD) 전송기 · 분석기 · RTD 직결 · 리밋스위치는 "
                                                   "그대로 하드와이어", basis="", status="applied", status_note="")),
]

IF_ECMS = ("IF-ECMS", "ECMS", [("-COMM", "ECMS 통신 (전기 신호 K01~K03 대체)", "DCS", "COMM", f"K04<>{IF_HW}")])


@dataclass
class Point:
    typical: str
    func: str          # pattern: {F} own function code, {L} first letter
    suffix: str
    desc: str
    system: str        # DCS / ESD / F&G / @E04 (take checklist value)
    io: str
    qty: object        # number or checklist ID
    cond: str


class Concept:
    def __init__(self, path: Path):
        self.path = Path(path)
        wb = load_workbook(self.path)                   # literal inputs; labelled files are opened through Excel
        ws = wb["Concept_Checklist"]
        self.items: dict[str, dict] = {}
        group = ""
        for r in ws.iter_rows(min_row=5, values_only=True):
            if r[0] and re.fullmatch(r"[A-Z]\d{2}", str(r[0])):
                choices = [c.strip() for c in str(r[5] or "").split(" / ") if c.strip()]
                st = ITEM_STATUS.get(r[0], ("applied", ""))
                self.items[r[0]] = dict(name=r[1], type=r[2], value=r[3], default=r[4],
                                        choices=choices, effect=r[6] or "", basis=r[7] or "", group=group,
                                        status=st[0], status_note=st[1])
                it = self.items[r[0]]
                nm, ef = LABELS.get(r[0], (None, None))
                it["name"] = nm or it["name"]
                it["effect"] = ef or it["effect"]
                for x, y in LABEL_FIX:
                    it["effect"] = it["effect"].replace(x, y)
            elif r[0]:
                group = str(r[0])
        self.points: list[Point] = []
        for r in wb["Typical_Points"].iter_rows(min_row=5, values_only=True):
            if r[0]:
                self.points.append(Point(r[0], str(r[2] or ""), str(r[3] or ""), r[4] or "",
                                         str(r[5] or ""), str(r[6] or ""), r[7] if r[7] is not None else 0,
                                         str(r[8] or "")))
        if not any(p.typical == "PKG-HARDWIRED" and p.io not in ("-", "") for p in self.points):
            # older checklists: "전부 하드와이어" had no common points, so it counted fewer IO than "혼합".
            # Fully hard-wired keeps the run/trip/start signals as hard-wired points (C05~C08).
            import dataclasses
            hyb = [p for p in self.points if p.typical == "PKG-HYBRID" and p.io != "COMM"]
            self.points = [p for p in self.points if p.typical != "PKG-HARDWIRED"] + \
                [dataclasses.replace(p, typical="PKG-HARDWIRED") for p in hyb]
        self._add_mov()
        self._add_k()
        self.packages = []
        for r in wb["Package_Concept"].iter_rows(min_row=5, values_only=True):
            if r[0] and str(r[0]) != "합계":
                self.packages.append(dict(tag=str(r[0]), dwg=r[1], name=r[2], conn=r[3],
                                          typical=r[4], qty=r[5], note=r[6]))

    def _add_mov(self):
        """Older workbooks: add item E06 (after E05) and the MOV typical points."""
        for it in self.items.values():
            if it["group"].startswith("E. On/Off 밸브 ("):
                it["group"] = E_GROUP
        if "E06" not in self.items and "E05" in self.items:
            ks = list(self.items)
            at = ks.index("E05") + 1
            it = dict(MOV_ITEM, group=self.items["E05"]["group"], choices=list(MOV_ITEM["choices"]), injected=True)
            try:                                            # value kept outside the workbook
                from .protect import load_values
                v = ((load_values(self.path.parent) or {}).get("items") or {}).get("E06")
                if v in it["choices"]:
                    it["value"] = v
            except Exception:
                pass
            self.items = dict([(k, self.items[k]) for k in ks[:at]] + [("E06", it)] +
                              [(k, self.items[k]) for k in ks[at:]])
        if not any(p.typical == "MOV" for p in self.points):
            self.points += [Point("MOV", f, sx, d, sy, io, 1, c) for f, sx, d, sy, io, c in MOV_POINTS]

    def _inject(self, at: int, group: str, defs):
        """Put items missing from an older workbook at position `at`; values come from concept_values.json."""
        defs = [(i, d) for i, d in defs if i not in self.items]
        if not defs:
            return
        try:
            from .protect import load_values
            saved = (load_values(self.path.parent) or {}).get("items") or {}
        except Exception:
            saved = {}
        new = []
        for iid, d in defs:
            it = dict(d, group=group, choices=list(d["choices"]), injected=True)
            v = saved.get(iid)
            if v is not None and (not it["choices"] or v in it["choices"]):
                it["value"] = v
            new.append((iid, it))
        ks = list(self.items)
        self.items = dict([(k, self.items[k]) for k in ks[:at]] + new + [(k, self.items[k]) for k in ks[at:]])

    def _add_k(self):
        """Older workbooks: add Fieldbus items G06 · G07, group K (before H) and the IF- typical points."""
        ks = list(self.items)
        if "G05" in self.items:
            self._inject(ks.index("G05") + 1, self.items["G05"]["group"], G_FF_ITEMS)
        if not any(k.startswith("K") for k in self.items):
            ks = list(self.items)
            self._inject(next((i for i, k in enumerate(ks) if k.startswith("H")), len(ks)), K_GROUP, K_ITEMS)
        if not any(p.typical.startswith("IF-") for p in self.points):
            for typ, _iid, _pre, _nm, pts in IF_TYPICALS + [(IF_ECMS[0], "", IF_ECMS[1], "", IF_ECMS[2])]:
                self.points += [Point(typ, "{F}", sx, d, sy, io, 1, c) for sx, d, sy, io, c in pts]

    def interface_units(self):
        """[(typical, unit item, prefix, name, units)] for group K; ECMS as one unit when any electrical unit exists."""
        out = [(t, i, pre, nm, self.qty(i)) for t, i, pre, nm, _ in IF_TYPICALS if i in self.items]
        elec = sum(n for t, i, *_x, n in out if i in ("K01", "K02", "K03"))
        out.append((IF_ECMS[0], "K04", IF_ECMS[1], "ECMS", 1 if elec else 0))
        return out

    # ---------------------------------------------------------- editing
    def set(self, iid, value):
        """Change a setting in memory (numbers kept numeric)."""
        if iid not in self.items:
            raise KeyError(iid)
        it = self.items[iid]
        if it["type"] == "숫자":
            value = float(value)
            if value.is_integer() and not isinstance(it["default"], float):
                value = int(value)
        it["value"] = value

    def save(self, path: Path | None = None):
        """Write settings and package rows back into the checklist workbook."""
        path = Path(path or self.path)
        wb = load_workbook(self._save_base())
        ws = wb["Concept_Checklist"]
        for row in ws.iter_rows(min_row=5):
            k = row[0].value
            if k in self.items:
                row[3].value = self.items[k]["value"]
        wp = wb["Package_Concept"]
        rows = [r for r in wp.iter_rows(min_row=5) if str(r[0].value or "") != "합계"]
        total_row = next((r for r in wp.iter_rows(min_row=5) if str(r[0].value or "") == "합계"), None)
        limit = total_row[0].row if total_row else 10 ** 6
        free = [r for r in rows if not r[0].value and r[0].row < limit]
        by_tag = {str(r[0].value): r for r in rows if r[0].value}
        for p in self.packages:
            r = by_tag.get(p["tag"]) or (free.pop(0) if free else None)
            if r is None:
                continue
            for k, col in (("tag", 0), ("dwg", 1), ("name", 2), ("conn", 3), ("typical", 4), ("qty", 5), ("note", 6)):
                r[col].value = p.get(k)
        wb.save(path)
        self.path = path
        try:                                            # plain JSON copy of the inputs
            from .protect import save_values
            save_values(self, path.parent)
        except OSError:
            pass

    def _save_base(self) -> Path:
        """Workbook to write into. A labelled checklist read through Excel keeps the values but not
        the drop-downs/colours; when its Typical_Points match the default, write into the
        formatted default template instead."""
        from .directopen import is_locked
        default = Path(__file__).resolve().parent.parent / "protocols" / "concept_default.xlsx"
        if not is_locked(self.path) or not default.exists() or is_locked(default):
            return self.path
        try:
            if Concept(default).points == self.points:
                return default
        except Exception:
            pass
        return self.path

    def apply_values(self, data: dict) -> int:
        """Put back inputs saved by protect.save_values. Returns how many items differ from default."""
        n = 0
        for k, v in (data.get("items") or {}).items():
            if k in self.items:
                self.items[k]["value"] = v
                n += v != self.items[k]["default"]
        for p in data.get("packages") or []:
            if p.get("tag"):
                q = next((x for x in self.packages if x["tag"] == p["tag"]), None)
                if q is None:
                    self.packages.append(dict(p))
                else:
                    q.update(p)
        return n

    def set_package(self, tag, conn=None, qty=None, typical=None, **info):
        p = next((x for x in self.packages if x["tag"] == tag), None)
        if p is None:
            p = dict(tag=tag, dwg=info.get("dwg"), name=info.get("name"), conn=None, typical=None,
                     qty=None, note=info.get("note"))
            self.packages.append(p)
        if conn is not None:
            p["conn"] = conn
            p["typical"] = typical or PKG_TYPICAL.get(conn)
        if qty is not None:
            p["qty"] = int(qty) if qty not in ("", None) else None

    def alternatives(self, iid):
        it = self.items[iid]
        if it["type"] == "ON/OFF":
            return ["OFF" if str(it["value"]).upper() == "ON" else "ON"]
        if it["type"] == "선택":
            return [c for c in it["choices"] if c != str(it["value"])]
        return []

    # ---------------------------------------------------------- values
    def get(self, iid, default=None):
        it = self.items.get(iid)
        return default if it is None or it["value"] is None else it["value"]

    def on(self, iid) -> bool:
        return str(self.get(iid, "OFF")).upper() == "ON"

    def num(self, iid, default=0.0) -> float:
        try:
            return float(self.get(iid, default))
        except (TypeError, ValueError):
            return default

    def _sval(self, iid):
        v = self.get(iid, "")
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        return str(v)

    def cond_ok(self, cond: str) -> bool:
        if not cond:
            return True
        for c in cond.split("&"):
            c = c.strip()
            op = "<>" if "<>" in c else "="
            k, v = (x.strip() for x in c.split(op, 1))
            if (self._sval(k) == v) != (op == "="):
                return False
        return True

    def qty(self, q) -> int:
        if isinstance(q, (int, float)):
            return int(q)
        return int(self.num(str(q), 0))

    def system(self, s: str) -> str:
        if s == "@FG":
            return "F&G" if self.on("A02") else "ESD"
        return self._sval(s[1:]) if s.startswith("@") else s

    def changed(self):
        return [(k, v["name"], v["value"], v["default"]) for k, v in self.items.items()
                if v["value"] != v["default"]]

    # ---------------------------------------------------------- expansion
    def expand(self, typical: str, func: str = "", main_system: str | None = None):
        """Yield (is_main, func_code, suffix, desc, system, io, ids) for every
        IO point of a typical under the current checklist. `ids` lists the
        checklist IDs that decided the point (for the index 'basis' column)."""
        pts = [p for p in self.points if p.typical == typical]
        for p in pts:
            if not self.cond_ok(p.cond):
                continue
            n = self.qty(p.qty)
            ids = sorted(set(re.findall(r"[A-Z]\d{2}", p.cond + " " + str(p.qty) + " " + p.system)))
            fc = p.func.replace("{F}", func).replace("{L}", func[:1] if func else "")
            is_main = p.func == "{F}" and p.suffix == ""
            sys_ = main_system if (is_main and main_system) else self.system(p.system)
            for k in range(n):
                sfx = p.suffix + (f"-{k + 1}" if n > 1 else "")
                yield is_main, fc, sfx, p.desc, sys_, p.io, ids

    def package_typical(self, pkg_tag: str):
        """Package_Concept row for this package (matched on the base tag), else C01 default."""
        base = re.match(r"\d{2}-PK-\d{3}", pkg_tag)
        base = base.group(0) if base else pkg_tag
        for p in self.packages:
            if p["tag"].startswith(base):
                t = p["typical"] or PKG_TYPICAL.get(p["conn"], "PKG-HYBRID")
                return t, p["conn"], p, "Package_Concept"
        conn = self.get("C01", "혼합")
        return PKG_TYPICAL.get(conn, "PKG-HYBRID"), conn, None, "C01"
