"""Local web UI for the IO tool.

    python -m pid_io.app            (opens http://127.0.0.1:8765)

Everything stays on this PC: the server listens on 127.0.0.1 only and keeps
each project in its own folder (PID_IO_HOME or ./projects).
"""
from __future__ import annotations

import json
import os
import hashlib
import re
import shutil
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import pymupdf as fitz

from ..ai import providers as ai
from ..ai import tasks as ait
from ..concept import Concept
from .. import cable
from .. import decisions as dec
from .. import pagecache, protect
from ..explain import explain
from ..directopen import DirectOpenError, is_locked, load_workbook as open_xlsx
from ..export import compare, load_reference, write_template
from ..extract import load_protocol
from ..pipeline import ORIGINS, PROTO, apply_overrides, compute, impact, load_extract, run_extract, summarize

STATIC = Path(__file__).resolve().parent / "static"
APP_ROOT = Path(__file__).resolve().parents[2]          # the folder with 실행.bat (pid_io/)
APP_CONF = APP_ROOT / "pid_io_설정.json"                # v13.16: program-side settings (survive updates; not in projects)


def _home0() -> Path:
    if os.environ.get("PID_IO_HOME"):
        return Path(os.environ["PID_IO_HOME"])
    try:
        h = json.loads(APP_CONF.read_text(encoding="utf-8")).get("home")
        if h:
            return Path(h)
    except Exception:                                      # noqa: BLE001 - no settings yet
        pass
    return Path.cwd() / "projects"


HOME = _home0().resolve()
VERSION = "v13.26"                                      # pid_io version shown in handoff files

KINDS = {"pdf": ".pdf", "template": ".xlsx", "ref": ".xlsx", "concept": ".xlsx", "plot": ".pdf", "plotref": ".pdf",
         "model3d": ".html", "other3d": ".json"}
COLORS = {"FIELD": (0.08, 0.68, 0.38), "DCS_SHARED": (0.31, 0.63, 0.88), "PANEL_CR": (0.31, 0.63, 0.88),
          "PANEL_BEHIND": (0.5, 0.5, 0.5), "PLC": (0.49, 0.4, 0.8), "ESD_INTERLOCK": (0.82, 0.2, 0.36),
          "DCS_INTERLOCK": (1, 0.73, 0), "HW_INTERLOCK": (1, 0.73, 0)}

JOBS: dict[str, dict] = {}
CACHE: dict[str, dict] = {}
LOCK = threading.Lock()
CALC = threading.RLock()        # one calculation at a time: screens can be switched while a job runs


# ------------------------------------------------------------------ projects
def safe_name(name: str) -> str:
    name = re.sub(r"[\\\\/:*?\"<>|]+", "_", name).strip(" .")
    if not name:
        raise ValueError("프로젝트 이름이 비어 있습니다")
    return name[:80]


TRASH = "_휴지통"                                      # deleted projects go here (restorable) - v13.19: only when the Windows Recycle Bin is not available
KEEP_BACKUPS = 5                                        # v13.19: _이전버전 keeps the newest 5


def to_recycle_bin(path) -> bool:
    """v13.19: send a file / folder to the Windows Recycle Bin (restorable from there by the person). False = not possible here."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
                        ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL), ("hNameMappings", ctypes.c_void_p),
                        ("lpszProgressTitle", wintypes.LPCWSTR)]
        FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI, FOF_WANTNUKEWARNING = 3, 0x4, 0x10, 0x40, 0x400, 0x4000
        op = SHFILEOPSTRUCTW(None, FO_DELETE, str(Path(path).resolve()) + "\0", None,
                             FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI | FOF_WANTNUKEWARNING, False, None, None)
        rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        return rc == 0 and not op.fAnyOperationsAborted and not Path(path).exists()
    except Exception:                                      # noqa: BLE001
        return False


def update_from_zip(data: bytes) -> dict:
    """replace the program files from a downloaded GitHub zip (grids-main.zip). projects/ is never touched;
    the old program is kept in _이전버전/<날짜>/ first."""
    import io
    import zipfile
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError("zip 파일이 아닙니다 (GitHub에서 받은 main.zip을 넣으세요)")
    names = zf.namelist()
    mk = next((n for n in names if n.endswith("pid_io/pid_io/__init__.py")), None) or \
        next((n for n in names if n.endswith("pid_io/__init__.py") and any(x.endswith("실행.bat") for x in names)), None)
    if not mk:
        raise ValueError("pid_io 프로그램이 든 zip이 아닙니다")
    pre = mk[: -len("pid_io/__init__.py")]
    todo = []
    for n in names:
        if not n.startswith(pre) or n.endswith("/"):
            continue
        rel = n[len(pre):]
        parts = Path(rel).parts
        if not rel or parts[0] in ("projects", "_이전버전", APP_CONF.name) or ".." in parts or Path(rel).is_absolute() or "__pycache__" in parts:
            continue
        todo.append((n, rel))
    if not any(r.startswith("pid_io/app/server.py") for _, r in todo):
        raise ValueError("zip 안에 프로그램 파일이 없습니다")
    bk = APP_ROOT / "_이전버전" / time.strftime("%Y%m%d_%H%M%S")
    bk.mkdir(parents=True, exist_ok=True)
    olds = sorted([x for x in bk.parent.iterdir() if x.is_dir() and x != bk])
    for x in olds[:max(0, len(olds) - (KEEP_BACKUPS - 1))]:   # v13.19: newest 5 (this one included) stay
        if not to_recycle_bin(x):
            shutil.rmtree(x, ignore_errors=True)
    for d in ("pid_io", "protocols", "tests"):
        if (APP_ROOT / d).exists():
            shutil.copytree(APP_ROOT / d, bk / d, ignore=shutil.ignore_patterns("__pycache__"))
    for f in APP_ROOT.glob("*.*"):
        if f.is_file():
            shutil.copy2(f, bk / f.name)
    for n, rel in todo:
        out = APP_ROOT / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(zf.read(n))
    new_v = re.search(r'VERSION = "([^"]+)"', (APP_ROOT / "pid_io" / "app" / "server.py").read_text(encoding="utf-8"))
    return {"files": len(todo), "old": VERSION, "new": new_v.group(1) if new_v else "?", "backup": str(bk.relative_to(APP_ROOT))}


OLD_OUT = "v13.2이전"                                     # loose files of output/ (before LATEST / ISSUED / HISTORY) are moved here


def open_folder(project: str | None, where: str) -> dict:
    """open a folder in the file explorer (the app runs on the person's PC)."""
    import subprocess
    import sys
    if where == "home":
        p = HOME
    else:
        d = pdir(project or "")
        p = {"project": d, "input": d / "input", "latest": d / "output" / "LATEST", "twin": d / "output" / "LATEST" / "3D인계",
             "issued": d / "output" / "ISSUED", "history": d / "output" / "HISTORY", "comments": d / "review" / "comments",
             "captures": d / "output" / "captures"}.get(where)
        if p is None:
            raise ValueError("알 수 없는 폴더")
    p.mkdir(parents=True, exist_ok=True)
    opened = False
    try:
        if os.name == "nt":
            os.startfile(str(p))                           # noqa: S606 - local folder only
            opened = True
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(p)])
            opened = True
        elif shutil.which("xdg-open"):
            subprocess.Popen(["xdg-open", str(p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            opened = True
    except Exception:                                      # noqa: BLE001 - show the path instead
        pass
    return {"path": str(p), "opened": opened}


def home_info() -> dict:
    return {"home": str(HOME), "default": str((Path.cwd() / "projects").resolve()), "env": bool(os.environ.get("PID_IO_HOME")),
            "conf": str(APP_CONF)}


def set_home(path: str, move: bool) -> dict:
    """change where projects are kept. move = carry the current projects over; otherwise just start using the new folder."""
    global HOME
    if os.environ.get("PID_IO_HOME"):
        raise ValueError("PID_IO_HOME 환경 변수로 정해져 있어 여기서 바꿀 수 없습니다")
    new = Path(str(path).strip().strip('"')).expanduser()
    if not new.is_absolute():
        raise ValueError("전체 경로를 넣으세요 (예: D:\\계장설계\\projects)")
    new.mkdir(parents=True, exist_ok=True)
    new = new.resolve()
    if new == HOME:
        return {**home_info(), "moved": 0}
    if HOME in new.parents:
        raise ValueError("지금 저장 폴더 안쪽은 고를 수 없습니다")
    moved = 0
    if move and HOME.exists():
        clash = [x.name for x in HOME.iterdir() if (new / x.name).exists()]
        if clash:
            raise ValueError("새 폴더에 같은 이름이 있습니다: " + ", ".join(clash[:5]))
        for x in list(HOME.iterdir()):
            shutil.move(str(x), str(new / x.name))
            moved += 1
    conf = {}
    try:
        conf = json.loads(APP_CONF.read_text(encoding="utf-8"))
    except Exception:                                      # noqa: BLE001
        pass
    conf["home"] = str(new)
    APP_CONF.write_text(json.dumps(conf, ensure_ascii=False, indent=1), encoding="utf-8")
    HOME = new
    return {**home_info(), "moved": moved}


def loose_outputs(d: Path) -> list:
    o = d / "output"
    if not o.exists():
        return []
    return [x for x in o.iterdir() if x.name not in ("LATEST", "ISSUED", "HISTORY", "captures")]


def tidy_outputs(name: str) -> dict:
    """old loose files / folders of output/ -> output/HISTORY/v13.2이전/ (moved, never deleted)."""
    d = pdir(name)
    dst = d / "output" / "HISTORY" / OLD_OUT
    dst.mkdir(parents=True, exist_ok=True)
    n = 0
    for x in loose_outputs(d):
        t = dst / x.name
        k = 2
        while t.exists():
            t = dst / f"{x.stem}-{k}{x.suffix}"
            k += 1
        shutil.move(str(x), str(t))
        n += 1
    return {"moved": n, "to": str(dst.relative_to(d))}


def pdir(name: str) -> Path:
    d = (HOME / safe_name(name)).resolve()
    if HOME not in d.parents:
        raise ValueError("bad project")
    return d


def meta(name: str) -> dict:
    f = pdir(name) / "project.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def save_meta(name: str, m: dict):
    (pdir(name) / "project.json").write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")


def create_project(name: str):
    d = pdir(name)
    if d.exists():
        raise ValueError("같은 이름의 프로젝트가 있습니다")
    for sub in ("input", "cache", "output"):
        (d / sub).mkdir(parents=True)
    shutil.copy(default_concept(), d / "concept.xlsx")
    save_meta(name, {"name": safe_name(name), "created": time.strftime("%Y-%m-%d %H:%M"),
                     "files": {}, "scenarios": []})
    if (cable.presets_dir(HOME) / f"{COMPANY_PRESET}.json").exists():   # company default preset (v12)
        s = cable.load(d)
        cable.load_preset(HOME, COMPANY_PRESET, s)
        cable.save(d, s)
        _typicals_from_preset(name, COMPANY_PRESET)


COMPANY_PRESET = "회사기본"


def _typicals_to_preset(name: str, preset: str):
    dst = cable.presets_dir(HOME) / f"{preset}_typical"
    shutil.rmtree(dst, ignore_errors=True)
    src = pdir(name) / "input" / "typical"
    if src.exists() and any(src.glob("*.png")):
        dst.mkdir(parents=True, exist_ok=True)
        for f in src.glob("*.png"):
            shutil.copy(f, dst / f.name)


def _typicals_from_preset(name: str, preset: str):
    src = cable.presets_dir(HOME) / f"{Path(preset).name}_typical"
    if src.exists():
        dst = pdir(name) / "input" / "typical"
        dst.mkdir(parents=True, exist_ok=True)
        for f in src.glob("*.png"):
            shutil.copy(f, dst / f.name)


def default_concept() -> Path:
    """protocols/concept_default.xlsx is generated by code; if the label locked it, regenerate it."""
    f = PROTO / "concept_default.xlsx"
    if f.exists() and not is_locked(f):
        return f
    import runpy
    import sys
    old = os.environ.get("OUT")
    os.environ["OUT"] = str(f)
    try:
        sys.modules.pop("pid_io.make_concept_template", None)
        runpy.run_module("pid_io.make_concept_template", run_name="__main__")
    finally:
        if old is None:
            os.environ.pop("OUT", None)
        else:
            os.environ["OUT"] = old
    return f


def concept(name: str) -> Concept:
    c = CACHE.setdefault(name, {})
    if "concept" not in c:
        try:
            c["concept"] = Concept(pdir(name) / "concept.xlsx")       # labelled file: opened through Excel
        except DirectOpenError as e:                                   # Excel automation not available
            c["concept"] = _fallback_concept(name, e)
    return c["concept"]


def _fallback_concept(name: str, err) -> Concept:
    """Only when Excel cannot open the labelled checklist: default + inputs saved in concept_values.json."""
    con = Concept(default_concept())
    con.path = pdir(name) / "concept.xlsx"
    vals = protect.load_values(pdir(name))
    n = con.apply_values(vals) if vals else 0
    CACHE.setdefault(name, {})["notice"] = (
        f"체크리스트 파일을 Excel로 열지 못해 기본값{'과 저장해 둔 입력값(' + str(n) + '개)' if vals else ''}으로 계산하고 "
        f"있는데, 바꿨던 값이 맞는지 개념 체크리스트에서 확인해 주세요. (원인: {err})")
    return con


def extracted(name: str):
    c = CACHE.setdefault(name, {})
    f = pdir(name) / "extract.json"
    if "extract" not in c and f.exists():
        c["extract"] = load_extract(f)
    return c.get("extract")


def _stamp(name: str):
    d = pdir(name)
    st = []
    for f in ("concept.xlsx", "overrides.json", "decisions.json", "extract.json"):
        p = d / f
        st.append(p.stat().st_mtime_ns if p.exists() else 0)
    return tuple(st)


def computed(name: str):
    """Rows for the current checklist + decisions. Cached until one of the input files changes."""
    ex = extracted(name)
    if not ex:
        return None
    with CALC:
        c = CACHE.setdefault(name, {})
        key = _stamp(name)
        if c.get("rows_key") == key and "rows" in c:
            return c["rows"]
        data, syms, notes = ex
        con = concept(name)
        rows, log = compute(syms, notes, con, overrides=overrides(name))
        c["rows"], c["rows_key"] = (data, syms, notes, con, rows, log), key
        return c["rows"]


def overrides(name: str):
    o = ait.load(pdir(name) / "overrides.json", {"symbols": {}, "rules": []})
    o["decisions"] = dec.load(pdir(name))
    return o


# ------------------------------------------------------------------ AI
def ai_view(name: str):
    ex = extracted(name)
    st = ai.load_settings(HOME)
    out = {"provider": st["provider"], "suggestions": ait.load(pdir(name) / "ai_suggestions.json", []),
           "pending": ait.load(pdir(name) / "ai_pending.json", None), "job": JOBS.get(name + ":ai", {"state": "idle"})}
    if ex:
        rules = apply_overrides(ex[1], load_protocol(PROTO / "io_rules.yaml"), overrides(name))
        syms, rl = rules
        unknown = ait.unknown_funcs(syms, rl["rules"])
        c = computed(name)
        out["counts"] = {"symbols": len(ait.symbol_items(syms, set(unknown))), "funcs": len(unknown),
                         "ioconf": sum(1 for r in c[4] if r.line == "conflict" and r.sid) if c else 0,
                         "legend_pages": ait.legend_pages(pdir(name), syms) if pagecache.ready(pdir(name)) else [],
                         "missing_done": len(ait.load(pdir(name) / "ai_missing_done.json", []))}
        out["kpi"] = recognition_kpi(name, syms, c)
    return out


def recognition_kpi(name: str, syms, c):
    """symbol recognition in numbers: rule-confirmed / review / AI-approved / added, and recall against the reference."""
    from collections import Counter
    inst = [s for s in syms if s.role not in ("ignored", "equipment")]
    sug = ait.load(pdir(name) / "ai_suggestions.json", [])
    ov = overrides(name)
    k = {"symbols": len(inst), "confirmed": sum(1 for s in inst if s.score >= 0.95 and s.role not in ("candidate",)),
         "candidates": sum(1 for s in inst if s.role == "candidate"), "low": sum(1 for s in inst if s.score < 0.8),
         "ai_accepted": sum(1 for x in sug if x["status"] == "accepted"), "ai_rejected": sum(1 for x in sug if x["status"] == "rejected"),
         "ai_pending": sum(1 for x in sug if x["status"] == "pending"), "added": len(ov.get("added") or []),
         "legend": len(ov.get("legend") or []), "by_class": dict(Counter(s.cls for s in inst).most_common(10))}
    k["confirmed_pct"] = round(100 * k["confirmed"] / max(1, k["symbols"]), 1)
    files = meta(name).get("files", {})
    if files.get("ref") and c:
        try:
            from ..export import load_reference
            ref = load_reference(pdir(name) / "input" / files["ref"], meta(name).get("ref_map"))
            norm = lambda t: re.sub(r"^\d{2}-", "", str(t).upper().replace(" ", ""))
            ours = {norm(r.tag) for r in c[4] if r.kind == "instrument"}
            rt = {norm(r["tag"]) for r in ref if "XXXX" not in str(r["tag"]).upper()}
            hit = len(rt & ours)
            k["ref"] = {"ref_tags": len(rt), "found": hit, "recall_pct": round(100 * hit / max(1, len(rt)), 1),
                        "missing_examples": sorted(rt - ours)[:15]}
        except Exception as e:                             # noqa: BLE001
            k["ref"] = {"error": str(e)}
    return k


def ref_check(name: str, override: dict | None = None, save: bool = False):
    """v13.4 레퍼런스 채점: how the reference file was read (sheet / header / columns) + the score."""
    from .. import refindex
    m = meta(name)
    f = (m.get("files") or {}).get("ref")
    if not f:
        return {"none": True}
    if save:
        m["ref_map"] = override or {}
        save_meta(name, m)
    ov = m.get("ref_map") if override is None else override
    try:
        rows, info = refindex.read(pdir(name) / "input" / f, ov)
    except Exception as e:                                 # noqa: BLE001 - show the reason + let the user pick
        try:
            from ..directopen import load_workbook as _lw
            wb = _lw(pdir(name) / "input" / f, data_only=True)
            sheets = wb.sheetnames
            sh = (ov or {}).get("sheet") or sheets[0]
            r = int((ov or {}).get("row") or 1)
            caps = [str(c or "") for c in next(wb[sh].iter_rows(min_row=r, max_row=r, max_col=80, values_only=True), ())]
        except Exception:                                  # noqa: BLE001
            sheets, caps = [], []
        return {"file": f, "error": str(e), "info": {"sheets": sheets, "captions": caps, "map": {}, "sheet": (ov or {}).get("sheet"),
                                                     "row": (ov or {}).get("row")}, "labels": refindex.LABEL}
    c = computed(name)
    sc = refindex.score(c[4], rows) if c else None
    out = {"file": f, "info": info, "score": sc, "labels": refindex.LABEL, "at": time.strftime("%Y-%m-%d %H:%M")}
    if sc:
        ait.save(pdir(name) / "cache" / "ref_score.json", {"at": out["at"], "total": sc["total"], "grade": sc["grade"]})
    return out


def ai_run(name: str, kind: str):
    ex = extracted(name)
    if not ex:
        raise ValueError("먼저 추출을 실행해 주세요")
    d = pdir(name)
    syms, rl = apply_overrides(ex[1], load_protocol(PROTO / "io_rules.yaml"), overrides(name))
    unknown = ait.unknown_funcs(syms, rl["rules"])
    if kind == "symbols":
        pdf = d / "input" / meta(name)["files"]["pdf"]
        if not pagecache.ready(d):
            protect.require_pdf(pdf, "AI에게 보낼 확대 이미지를 만들려면 도면이 필요한데 P&ID PDF에 보안이 걸려 있는데")
        prompt, files, asked = ait.build_symbols(pdf, syms, set(unknown), d / "cache" / "ai_crops", pd=d,
                                                  examples=ait.examples_block(syms, overrides(name)))
    elif kind == "legend":                                  # v13: legend sheets -> project symbol dictionary
        if not pagecache.ready(d):
            raise ValueError("도면 페이지 그림(cache)이 아직 없습니다. P&ID를 올리고 추출을 먼저 해 주세요")
        pages = ait.legend_pages(d, syms)
        if not pages:
            raise ValueError("레전드 시트를 찾지 못했습니다 (SYMBOL / LEGEND 글자가 있고 계기가 없는 쪽)")
        prompt, files, asked = ait.build_legend(d, pages, d / "cache" / "ai_crops")
    elif kind == "missing":                                 # v13: missed balloons, a few pages at a time
        if not pagecache.ready(d):
            raise ValueError("도면 페이지 그림(cache)이 아직 없습니다")
        leg = set(ait.legend_pages(d, syms))
        done = set(ait.load(d / "ai_missing_done.json", []))
        pages = [p for p in sorted({s.page for s in syms} | set(range(1, (extracted(name)[0].get("page_count") or 0) + 1)))
                 if p not in leg and p not in done][:3]
        if not pages:
            raise ValueError("모든 쪽을 한 번씩 확인했습니다 (다시 하려면 ai_missing_done.json 삭제)")
        prompt, files, tiles = ait.build_missing(d, syms, pages, d / "cache" / "ai_crops")
        asked = [t["tile"] for t in tiles]
        ait.save(d / "ai_missing_tiles.json", tiles)
        ait.save(d / "ai_missing_done.json", sorted(done | set(pages)))
    elif kind == "funcs":
        prompt, asked = ait.build_funcs(unknown)
        files = []
    elif kind == "ioconf":
        prompt, asked = ait.build_ioconf(computed(name)[4])
        files = []
    else:
        raise ValueError("kind")
    if not asked:
        raise ValueError("AI에게 물어볼 항목이 없습니다")
    st = ai.load_settings(HOME)
    task = {"task_id": time.strftime("%H%M%S"), "kind": kind, "asked": asked, "prompt": prompt,
            "crops": [f.name for f in files]}
    if st["provider"] == "manual":
        ait.save(d / "ai_pending.json", task)
        return {"manual": True, **task}
    key = name + ":ai"
    JOBS[key] = {"state": "running", "msg": f"Copilot에 {len(asked)}건 질문 중", "started": time.time()}

    def work():
        try:
            ans = ai.ask(st, prompt)
            if kind in ("symbols", "missing"):               # v13: ask twice independently, keep what agrees
                JOBS[key]["msg"] = "같은 질문을 한 번 더 (두 답 일치 확인)"
                ans2 = ai.ask(st, prompt + "\n(Second, independent reading: judge every item again from the images only.)")
                task["second"] = ans2
            ai_accept_answer(name, task, ans, source=st["provider"])
            JOBS[key].update(state="done", msg="완료", elapsed=round(time.time() - JOBS[key]["started"]))
        except Exception as e:
            JOBS[key].update(state="error", msg=str(e))

    threading.Thread(target=work, daemon=True).start()
    return {"manual": False, "started": True}


def ai_accept_answer(name: str, task: dict, answer: str, source="manual"):
    d = pdir(name)
    if task["kind"] == "legend":
        sym, rules = ait.parse_legend(answer)
        if not sym and not rules:
            raise ValueError("답변에서 레전드 항목을 찾지 못했습니다 (형식 확인)")
        if sym:
            ait.add_suggestions(d, "legend", sym, source)
        if rules:
            ait.add_suggestions(d, "legend_rule", rules, source)
        (d / "ai_pending.json").unlink(missing_ok=True)
        return len(sym) + len(rules)
    if task["kind"] == "missing":
        tiles = ait.load(d / "ai_missing_tiles.json", [])
        items = ait.parse_missing(answer, tiles)
        if task.get("second"):
            items = ait.agree(items, ait.parse_missing(task["second"], tiles))
    elif task["kind"] in ("symbols", "ioconf"):
        items = ait.parse_symbols(answer, set(task["asked"]))
        if task.get("second"):
            items = ait.agree(items, ait.parse_symbols(task["second"], set(task["asked"])))
        ex = extracted(name)
        by = {s.sid: s for s in ex[1]} if ex else {}
        for it in items:
            s = by.get(it["id"])
            if s:
                it.update(page=s.page, dwg=s.dwg, coord=f"{round(s.cx)},{round(s.cy)}", text=f"{s.func} {s.number}")
    else:
        items = ait.parse_funcs(answer, set(task["asked"]))
    if not items and task["kind"] != "missing":
        raise ValueError("답변에서 유효한 항목을 찾지 못했습니다 (형식 확인)")
    if items:
        ait.add_suggestions(d, "symbols" if task["kind"] == "ioconf" else task["kind"], items, source)
    (d / "ai_pending.json").unlink(missing_ok=True)
    return len(items)


# ------------------------------------------------------------------ extraction job
def start_extract(name: str):
    m = meta(name)
    pdf = m.get("files", {}).get("pdf")
    if not pdf:
        raise ValueError("P&ID PDF를 먼저 올려 주세요")
    protect.require_pdf(pdir(name) / "input" / pdf, "다시 추출하려면 도면을 직접 읽어야 하는데 P&ID PDF에 보안이 걸려 있는데",
                        "P&ID 파일을 선택해 주시면 올린 뒤 바로 추출합니다")
    with LOCK:
        if JOBS.get(name, {}).get("state") == "running":
            return
        JOBS[name] = {"state": "running", "page": 0, "total": 0, "symbols": 0, "started": time.time(), "msg": "레전드 학습"}

    def work():
        try:
            def prog(p, n, k):
                j = JOBS[name]
                j.update(page=p, total=n, symbols=j["symbols"] + k, msg=f"심볼 인식 {p}/{n} 페이지")
            d = pdir(name)
            run_extract(d / "input" / pdf, d / "extract.json", progress=prog)
            CACHE.pop(name, None)
            shutil.rmtree(d / "cache", ignore_errors=True)
            (d / "cache").mkdir(exist_ok=True)
            m2 = meta(name)
            m2["extracted"] = time.strftime("%Y-%m-%d %H:%M")
            save_meta(name, m2)
            JOBS[name].update(msg="도면 페이지 이미지 저장 (보안이 다시 걸려도 화면에 쓰기 위해)")
            cache_pages(name, wait=True)
            JOBS[name].update(state="done", msg="완료", elapsed=round(time.time() - JOBS[name]["started"]))
        except Exception as e:  # report to the UI
            JOBS[name].update(state="error", msg=str(e), trace=traceback.format_exc())

    threading.Thread(target=work, daemon=True).start()


def cache_pages(name: str, wait: bool = False):
    """Save page images/positions while the P&ID is readable (background)."""
    key = name + ":raster"
    if JOBS.get(key, {}).get("state") == "running":
        return
    d = pdir(name)
    pdf = d / "input" / meta(name)["files"]["pdf"]
    if protect.pdf_locked(pdf):
        return
    JOBS[key] = {"state": "running", "page": 0, "total": 0, "msg": "도면 페이지 이미지 저장 중"}

    def work():
        try:
            pagecache.build(pdf, d, progress=lambda i, n: JOBS[key].update(page=i, total=n,
                                                                         msg=f"도면 페이지 이미지 저장 {i}/{n}"))
            JOBS[key].update(state="done", msg="완료")
            warm_pages(name, cards=True)
        except Exception as e:
            JOBS[key].update(state="error", msg=str(e))

    if wait:
        work()
    else:
        threading.Thread(target=work, daemon=True).start()


def page_texts_cached(name: str) -> dict:
    d = pdir(name)
    f = d / "cache" / "page_texts.json"
    if f.exists():
        return {k: tuple(v) for k, v in json.loads(f.read_text(encoding="utf-8")).items()}
    pdf = d / "input" / meta(name)["files"]["pdf"]
    protect.require_pdf(pdf, "레퍼런스 비교에 도면 글자가 필요한데 P&ID PDF에 보안이 걸려 있는데")
    from ..extract import page_texts
    return page_texts(pdf)


# ------------------------------------------------------------------ views
def project_state(name: str):
    m = meta(name)
    d = pdir(name)
    st = {"meta": m, "job": JOBS.get(name, {"state": "idle"}), "extracted": (d / "extract.json").exists(),
          "protected": protect.scan(d, {**m.get("files", {}), "concept": "concept.xlsx"}),
          "pages_cached": pagecache.ready(d), "cache_job": JOBS.get(name + ":raster", {"state": "idle"}),
          "ref_score": ait.load(d / "cache" / "ref_score.json", None) if (m.get("files") or {}).get("ref") else None}
    if m.get("files", {}).get("pdf") and not st["pages_cached"] and "pdf" not in st["protected"]:
        cache_pages(name)                          # PDF readable right now: save the page images
    ex = extracted(name)
    if ex:
        data, syms, notes = ex
        st["old_extract"] = "sheets" not in data
        by = {}
        for s in syms:
            by[s.cls] = by.get(s.cls, 0) + 1
        st["extract"] = {
            "pdf": data["pdf"], "pages": data["page_count"], "symbols": len(syms),
            "by_class": by,
            "esd_linked": 0, "dcs_linked": 0,
            "pumps": sum(1 for s in syms if s.func == "EQUIP:P"),
            "packages": sum(1 for s in syms if s.func == "EQUIP:PK"),
            "vendor_symbols": sum(1 for s in syms if s.vendor),
            "vendor_areas": sorted({s.vendor for s in syms if s.vendor}),
            "notes": sum(len(n.notes) for n in notes.values()),
            "train_sheets": [d for d, n in notes.items() if n.copies],
            "line_evidence": sum(1 for s in syms if s.role == "device" and s.line),
            "devices": sum(1 for s in syms if s.role == "device"),
        }
        try:                                       # drawn field instruments wired to DCS / ESD (current checklist)
            rows = computed(name)[4]
            drawn = [r for r in rows if r.origin == "도면인식" and r.io in ("AI", "AO", "DI", "DO", "TC/RTD")]
            st["extract"]["dcs_linked"] = len({r.src_tag or r.tag for r in drawn if r.system == "DCS"})
            st["extract"]["esd_linked"] = len({r.src_tag or r.tag for r in drawn if r.system == "ESD"})
        except Exception as e:                     # show the reason instead of a silent 0
            st["extract"]["dcs_linked"] = st["extract"]["esd_linked"] = None
            st["calc_error"] = str(e)
    if CACHE.get(name, {}).get("notice"):
        st["notice"] = CACHE[name]["notice"]
    return st


# clearer names shown on screen (the checklist workbook keeps its own text)
LABELS = {
    "B01": ("트레인 복제 노트 적용", "ON: 'TRAIN 12~18 ARE IDENTICAL TO TRAIN 11' 같은 노트가 있는 시트의 행을 트레인 수만큼 복제"),
    "B03": ("'ONLY ONE IS SHOWN' 노트 시트 → 실제 대수 입력",
            "도면에는 1대만 그려져 있고 실제로는 여러 대라는 노트. 대수는 노트에 없어서 시트별로 직접 입력 (입력 시 시트 행 × 대수)"),
    "C01": ("패키지 기본 연결 방식", "아래 패키지 표에서 개별 지정하지 않은 패키지에 적용. 전부 하드와이어 = 경계 안 계기 IO 전부 + 운전/Trip 점(C05~C08) · "
                                    "혼합 = 운전/Trip 점 + 통신 (경계 안 계기는 벤더 PLC로, A03 OFF) · 벤더PLC+통신 = 통신만"),
    "C05": ("[혼합·하드와이어 패키지] ESD Trip 명령 (DO)", "연결 방식이 '혼합' 또는 '전부 하드와이어'인 패키지 1대당 점수"),
    "C06": ("[혼합·하드와이어 패키지] ESD Trip 상태 (DI)", "연결 방식이 '혼합' 또는 '전부 하드와이어'인 패키지 1대당 점수"),
    "C07": ("[혼합·하드와이어 패키지] DCS 상태 (Run/Fault/Common Alarm, DI)", "연결 방식이 '혼합' 또는 '전부 하드와이어'인 패키지 1대당 점수"),
    "C08": ("[혼합·하드와이어 패키지] DCS 명령 (Start/Permissive, DO)", "연결 방식이 '혼합' 또는 '전부 하드와이어'인 패키지 1대당 점수"),
    "C09": ("도면 미개발 패키지 ('P&ID TO BE DEVELOPED LATER') Allowance",
            "아래 AI/AO/DI/DO 점수를 패키지 1대당 인덱스 행으로 추가. 모두 0이면 패키지 Typical로 추정"),
}
NOTE_SEARCH = {"B01": ("IDENTICAL TO TRAIN", "PREFIXED BY"), "B03": ("ONLY ONE",), "C09": ("DEVELOPED LATER", "DEVELOPED IN")}


def _note_items(name: str):
    ex = extracted(name)
    out = {"B01": [], "B03": [], "C09": []}
    if not ex:
        return out
    d = dec.load(pdir(name))
    for dwg, pn in ex[2].items():
        if pn.copy_text or pn.train_range:
            n = len(pn.copies) + 1 if pn.copies else 1
            out["B01"].append({"dwg": dwg, "page": pn.page, "title": pn.title,
                               "text": pn.copy_text or f"PREFIXED BY TRAIN NUMBER {pn.train_range[0]}~{pn.train_range[1]}",
                               "effect": f"트레인 {n}개 (원본 + 복제 {len(pn.copies)})" if pn.copies else "태그 접두만 적용 (복제 없음)",
                               "q": "B01"})
        if pn.only_one:
            out["B03"].append({"dwg": dwg, "page": pn.page, "title": pn.title, "text": pn.only_one,
                               "qty": d["only_one"].get(dwg, ""), "q": "B03"})
        if pn.later:
            out["C09"].append({"dwg": dwg, "page": pn.page, "title": pn.title, "text": pn.later, "q": "C09"})
    return out


def _typical_view(con: Concept, typ: str):
    pts = []
    for p in con.points:
        if p.typical != typ:
            continue
        pts.append({"func": p.func, "suffix": p.suffix, "desc": p.desc, "system": con.system(p.system), "io": p.io,
                    "qty": con.qty(p.qty), "qty_id": p.qty if isinstance(p.qty, str) else "",
                    "cond": p.cond, "active": con.cond_ok(p.cond) and con.qty(p.qty) > 0})
    return pts


def concept_view(name: str):
    con = concept(name)
    groups = []
    for iid, it in con.items.items():
        if not groups or groups[-1]["title"] != it["group"]:
            groups.append({"title": it["group"], "items": []})
        row = {"id": iid, **{k: it[k] for k in ("name", "type", "value", "default", "choices",
                                                 "effect", "basis", "status", "status_note")}}
        if iid in LABELS:
            row["name"], row["effect"] = LABELS[iid]
        groups[-1]["items"].append(row)
    pk = []
    ex = extracted(name)
    seen = set()
    if ex:
        for s in ex[1]:
            if s.func == "EQUIP:PK":
                typ, conn, prow, src = con.package_typical(s.number)
                units = s.notes[0].split(":", 1)[1] if s.notes else ""
                pn = ex[2].get(s.dwg)
                pk.append({"tag": s.number, "dwg": s.dwg, "title": s.title, "units": units,
                           "conn": conn, "typical": typ, "source": src, "later": bool(pn and pn.later),
                           "qty": (prow or {}).get("qty") or max(1, len([u for u in units.split("/") if u]))})
                seen.add(s.number)
    for p in con.packages:
        if not any(p["tag"].startswith(t) for t in seen):
            pk.append({"tag": p["tag"], "dwg": p.get("dwg"), "title": p.get("name"), "units": "",
                       "conn": p.get("conn"), "typical": p.get("typical"), "source": "Package_Concept",
                       "qty": p.get("qty"), "later": False})
    typs = sorted({p.typical for p in con.points if p.typical.startswith(("MTR-", "PKG-", "IF-"))})
    d = dec.load(pdir(name))
    return {"groups": groups, "packages": pk, "changed": len(con.changed()), "overlay_default": con.on("I03"),
            "notes": _note_items(name), "typicals": {t: _typical_view(con, t) for t in typs},
            "allowance": {k: int(d["allowance"].get(k, 0) or 0) for k in ("AI", "AO", "DI", "DO")}}


def note_png(name: str, page: int, which: str) -> bytes:
    """Crop of the drawing around the note that drives a checklist item (highlighted)."""
    m = meta(name)
    if pagecache.has_page(pdir(name), page):
        return pagecache.note(pdir(name), page, which)
    protect.require_pdf(pdir(name) / "input" / m["files"]["pdf"],
                        "노트 위치 이미지를 만들려면 도면이 필요한데 P&ID PDF에 보안이 걸려 있는데")
    doc = fitz.open(pdir(name) / "input" / m["files"]["pdf"])
    pg = doc[page - 1]
    hits = []
    for q in pagecache.NOTE_SEARCH.get(which, ()):
        hits += pg.search_for(q)
    if not hits:
        raise ValueError("도면에서 노트 위치를 찾지 못했습니다")
    r = fitz.Rect(hits[0])
    for h in hits[1:3]:
        if abs(h.y0 - r.y0) < 200:
            r |= h
    sh = pg.new_shape()
    for h in hits:
        sh.draw_rect(h + (-2, -2, 2, 2))
    sh.finish(color=(0.88, 0.12, 0.22), fill=(1, 0.85, 0.2), fill_opacity=0.35, width=1.2)
    sh.commit()
    clip = (r + (-330, -60, 330, 90)) & pg.rect
    return pg.get_pixmap(dpi=130, clip=clip).tobytes("png")


def summary_view(name: str):
    c = computed(name)
    if not c:
        return {"ready": False}
    data, syms, notes, con, rows, log = c
    s = summarize(rows, con)
    s["ready"] = True
    s["origins"] = ORIGINS
    s["scenarios"] = meta(name).get("scenarios", [])
    return s


REASONS = [("IO 판정 불일치", "IO 판정 불일치"), ("ESD interlock", "ESD 연결"), ("interlock link via actuator", "ESD 연결 추정"),
           ("벤더 경계", "벤더 경계 안"), ("번호 중복인지 확인", "중복 태그"), ("same tag", "중복 태그"), ("ONLY ONE IS SHOWN", "대수 확인 필요"),
           ("IO 규칙표에 없음", "미분류 기능코드"), ("function code not in", "미분류 기능코드"), ("IO 제외", "벤더 PLC 내부"), ("물량 미상", "패키지 물량 미상")]
# rule-decided rows: kept as evidence (근거 자료), not asked
EVIDENCE = {"파생/가정 행", "ESD 연결", "벤더 경계 안", "벤더 PLC 내부"}


def review_view(name: str, q: dict):
    c = computed(name)
    if not c:
        return {"ready": False}
    data, syms, notes, con, rows, log = c
    items, counts, ev_counts, decided = [], {}, {}, []
    for r in rows:
        if r.kind == "function" or r.origin in ("스페어", "트레인복제", "대수복제"):
            continue
        text = "; ".join(x for x in r.inform if not x.startswith("사용자 판단"))
        tags = [label for key, label in REASONS if key in text]
        it = {"card": r.sid or (f"p{r.page}_{r.coord}" if r.page and r.coord else ""), "key": r.key,
              "tag": r.tag, "desc": r.desc, "system": r.system, "io": r.io, "status": r.status,
              "origin": r.origin, "dwg": r.dwg, "page": r.page, "coord": r.coord, "vendor": r.vendor_pkg,
              "inform": text, "basis": r.basis, "explain": explain(r.inform, r)}
        if r.decided:
            if "#" not in r.key:                 # qty copies follow their source row
                decided.append({**it, "decided": r.decided, "reasons": tags})
            continue
        if r.status == "확정" and not tags:
            continue
        if r.status != "확정" and not tags:
            tags = ["파생/가정 행"] if r.derived else ["도형 일치도 낮음"]
        it["reasons"] = tags
        it["evidence"] = all(t in EVIDENCE for t in tags)
        bucket = ev_counts if it["evidence"] else counts
        for t in tags:
            bucket[t] = bucket.get(t, 0) + 1
        items.append(it)
    dk = dec.load(pdir(name))["rows"]
    for k, e in dk.items():               # excluded rows are gone from `rows`: list them so they can be undone
        if e.get("action") == "exclude":
            tag, _, desc = k.partition("|")
            decided.append({"key": k, "tag": tag, "desc": desc, "decided": "인덱스에서 제외", "reasons": [],
                            "card": "", "system": "", "io": "", "dwg": "", "page": 0, "coord": "", "origin": ""})
    ov = overrides(name)["symbols"]
    by = {s.sid: s for s in syms}
    for sid, o in ov.items():               # tag-like text the user judged by hand
        if str(o.get("reason", "")).startswith("사용자 판단") and sid in by:
            s = by[sid]
            decided.append({"key": "", "sid": sid, "tag": f"{s.func}-{s.number}", "desc": "태그 모양 글자",
                            "decided": "계기 아님" if o["class"] == "NOT_A_TAG" else f"현장 계기로 인정 {o.get('tag', '')}",
                            "reasons": [], "card": sid, "system": "", "io": "", "dwg": s.dwg, "page": s.page,
                            "coord": f"{round(s.cx)},{round(s.cy)}", "origin": "도면인식"})
    for s in syms:
        if s.role == "candidate" and s.sid not in ov:
            counts["미인식 후보"] = counts.get("미인식 후보", 0) + 1
            items.append({"card": s.sid, "key": "", "sid": s.sid, "tag": f"{s.func}-{s.number}",
                          "desc": "규칙에 맞지 않은 태그 모양 글자", "system": "?", "io": "-",
                          "status": "불명", "origin": "도면인식", "dwg": s.dwg, "page": s.page,
                          "coord": f"{round(s.cx)},{round(s.cy)}", "vendor": s.vendor, "inform": "; ".join(s.notes),
                          "basis": "", "reasons": ["미인식 후보"], "evidence": False,
                          "explain": [{"k": "ask", "t": "태그처럼 생긴 글자인데 레전드 심볼 규칙에 맞지 않아 계기인지 알 수 "
                                                        "없습니다. 확대 이미지를 보고 계기면 '현장 계기로 인정', 라인번호·노트면 "
                                                        "'계기 아님'을 눌러 주세요."}]})
    view = q.get("view", ["todo"])[0]
    f = q.get("reason", [""])[0]
    if view == "decided":
        sel = decided
    else:
        sel = [i for i in items if i["evidence"] == (view == "evidence")]
    if f:
        sel = [i for i in sel if f in i["reasons"]]
    pages = sorted({(s.page, s.dwg, s.title) for s in syms if s.page})
    notes_list = [{"dwg": d, "text": t, "effect": e} for d, n in notes.items() for t, e in n.notes]
    return {"ready": True, "counts": counts, "evidence_counts": ev_counts, "view": view,
            "n_todo": sum(1 for i in items if not i["evidence"]), "n_evidence": sum(1 for i in items if i["evidence"]),
            "n_decided": len(decided), "items": sel[:600], "total": len(sel),
            "pages": [{"page": p, "dwg": d, "title": t} for p, d, t in pages],
            "page_size": data["page_size"], "notes": notes_list}


def row_decide(name: str, b: dict):
    """Apply a review decision to one or more rows (keys). Body:
    {keys, action: ok|exclude|edit|undo, edit: {...}} or {keys, text, preview}."""
    d = pdir(name)
    if b.get("sid"):                       # unrecognised tag-like text: not a tag / accept as field instrument
        f = d / "overrides.json"
        ov = ait.load(f, {"symbols": {}, "rules": []})
        if b.get("action") == "undo":
            ov["symbols"].pop(b["sid"], None)
        elif b.get("action") == "exclude":
            ov["symbols"][b["sid"]] = {"class": "NOT_A_TAG", "tag": "", "io": "-", "system": "-", "reason": "사용자 판단"}
        else:
            ov["symbols"][b["sid"]] = {"class": "FIELD", "tag": b.get("tag", ""), "io": None, "system": None,
                                       "reason": "사용자 판단: 현장 계기"}
        ait.save(f, ov)
        return {"ok": True}
    keys = [k for k in (b.get("keys") or []) if k]
    if not keys:
        raise ValueError("대상 행이 없습니다")
    if b.get("action") == "undo":
        dd = dec.load(d)
        for k in keys:
            dd["rows"].pop(k, None)
        dec.save(d, dd)
        return {"ok": True}
    if "text" in b:
        e = dec.parse(b["text"])
        via = "규칙"
        st = ai.load_settings(HOME)
        if not e.get("understood") and st["provider"] == "copilot_cli" and b.get("use_ai", True):
            c = computed(name)
            r = next((x for x in c[4] if x.key == keys[0]), None) if c else None
            prompt = dec.AI_PROMPT.format(tag=getattr(r, "tag", keys[0]), desc=getattr(r, "desc", ""),
                                          system=getattr(r, "system", ""), io=getattr(r, "io", ""),
                                          dwg=getattr(r, "dwg", ""), text=b["text"])
            e = dec.from_ai(ait.extract_json(ai.ask(st, prompt)), b["text"])
            via = "AI"
    else:
        e = {"action": b.get("action", "ok"), **(b.get("edit") or {})}
        if b.get("note"):
            e["note"] = b["note"]
    e.pop("understood", None)
    if b.get("preview"):
        return {"edit": e, "summary": dec.summary(e), "via": via if "text" in b else "선택"}
    dd = dec.load(d)
    for k in keys:
        dd["rows"][k] = e
    dec.save(d, dd)
    return {"ok": True, "summary": dec.summary(e), "count": len(keys)}


def warm_pages(name: str, cards: bool = False):
    """Render the review page images (and the review crops) in the background."""
    key = name + ":warm"
    if JOBS.get(key, {}).get("state") == "running":
        return
    JOBS[key] = {"state": "running"}

    def work():
        try:
            ex = extracted(name)
            for p in sorted({s.page for s in ex[1] if s.page}) if ex else []:
                page_png(name, p)
            if cards:
                for v in ("todo", "evidence"):
                    for it in review_view(name, {"view": [v]}).get("items", []):
                        if it.get("card"):
                            try:
                                card_png(name, it["card"])
                            except Exception:
                                pass
        except Exception:
            pass
        JOBS[key] = {"state": "done"}

    threading.Thread(target=work, daemon=True).start()


def page_png(name: str, page: int) -> Path:
    d = pdir(name)
    out = d / "cache" / f"page_{page}.png"
    if out.exists():
        return out
    m = meta(name)
    ex = extracted(name)
    if pagecache.has_page(d, page):
        boxes = [(s.cx, s.cy, s.radius * 1.15, tuple(int(c * 255) for c in COLORS.get(s.cls, (0.3, 0.3, 0.3))))
                 for s in (ex[1] if ex else []) if s.page == page and s.role != "equipment"]
        return pagecache.overview(d, page, out, boxes)
    protect.require_pdf(d / "input" / m["files"]["pdf"],
                        "이 페이지 전체 도면 이미지가 아직 저장되지 않았는데 P&ID PDF에 보안이 걸려 있는데")
    doc = fitz.open(d / "input" / m["files"]["pdf"])
    pg = doc[page - 1]
    inv = ~pg.rotation_matrix
    from ..boundary import find_regions, legend_width
    for rg in find_regions(pg, legend_width(doc)):
        sh = pg.new_shape()
        sh.draw_rect(rg.rect * inv)
        sh.finish(color=(0.49, 0.4, 0.8), width=3, dashes="[12 4 3 4] 0")
        sh.commit()
    for s in (ex[1] if ex else []):
        if s.page != page or s.role == "equipment":
            continue
        r = s.radius * 1.15
        sh = pg.new_shape()
        sh.draw_rect(fitz.Rect(s.cx - r, s.cy - r, s.cx + r, s.cy + r) * inv)
        sh.finish(color=COLORS.get(s.cls, (0.3, 0.3, 0.3)), width=1.8)
        sh.commit()
    pg.get_pixmap(dpi=60).save(out)
    return out


def card_png(name: str, key: str) -> Path:
    """Marked-up crop for one review item. key = symbol id, or 'p<page>_<x>,<y>'."""
    import hashlib
    from ..markup import crop
    d = pdir(name)
    out = d / "cache" / "cards" / (hashlib.md5(key.encode()).hexdigest()[:16] + ".png")
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    ex = extracted(name)
    sym = next((s for s in ex[1] if s.sid == key), None) if ex else None
    if sym:
        page, cx, cy, r = sym.page, sym.cx, sym.cy, sym.radius
    else:
        pg, xy = key[1:].split("_", 1)
        page, (cx, cy), r = int(pg), map(float, xy.split(",")), 18
    if pagecache.has_page(d, page):
        return pagecache.card(d, page, cx, cy, out, sym=sym, radius=r)
    c = CACHE.setdefault(name, {}).setdefault("regions", {})
    pdf = d / "input" / meta(name)["files"]["pdf"]
    protect.require_pdf(pdf, "이 항목의 확대 이미지가 아직 저장되지 않았는데 P&ID PDF에 보안이 걸려 있는데")
    if page not in c:
        from ..boundary import find_regions, legend_width
        doc = fitz.open(pdf)
        c[page] = find_regions(doc[page - 1], legend_width(doc))
    return crop(pdf, page, cx, cy, out, sym=sym, radius=r, regions=c[page])


def _area_map(name: str) -> dict:
    d = pdir(name)
    am = d / "area_map.yaml" if (d / "area_map.yaml").exists() else PROTO / "area_map.yaml"
    return ((load_protocol(am) or {}).get("map") or {}) if am.exists() else {}


# ------------------------------------------------------------------ plot plan
def _plot_dec(name: str) -> dict:
    f = pdir(name) / "plot_decisions.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def plot_read(name: str):
    """Plot plan read once per file version (plot.json); None when no plot uploaded."""
    from .. import plot as plotmod
    d, files = pdir(name), meta(name).get("files", {})
    if not files.get("plot"):
        return None
    pf = d / "input" / files["plot"]
    rf = d / "input" / files["plotref"] if files.get("plotref") else None
    # v13.6: content hash, not mtime - a fresh clone / unzip on another PC keeps the cache (and its picture)
    fh = lambda f: hashlib.sha256(f.read_bytes()).hexdigest()[:16] if f else ""
    key = [files["plot"], fh(pf), files.get("plotref"), fh(rf), "v5"]   # v5: eq_shapes
    cj = d / "cache" / "plot.json"
    old = json.loads(cj.read_text(encoding="utf-8")) if cj.exists() else None
    if old and old.get("_key") == key:
        return old
    # v13.19: the company label re-wraps the PDF on disk (cover page + encrypted body) - the bytes change, the drawing does not.
    # Keep what was read while it was readable (same file names); never re-read a cover page as the plot.
    locked = protect.pdf_locked(pf) or (rf is not None and protect.pdf_locked(rf))
    if locked:
        k0 = (old or {}).get("_key") or []
        if old and k0[:1] == key[:1] and k0[2:3] == key[2:3]:
            return old
        raise protect.Protected(pf, "PLOT PLAN PDF에 보안이 걸려 있어 프로그램이 도면을 읽을 수 없는데",
                                "STEP 2에서 내 권한으로 보안해제한 PLOT을 한 번 다시 올려 주세요. 올리는 즉시 읽어서 저장해 두므로 그 뒤로는 보안이 다시 걸려도 계속 씁니다")
    pl = plotmod.read_plot(pf, rf)
    pl["_key"] = key
    (d / "cache").mkdir(exist_ok=True)
    cj.write_text(json.dumps(pl, ensure_ascii=False), encoding="utf-8")
    (d / "cache" / "plot_50.png").unlink(missing_ok=True)
    (d / "cache" / "plot_hi.png").unlink(missing_ok=True)
    return pl


_MODEL_RACKS = {}


def proto_params() -> dict:
    """common protocol params (all rules) - the program reads its criteria here (protocol = behaviour)."""
    from .. import orders as OR, common_rules as CR
    try:
        return CR.params_flat(OR.load_common(HOME))
    except Exception:                                      # noqa: BLE001
        return CR.params_flat({"rules": CR.RULES})


def model_racks(name: str, values: dict | None = None):
    """racks of the 3D model (STEP 10) moved into plot pt with the fitted transform; cached per file version.
    -> {"rects": [[x0,y0,x1,y1,rack id]], "cable_el": {rack id: EL}, "main_el": EL of the longest rack, "fit": summary}"""
    from .. import twin
    files = meta(name).get("files", {})
    pl = plot_read(name)
    if not files.get("model3d") or not pl:
        return None
    f = pdir(name) / "input" / files["model3d"]
    if not f.exists():
        return None
    cv = values or cable.load(pdir(name))["values"]
    use_refs = str(cv.get("rack_refs", "사용"))
    refs_off = {x.strip() for x in str(cv.get("rack_refs_off") or "").split(",") if x.strip()}
    key = (name, files["model3d"], f.stat().st_mtime_ns, str(pl.get("_key")), use_refs, tuple(sorted(refs_off)))
    if key in _MODEL_RACKS:
        return _MODEL_RACKS[key]
    base = twin.parse_base(f)
    base["racks"] = {k: r for k, r in base["racks"].items()
                     if not r.get("ref") or (use_refs == "사용" or (use_refs == "서브 랙만" and r.get("kind") == "sub")) and k not in refs_off}
    ours = [{"id": f"RACK-{i + 1:02d}", "rect_pt": r[:4], "axis": "x" if (r[4] if len(r) > 4 else "H") == "H" else "y"}
            for i, r in enumerate(pl.get("racks") or [])]
    # v13.9: the Base (routing) keeps the tag-text fit for now - the outline fit moves the 3D racks <= 0.6 m and that flips
    # routes on a rack edge (UG +119 m on '-2'). Switch when the rack-edge rule is settled (인수인계 열린 질문).
    tf = twin.fit(pl, ours, base, outlines=False)
    s, tx, tz = tf["s"], tf["tx"], tf["tz"]
    rects, els, lens = [], {}, {}
    eqr = [[(e["box"]["x0"] - tx) / s, (e["box"]["z0"] - tz) / s, (e["box"]["x1"] - tx) / s, (e["box"]["z1"] - tz) / s, tag]
           for tag, e in base["equipment"].items()]
    for k in base["racks"].values():
        if k["a0"] is None:
            continue
        if k["dir"] == "NS":
            X0, X1, Z0, Z1 = k["off"] - k["half"], k["off"] + k["half"], k["a0"], k["a1"]
        else:
            X0, X1, Z0, Z1 = k["a0"], k["a1"], k["off"] - k["half"], k["off"] + k["half"]
        rects.append([(X0 - tx) / s, (Z0 - tz) / s, (X1 - tx) / s, (Z1 - tz) / s, k["id"]])
        els[k["id"]] = k["cable_el"]
        lens[k["id"]] = abs(k["a1"] - k["a0"])
    main = max(lens, key=lens.get) if lens else None
    out = {"rects": rects, "eq": eqr, "cable_el": els, "main_el": els.get(main), "main": main,
           "fit": {k: tf[k] for k in ("median_m", "max_m", "anchors", "rack_anchors", "formula")}}
    _MODEL_RACKS.clear()
    _MODEL_RACKS[key] = out
    return out


def plot_layout(name: str, rows, values: dict | None = None, dec: dict | None = None):
    """values / dec: a proposed (not saved) setting set / decision set (3D 반영 제안 미리보기)."""
    from .. import plot as plotmod
    pl = plot_read(name)
    if not pl:
        return None
    try:
        pt = page_texts_cached(name)
    except Exception:
        pt = {}
    dd = dict(_plot_dec(name) if dec is None else dec)
    vals = values or cable.load(pdir(name))["values"]
    src = vals.get("rack_src", "PLOT 인식")
    use_eq = str(vals.get("slot_3d_eq", "")).startswith("사용")
    if src != "PLOT 인식" or use_eq:
        try:
            mr = model_racks(name, vals)
        except Exception:                                  # noqa: BLE001 - a broken model must not stop STEP 6
            mr = None
        if mr:
            if src != "PLOT 인식":
                dd["racks_model"] = mr["rects"]
                dd["rack_src"] = src
                dd["same_rack_pct"] = proto_params().get("P11.same_rack_pct")
            if use_eq:
                dd["eq_model"] = mr.get("eq") or []
    return plotmod.Layout(pl, pt, [r.unit for r in rows if r.unit], dd)


def plot_png(name: str) -> Path:
    d = pdir(name)
    f = d / "cache" / "plot_50.png"
    if not f.exists():
        plot_read(name)
        protect.require_pdf(d / "input" / meta(name)["files"]["plot"], "PLOT PLAN PDF에 보안이 걸려 있어 그림을 만들 수 없는데",
                            "STEP 2에서 내 권한으로 보안해제한 PLOT을 한 번 다시 올려 주세요 (올리는 즉시 그림까지 저장합니다)")
        doc = fitz.open(d / "input" / meta(name)["files"]["plot"])
        doc[0].get_pixmap(dpi=50).save(f)
    return f


HI_SIDE = 9000                                         # px, long side of the high-quality plot picture


def plot_png_hi(name: str) -> Path:
    """v13.20 그림 저장: the PLOT picture in high quality (about 200 dpi, long side up to HI_SIDE px).
    Made together with plot_50.png while the PDF is readable; if the PDF is locked later, the 50 dpi one is used."""
    d = pdir(name)
    f = d / "cache" / "plot_hi.png"
    if f.exists():
        return f
    try:
        pf = d / "input" / meta(name)["files"]["plot"]
        if protect.pdf_locked(pf):
            return plot_png(name)
        doc = fitz.open(pf)
        w, h = doc[0].rect.width, doc[0].rect.height
        dpi = max(50, min(200, int(HI_SIDE * 72 / max(w, h, 1))))
        (d / "cache").mkdir(exist_ok=True)
        doc[0].get_pixmap(dpi=dpi).save(f)
        return f
    except Exception:                                    # noqa: BLE001 - the screen picture is still fine
        return plot_png(name)


def save_capture(name: str, fn: str, data: bytes) -> dict:
    """v13.20 그림 저장: keep the picture the screen made in output/captures as well (the browser also downloads it)."""
    if not data.startswith(b"\x89PNG"):
        raise ValueError("PNG 그림이 아닙니다")
    fn = re.sub(r'[\\/:*?"<>|]', "_", fn or "").strip() or "PLOT.png"
    if not fn.lower().endswith(".png"):
        fn += ".png"
    o = pdir(name) / "output" / "captures"
    o.mkdir(parents=True, exist_ok=True)
    (o / fn).write_bytes(data)
    return {"path": str(o / fn), "file": fn}


def plot_update(name: str, b: dict):
    d = pdir(name)
    dd = _plot_dec(name)
    if b.get("reset"):
        dd = {}
    for k in ("room", "irp"):
        if b.get(k):
            dd[k] = [float(b[k][0]), float(b[k][1])]
    if b.get("scale_n"):                            # paper scale 1:N
        dd["m_per_pt"] = float(b["scale_n"]) * 25.4 / 72 / 1000
    if b.get("route_edit"):                          # {rid, poly}: a route dragged on the plot
        dd.setdefault("routes_edit", {})[b["route_edit"]["rid"]] = [[float(x), float(y)] for x, y in b["route_edit"]["poly"]]
    if b.get("jb_move"):                             # STEP 7: {jbs: [JB no], slot: slot id}
        mv = dd.setdefault("jb_moves", {})
        for j in b["jb_move"]["jbs"]:
            mv[str(j)] = str(b["jb_move"]["slot"])
    if b.get("jb_reset"):
        for j in (b["jb_reset"] if isinstance(b["jb_reset"], list) else [b["jb_reset"]]):
            (dd.get("jb_moves") or {}).pop(str(j), None)
    if b.get("tray_size"):                           # STEP 8: {seg, cls, w, n}
        t = b["tray_size"]
        dd.setdefault("tray_size", {}).setdefault(str(t["seg"]), {})[str(t["cls"])] = [int(t["w"]), max(1, int(t["n"]))]
    if b.get("tray_kind"):                           # v13.4 STEP 8: {segs: [segment ids], kind: UG / AG / 랙 / null(auto)}
        t = b["tray_kind"]
        ko = dd.setdefault("tray_kind", {})
        for sid in t.get("segs") or []:
            if t.get("kind") in ("UG", "AG", "랙"):
                ko[str(sid)] = t["kind"]
            else:
                ko.pop(str(sid), None)
    if b.get("sup_over"):                            # STEP 9: {seg (tray segment id), type?, span?}
        o = b["sup_over"]
        cur = dd.setdefault("sup_over", {}).setdefault(str(o["seg"]), {})
        if o.get("type") in ("L", "T", "H"):
            cur["type"] = o["type"]
        if o.get("span") not in (None, ""):
            cur["span"] = max(0.5, float(o["span"]))
        if o.get("ok"):
            cur["ok"] = True                         # answered 'keep the automatic choice'
    if b.get("sup_reset"):
        (dd.get("sup_over") or {}).pop(str(b["sup_reset"]), None)
    if b.get("tray_reset"):
        (dd.get("tray_size") or {}).pop(str(b["tray_reset"]), None)
    if b.get("route_reset"):
        (dd.get("routes_edit") or {}).pop(b["route_reset"], None)
    if b.get("rack_add"):                            # polyline drawn on the plot, pt
        dd.setdefault("racks_add", []).append([[float(x), float(y)] for x, y in b["rack_add"]])
    if b.get("rack_del") is not None:
        dd["racks_add"] = [r for i, r in enumerate(dd.get("racks_add", [])) if i != int(b["rack_del"])]
    if b.get("rack_toggle") is not None:             # switch an auto-detected rack off / on
        off = set(dd.get("racks_off", []))
        off ^= {int(b["rack_toggle"])}
        dd["racks_off"] = sorted(off)
    if b.get("confirm"):
        dd.setdefault("confirmed", [])
        if b["confirm"] not in dd["confirmed"]:
            dd["confirmed"].append(b["confirm"])
    (d / "plot_decisions.json").write_text(json.dumps(dd, ensure_ascii=False, indent=1), encoding="utf-8")


def cable_result(name: str, values: dict | None = None, dec: dict | None = None):
    c = computed(name)
    if not c:
        raise ValueError("먼저 추출을 실행해 주세요")
    s = cable.load(pdir(name))
    if values:
        s["values"] = {**s["values"], **values}
    try:                                                   # v13.3: C03 / C04 / H06 are the one place for these
        s["concept_notes"] = cable.apply_concept(s["values"], concept(name))
    except Exception:                                      # noqa: BLE001 - checklist unreadable: keep STEP 6 values
        s["concept_notes"] = []
    if s["values"].get("rack_el_src", "").startswith("3D"):     # tray EL from the model's cable tier (not saved)
        try:
            mr = model_racks(name, s["values"])
        except Exception:                                  # noqa: BLE001
            mr = None
        if mr and mr.get("main_el"):
            s["values"]["rack_el"] = mr["main_el"]
            s["rack_el_note"] = f"3D 모델 {mr['main']} 랙 케이블 단 EL {mr['main_el']} m"
    lay = plot_layout(name, c[4], s["values"], dec)
    return s, cable.build(c[4], s, _area_map(name), lay), lay


def plot_view(name: str, lay, res):
    pl = plot_read(name)
    if not pl:
        return None
    dd = _plot_dec(name)
    conf = set(dd.get("confirmed", []))
    sc = pl["scale"]
    m = lay.m_per_pt if lay else sc["m_per_pt"]
    q = []
    q.append({"id": "scale", "title": "축척",
              "text": (f"1pt = {m:.3f} m (종이 1:{m / (25.4 / 72) * 1000:.0f} 상당)" if m else "축척을 찾지 못했습니다"),
              "why": ("사용자 입력" if dd.get("m_per_pt") else " / ".join(sc["evidence"][:4])),
              "state": "ok" if (dd.get("m_per_pt") or "scale" in conf) else ("ask" if (not m or not sc["confident"]) else "check")})
    for k, lab, words in (("room", "제어실 (DCS/ESD 캐비닛)", "CCR / MCB / CONTROL"), ("irp", "IRP (모터 신호 출발점)", "IRP / MCC")):
        p = getattr(lay, k) if lay else None
        src = getattr(lay, f"{k}_src") if lay else ""
        q.append({"id": k, "title": lab,
                  "text": (f"도면의 {words} 글자 위치로 잡았습니다" if src == "도면 글자" else
                           "사용자가 지정한 위치" if src else f"{words} 글자를 찾지 못했습니다. 도면에서 위치를 눌러 주세요"),
                  "state": "ok" if (src == "사용자 지정" or k in conf) else ("check" if p else "ask"), "pos": p})
    g = (res or {}).get("geo") or {}
    st = {"장비": 0, "추정": 0}
    for x in (g.get("inst") or {}).values():
        st["추정" if x[2].startswith("추정") else "장비"] += 1
    ra = lay.racks_auto if lay else []
    q.append({"id": "racks", "title": "파이프랙",
              "text": f"사다리 모양 랙 {sum(1 for r in ra if not r[-1])}개 자동 인식"
                      + (f" (끈 것 {sum(1 for r in ra if r[-1])})" if any(r[-1] for r in ra) else "")
                      + (f" · 직접 그린 랙 {len(lay.racks_user)}개" if lay and lay.racks_user else ""),
              "why": "기둥 표시가 두 줄로 일정 간격 반복되는 곳. 틀린 랙은 눌러서 끄고, 빠진 랙은 다각선으로 그리세요",
              "state": "ok" if "racks" in conf else "check"})
    return {"racks": ra, "racks_user": lay.racks_user if lay else [], "obstacles": len(pl.get("obstacles") or []),
            "file": meta(name)["files"].get("plot"), "ref": meta(name)["files"].get("plotref"),
            "size": pl["size"], "m_per_pt": m, "questions": q, "geo": g,
            "located": st, "unlocated": g.get("unlocated", 0), "equipment": len(pl["equipment"])}


# ------------------------------------------------------------------ v13.4 progress of long requests
PROG: dict = {}                     # op id -> {key, t0, pct, msg, expect, done}
_TL = threading.local()
try:
    TIMING: dict = json.loads((HOME / "_timing.json").read_text(encoding="utf-8"))
except Exception:                                          # noqa: BLE001
    TIMING = {}


def _save_timing():
    try:
        HOME.mkdir(parents=True, exist_ok=True)
        (HOME / "_timing.json").write_text(json.dumps(TIMING, ensure_ascii=False, indent=0), encoding="utf-8")
    except Exception:                                      # noqa: BLE001
        pass


def prog(pct: float, msg: str = ""):
    """report progress of the current request (0-100) and what it is doing."""
    oid = getattr(_TL, "oid", None)
    if oid and oid in PROG:
        PROG[oid]["pct"] = max(0, min(99, round(pct, 1)))
        if msg:
            PROG[oid]["msg"] = msg


# ------------------------------------------------------------------ v13.4 app settings + 간이 모드 (개략 케이블 · JB)
def app_settings(upd: dict | None = None) -> dict:
    f = HOME / "_app.json"
    st = {"simple": False, "fit": True, "expert": False}
    try:
        st.update(json.loads(f.read_text(encoding="utf-8")))
    except Exception:                                      # noqa: BLE001 - first run / broken file
        pass
    if upd:
        st.update({k: v for k, v in upd.items() if k in ("simple", "fit", "expert")})
        HOME.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    return {**st, "version": VERSION}


def simple_view(name: str):
    """IO + area -> JBs and cable routes on the plot plan, numbers rounded ('약'). No settings, no edit tools."""
    from collections import Counter
    s, res, lay = cable_result(name)
    pp = plot_view(name, lay, res)
    c = computed(name)
    io = Counter(r.io for r in c[4] if r.kind != "function" and r.origin != "스페어" and r.io in ("AI", "AO", "DI", "DO"))
    trunk = [x for x in res["cables"] if x["kind"] != "분기"]
    rnd = lambda n, k=5: int(round(n / k) * k) if n >= 20 else int(n)
    total_m = sum(x["length"] for x in res["cables"])
    units = sorted({j["area"] for j in res["jbs"] if j.get("area")})
    return {"plot": pp, "io": dict(io), "io_total": sum(io.values()),
            "summary": {"jb": len(res["jbs"]), "trunk": rnd(len(trunk)), "branch": rnd(sum(1 for x in res["cables"] if x["kind"] == "분기")),
                        "km": round(total_m / 1000, 0) if total_m >= 10000 else round(total_m / 1000, 1), "units": units}}


def typical_dir(name: str) -> Path:
    d = pdir(name) / "input" / "typical"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_typical(f: Path, data: bytes):
    """picture (png / jpg) or a PDF page (first page, cropped to the drawn area) -> png."""
    if data[:5] == b"%PDF-":
        doc = fitz.open(stream=data, filetype="pdf")
        doc[0].get_pixmap(dpi=110).save(f)             # whole first page; crop in the PDF beforehand if needed
        return
    from PIL import Image
    import io
    im = Image.open(io.BytesIO(data))
    im.thumbnail((1400, 1400))
    im.convert("RGB").save(f, "PNG")


def cable_view(name: str):
    s, res, lay = cable_result(name)
    tr = cable.TR.build(res, lay, s, _plot_dec(name))
    trunk_areas = sorted({j["area"] for j in res["jbs"] if j["kind"] in ("필드", "Fieldbus 커플러")}
                         | {c.get("unit") or "00" for c in res["cables"] if c["kind"] in ("패키지", "통신")})
    return {"schema": cable.SCHEMA, "values": s["values"], "trunk": s["trunk"], "preset": s.get("preset", ""),
            "presets": cable.list_presets(HOME), "changed": len(cable.changed(s)), "company_preset": COMPANY_PRESET,
            "summary": res["summary"], "areas": trunk_areas,
            "jbs": [{k: j.get(k) for k in ("no", "kind", "area", "system", "cls", "is", "size", "used", "spare", "multi",
                                           "multi_size", "dwgs", "slot", "place", "moved", "material", "ex", "ip",
                                           "terminals", "gl_branch", "gl_multi", "fill", "tags")} for j in res["jbs"]],
            "jb_schema": cable.JB.SCHEMA, "size_table": cable.JB.size_table(s["values"]),
            "tray_schema": cable.TR.SCHEMA, "tray": tr,
            "tray_checklist": cable.TR.checklist(s["values"]),
            "sup_schema": cable.SP.SCHEMA, "sup": cable.SP.build(tr, s["values"], lay.m_per_pt if lay else None, _plot_dec(name), _obstacles(lay)),
            "sup_checklist": cable.SP.checklist(s["values"]), "sup_types": cable.SP.TYPES,
            "typicals": sorted(p.stem for p in typical_dir(name).glob("*.png")),
            "checklist": cable.JB.checklist(s["values"]),
            "cables": res["cables"][:400], "cables_total": len(res["cables"]),
            "plot": plot_view(name, lay, res)}


def cable_update(name: str, b: dict):
    d = pdir(name)
    s = cable.load(d)
    if b.get("reset"):
        s = {"values": dict(cable.DEFAULTS), "trunk": {}, "preset": ""}
    if b.get("preset_load"):
        cable.load_preset(HOME, b["preset_load"], s)
        _typicals_from_preset(name, b["preset_load"])
    for k, v in (b.get("set") or {}).items():
        cable.set_value(s, k, v)
    for a, m in (b.get("trunk") or {}).items():
        if str(m).strip() in ("", "None"):
            s["trunk"].pop(a, None)
        else:
            if float(m) < 0:
                raise ValueError("길이는 0 이상이어야 합니다")
            s["trunk"][a] = float(m)
    if b.get("preset_save"):
        s["preset"] = cable.save_preset(HOME, b["preset_save"], s)
        _typicals_to_preset(name, s["preset"])
    cable.save(d, s)
    return cable_view(name)


# ------------------------------------------------------------------ v13.2 output folders (LATEST / ISSUED / HISTORY)
def _hist(name: str, kind: str, ext: str, stamp: str | None = None) -> Path:
    from .. import outputs
    return outputs.history_path(pdir(name), kind, safe_name(name), ext, stamp)


def _finish(name: str, kind: str, path: Path):
    """stamp the fingerprint, copy to LATEST (fixed name), mark index changes since the last issued rev."""
    from .. import outputs
    fp = outputs.fingerprint(pdir(name), meta(name), cable.load(pdir(name))["values"], _plot_dec(name), VERSION)
    if path.suffix.lower() == ".xlsx":
        try:
            outputs.stamp_xlsx(path, fp, kind)
        except Exception:                                  # noqa: BLE001 - a labelled (protected) file stays as is
            pass
    dst = outputs.publish(pdir(name), path, kind, safe_name(name), fp)
    if kind == "index":
        iss = outputs.issued_list(pdir(name))
        if iss:
            last = iss[-1]
            f = pdir(name) / "output" / "ISSUED" / last["dir"] / ((last["files"].get("index") or {}).get("file") or "")
            if f.is_file():
                try:
                    outputs.mark_index_changes(dst, f, last["rev"])
                except Exception:                          # noqa: BLE001
                    pass
    return dst


def find_out(name: str, rel: str) -> Path:
    """an output file / folder by name: output/, output/HISTORY/, output/LATEST/ (ISSUED/<rev dir>/<file> too)."""
    o = pdir(name) / "output"
    rel = str(rel).replace("\\", "/").lstrip("/")
    if ".." in rel.split("/"):
        raise ValueError("bad path")
    for base in (o, o / "HISTORY", o / "LATEST", o / "ISSUED", o / "HISTORY" / OLD_OUT):
        if (base / rel).exists():
            return base / rel
    return o / rel


def cable_export(name: str):
    s, res, lay = cable_result(name)
    out = _hist(name, "cable", ".xlsx")
    tr = cable.TR.build(res, lay, s, _plot_dec(name))
    sup = cable.SP.build(tr, s["values"], lay.m_per_pt if lay else None, _plot_dec(name), _obstacles(lay))
    cable.write_xlsx(res, s, out, name, tr, sup)
    _finish(name, "cable", out)
    try:
        take_snapshot(name, "케이블 엑셀")
    except Exception:                                      # noqa: BLE001 - a snapshot never blocks an export
        pass
    return {"files": [out.name]}


def export_basis(name: str, sensitivity: bool = True):
    """산출근거 workbook (audit, relations, formulas with numbers, checklist sensitivity, findings)."""
    from .. import basis
    from ..pipeline import apply_overrides as _ao
    c = computed(name)
    if not c:
        raise ValueError("먼저 추출을 실행해 주세요")
    data, syms, notes, con, rows, log = c
    prog(2, "케이블 · JB 계산")
    s, res, lay = cable_result(name)
    dd, am, ob = _plot_dec(name), _area_map(name), _obstacles(lay)
    prog(6, "트레이 · 서포트 계산")
    tr = cable.TR.build(res, lay, s, dd)
    sp = cable.SP.build(tr, s["values"], lay.m_per_pt if lay else None, dd, ob)
    imap = cable.index_map(res, tr, sp)
    sc = sk = None
    if sensitivity:
        ov = overrides(name)
        ps, proto = _ao(syms, load_protocol(PROTO / "io_rules.yaml"), ov)
        con2 = concept(name)
        sc = basis.concept_sensitivity(ps, proto, con2, notes, (ov or {}).get("decisions"), s, am, lay, dd, ob,
                                       progress=lambda k, n: prog(10 + 40 * k / max(1, n), f"체크리스트 영향 {k}/{n}"))
        sk = basis.cable_sensitivity(rows, s, am, lay, dd, ob, con,
                                     progress=lambda k, n: prog(50 + 42 * k / max(1, n), f"설정 영향 {k}/{n}"))
    prog(93, "엑셀 쓰는 중")
    out = _hist(name, "basis", ".xlsx")
    try:
        dlog = json.loads((pdir(name) / "decision_log.json").read_text(encoding="utf-8"))
    except Exception:                                      # noqa: BLE001 - no log yet
        dlog = []
    manual = {"overrides": overrides(name), "plot": dd, "log": dlog}     # v13.19: 3_IO근거 C (what a person set)
    r = basis.write(out, name, rows, con, s, res, tr, sp, imap, sc, sk, manual)
    _finish(name, "basis", out)
    try:
        take_snapshot(name, "산출근거")
    except Exception:                                      # noqa: BLE001
        pass
    return {"files": [out.name], **r}


def twin_view(name: str):
    """STEP 10 screen: base model, alignment result, last handoff set."""
    from .. import twin
    files = meta(name).get("files", {})
    sv = cable.load(pdir(name))
    out = {"model": files.get("model3d"), "other": files.get("other3d"), "base": None, "fit": None, "error": None, "sets": [],
           "schema": twin.SCHEMA, "values": sv["values"], "moves": None, "rack_src": sv["values"].get("rack_src"),
           "rack_el_src": sv["values"].get("rack_el_src"), "seven": None}
    try:
        out["seven"] = seven_info(name)                    # v13.19: 7종 받기 (판 · 버전)
    except Exception:                                      # noqa: BLE001
        pass
    od = pdir(name) / "output"
    out["sets"] = sorted({p.name for p in list(od.glob("3D인계_*")) + list((od / "HISTORY").glob("3D인계_*")) if p.is_dir()},
                         reverse=True)[:10] if od.exists() else []
    if out["sets"] and (find_out(name, out["sets"][0]) / "clash_moves.json").exists():
        out["moves"] = json.loads((find_out(name, out["sets"][0]) / "clash_moves.json").read_text(encoding="utf-8"))
    if not files.get("model3d"):
        return out
    try:
        base = twin.parse_base(pdir(name) / "input" / files["model3d"])
        out["base"] = {k: base[k] for k in ("file", "sha256", "bytes", "three", "title", "dx_e", "refs")}
        out["base"]["equipment"] = len(base["equipment"])
        out["base"]["source"] = base.get("source", "")
        out["base"]["manual"] = len(base.get("manual") or [])
        from .. import loop3d as LP
        out["base"]["attach"] = LP.attach_mode((pdir(name) / "input" / files["model3d"]).read_text(encoding="utf-8", errors="replace"))
        out["base"]["racks"] = list(base["racks"].values())
        out["plot_size"] = (plot_read(name) or {}).get("size")
        d3 = data_3d(name)
        out["fit"] = twin.fit(plot_read(name) or {}, d3["racks"], base)
    except Exception as e:                                 # noqa: BLE001
        out["error"] = str(e)
    return out


# ------------------------------------------------------------------ v13.6 3D 구현 루프 (프롬프트 + 자료 → 회사 AI 3D → 코멘트 → 다음 Rev)
def _loop_pkg(name: str, rd: dict) -> Path:
    return find_out(name, rd["set"]) / rd["package"]


SEVEN = ("00_manifest.json", "01_scope.csv", "02_input_model_contract.json", "03_engineering_rules.json", "04_test_inputs.json",
         "05_validation.csv", "06_model_handoff.json")


def _seven_pkg(name: str):
    """v13.19: the standard 7 files people download = the newest package in LATEST/3D인계 (a new 판 and '다시 만들기' both refresh it)."""
    lt = pdir(name) / "output" / "LATEST" / "3D인계"
    pk = sorted(lt.glob("T1-CI_*/00_manifest.json"), key=lambda f: f.stat().st_mtime) if lt.exists() else []
    return pk[-1].parent if pk else None


def seven_info(name: str):
    """v13.19: the 7 files that go out = those of the last 판 (the 제출 zip takes them from there)."""
    from .. import loop3d as LP
    rs = LP.rounds(pdir(name))
    pk, rnd = (None, None)
    if rs:
        try:
            pk, rnd = _loop_pkg(name, rs[-1]), rs[-1]["round"]
        except Exception:                                  # noqa: BLE001
            pk = None
    pk = pk if pk and (pk / "00_manifest.json").exists() else _seven_pkg(name)
    if not pk:
        return None
    from .. import outputs as OUT
    man = json.loads((pk / "00_manifest.json").read_text(encoding="utf-8"))
    g = man.get("generator") or {}
    ver = g.get("version") or ""
    ent = (OUT.latest(pdir(name)) or {}).get("twin") or {}
    changed = False
    if ent.get("state"):
        try:
            now = OUT.fingerprint(pdir(name), meta(name), cable.load(pdir(name))["values"], _plot_dec(name), ent.get("pid_io") or ver or VERSION)["state"]
            changed = now != ent["state"]
        except Exception:                                  # noqa: BLE001
            pass
    return {"dir": pk.name, "round": rnd, "version": ver, "made_at": str(g.get("made_at") or "")[:16].replace("T", " "),
            "scope_rev": man.get("scope_rev"), "rule_rev": man.get("rule_rev"), "model_rev": man.get("model_rev"),
            "old_version": bool(ver and ver != VERSION), "changed": changed, "now": VERSION,
            "files": [f for f in SEVEN if (pk / f).exists()]}


def loop_view(name: str):
    from .. import loop3d as LP
    d = pdir(name)
    rs = LP.rounds(d)
    lay = _layer_state(name)
    from .. import orders as OR
    com_, off_ = OR.load_common(HOME), LP.common_off(d)
    learned = [r for r in com_.get("rules", []) if r.get("src") in ("comment", "lesson") and r.get("status") != "RETIRED"]
    now_ids = [x[0] for x in LP.common_drawing_rules(com_, LP.load_rules(d)["comments"], off_)]
    last_ids = set((rs[-1].get("common_ids") or []) if rs else [])
    out = {"common": {"version": com_.get("version"), "off": off_, "new_for_last": [i for i in now_ids if i not in last_ids] if rs else [],
                      "dropped_for_last": [i for i in last_ids if i not in now_ids] if rs else [],
                      "rules": [{"id": r["id"], "title": r.get("title") or "", "text": LP._rule_text(com_, r["id"]), "on": r["id"] not in off_,
                                 "by": r.get("by") or "", "at": r.get("at") or ""} for r in learned]},
           "rounds": rs, "comments": LP.load_rules(d)["comments"], "next": len(rs), "prompt": None,
           "layer": {"round": lay.get("round"), "at": lay.get("at"), "reset": bool(lay.get("reset")), "has": bool(lay.get("code"))}}
    if rs:
        try:
            pk = _loop_pkg(name, rs[-1])
            out["prompt"] = (pk / LP.PROMPT_NAME).read_text(encoding="utf-8")
        except Exception:                                  # noqa: BLE001
            pass
    return out


def loop_make(name: str, seven_only: bool = False):
    """one round: package (7종 + model + evidence) + 3D_BUILD_PROMPT + BASE_SUMMARY + PLOT_MARKUP + 제출 zip."""
    import csv as _csv
    import hashlib
    from .. import loop3d as LP, twin
    d = pdir(name)
    rs = LP.rounds(d)
    n = len(rs)
    r = export_twin(name)
    od = find_out(name, r["dir"])
    pk = od / r["package"]["dir"]
    prog(88, f"R{n} 프롬프트 · Base 요약 · PLOT 마크업")
    man = json.loads((pk / "00_manifest.json").read_text(encoding="utf-8"))
    meta_ = {k: man[k] for k in ("scope_rev", "rule_rev", "model_rev")}
    c2 = json.loads((pk / "02_input_model_contract.json").read_text(encoding="utf-8"))
    tfp = c2["coordinate_system"]["plot_transform"]
    tf = {"formula": tfp["formula"], "median_m": tfp["residual_median_m"], "max_m": tfp["residual_max_m"]}
    mj = next(pk.glob("model/*.json"))
    recs = json.loads(mj.read_text(encoding="utf-8"))["records"]
    files = meta(name).get("files", {})
    base = twin.parse_base(d / "input" / files["model3d"])
    rules = LP.load_rules(d)["comments"]
    s, res, lay = cable_result(name)
    v = s["values"]
    from .. import orders as OR
    draw = LP.draw_data(recs, name, n)                    # v13.10: the picture data (4 layers, representative supports)
    (pk / LP.DRAW_NAME).write_text(json.dumps(draw, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (pk / LP.PROMPT_NAME).write_text(LP.build_prompt(name, n, v, base, meta_, recs, tf, rules, "model/" + mj.name, OR.load_common(HOME), draw),
                                     encoding="utf-8")
    # base summary: quantities from the T-NORMAL run, margins from 05
    sc = list(_csv.DictReader(open(pk / "01_scope.csv", encoding="utf-8")))
    run = json.loads((pk / "evidence" / "run_T-NORMAL.json").read_text(encoding="utf-8"))["results"]
    marg = {x["scope_id"]: x["margin_value"] for x in _csv.DictReader(open(pk / "05_validation.csv", encoding="utf-8")) if x["case_id"] == "T-NORMAL"}
    items = [{"scope_id": x["scope_id"], "item_name": x["item_name"], "spec": x["spec"], "unit": x["unit"], "rule_id": x["rule_id"],
              "disposition": x["disposition"], "exclude": x["exclude_boundary"],
              "value": (run.get(x["scope_id"]) or {}).get("value") or 0, "margin": float(marg[x["scope_id"]]) if marg.get(x["scope_id"]) else None}
             for x in sc]
    corr = list(_csv.DictReader(open(pk / "evidence" / "correction_log.csv", encoding="utf-8")))
    names = {k: it["name"] for k, it in cable.ITEMS.items()}
    prev = rs[-1] if rs else None
    p11 = [r for r in _csv.reader(open(pk / "evidence" / "plot_vs_3d.csv", encoding="utf-8"))][1:] if (pk / "evidence" / "plot_vs_3d.csv").exists() else []
    (pk / "BASE_SUMMARY.md").write_text(LP.base_summary(name, n, meta_, items, v, cable.DEFAULTS, names, corr, man["sources"], prev, rules,
                                                        LP.zip_list(seven_only), p11), encoding="utf-8")
    # v13.9 P12: the Copilot conversation guide + an empty answer file (the round folder is new each time)
    (pk / LP.GUIDE_NAME).write_text(LP.copilot_guide(name, n, OR.load_common(HOME), p11, rules), encoding="utf-8")
    (pk / LP.ANSWERS_NAME).write_text(json.dumps(LP.answers_template(name, n), ensure_ascii=False, indent=1), encoding="utf-8")
    pl = plot_read(name)
    if pl:
        try:
            png = plot_png(name)                          # the plot cache picture is rebuilt when missing
            tr = cable.TR.build(res, lay, s, _plot_dec(name))
            LP.markup_png(png, pl["size"], res, tr, lay, v, _plot_dec(name), pk / "PLOT_MARKUP.png")
        except Exception as e:                             # noqa: BLE001 - the summary still goes out, without the picture
            (pk / "PLOT_MARKUP_오류.txt").write_text(str(e), encoding="utf-8")
    z = LP.make_zip(pk, n, seven_only)
    # v13.14 코파일럿 작업 키트: 작업본.html (Seed + 연결) + inst_layer.js (우리 그리기 코드) + inst_data.js + 시작하세요.md
    inst_full = json.loads((od / "STRUCTURED_MODEL_DATA_FULL.json").read_text(encoding="utf-8"))
    lay_ = _layer_state(name)                             # v13.19: 지난 답안 (the last accepted inst_layer.js) unless reset
    com_, off_ = OR.load_common(HOME), LP.common_off(d)
    cz = LP.make_kit(pk, n, d / "input" / files["model3d"], inst_full, rules, name,
                     lay_.get("code") if not lay_.get("reset") else None, lay_.get("round"), com_, off_)
    rd = {"round": n, "czip": cz.name, "common_ids": [x[0] for x in LP.common_drawing_rules(com_, rules, off_)], "common_ver": com_.get("version"), "layer_from": None if lay_.get("reset") or not lay_.get("code") else lay_.get("round"), "at": time.strftime("%Y-%m-%d %H:%M"), "set": od.name, "package": pk.name, "revs": meta_,
          "prompt_sha": hashlib.sha256((pk / LP.PROMPT_NAME).read_bytes()).hexdigest()[:16],
          "rules": [c["rule_id"] for c in rules if c["status"] == "APPLIED" and c.get("rule_id")],
          "applied_comments": [c["id"] for c in rules if c.get("round_applied") == n],
          "qty": {x["scope_id"]: x["value"] for x in items if x["disposition"] == "DIRECT"}, "ai3d": None, "zip": z.name,
          "validation": r["package"]["validation"]}
    rs.append(rd)
    LP.save_rounds(d, rs)
    # export_twin already published the set to LATEST before these files existed: refresh the package copy there
    lt = d / "output" / "LATEST" / "3D인계" / pk.name
    if lt.parent.exists():
        shutil.rmtree(lt, ignore_errors=True)
        shutil.copytree(pk, lt)
    return {**rd, "files": [od.name]}


def loop_kit_refresh(name: str, n: int):
    """v13.19 '최신 규칙으로 숙제 다시 만들기': same 판, same data and drawing code, only 시작하세요.md gets the rules as of now."""
    from .. import loop3d as LP, orders as OR
    d = pdir(name)
    rs = LP.rounds(d)
    rd = next((x for x in rs if x["round"] == n), None)
    if not rd or not rd.get("czip"):
        raise ValueError("이 판에는 코파일럿 숙제가 없습니다")
    if rd.get("ai3d"):
        raise ValueError(f"{n}판은 이미 코파일럿 답을 받았습니다 - 최신 규칙은 다음 판에 들어갑니다 ('{len(rs)}판 바로 만들기')")
    pk = _loop_pkg(name, rd)
    kd = pk / LP.KIT_DIR
    inst_full = json.loads((find_out(name, rd["set"]) / "STRUCTURED_MODEL_DATA_FULL.json").read_text(encoding="utf-8"))
    layer = (kd / LP.LAYER_NAME).read_text(encoding="utf-8") if rd.get("layer_from") is not None and (kd / LP.LAYER_NAME).exists() else None
    rules = LP.load_rules(d)["comments"]
    com_, off_ = OR.load_common(HOME), LP.common_off(d)
    cz = LP.make_kit(pk, n, d / "input" / meta(name)["files"]["model3d"], inst_full, rules, name, layer, rd.get("layer_from"), com_, off_)
    rd.update(czip=cz.name, common_ids=[x[0] for x in LP.common_drawing_rules(com_, rules, off_)], common_ver=com_.get("version"),
              kit_refreshed=time.strftime("%Y-%m-%d %H:%M"))
    LP.save_rounds(d, rs)
    return loop_view(name)


def _layer_state(name: str) -> dict:
    """v13.19 loop_layer.json: {round, code, at, reset} - the inst_layer.js the next 판 starts from."""
    f = pdir(name) / "loop_layer.json"
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except Exception:                                      # noqa: BLE001
        return {}


def _layer_save(name: str, st: dict):
    (pdir(name) / "loop_layer.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")


def loop_finalize(name: str, n: int):
    """완성 (v13.19, 회사 가이드 Rev.6 '1. 공통 파일명 및 구조' 그대로):
    output/ISSUED/3D제출_<n>판_<date>/T1-CI_scopeRevNN_ruleRevNN/
        00~06 (7종)
        model/     SUPPLEMENTED_MODEL = 회사 AI(코파일럿)가 그린 n판 최종 3D (06에 적힌 이름 그대로, 해시 · 크기 다시 적음)
                   STRUCTURED_MODEL_DATA = pid_io 계장 객체 DELTA (코파일럿은 inst_data.js를 그대로 그리므로 같은 객체)
        evidence/  실행 기록 · 보정 이력 · 자동 점검 · 공통 프로토콜 + BASE_SUMMARY · PLOT_MARKUP · 3D 검토기록 · 프롬프트 ·
                   pid_io 참고 모델(우리 그림) · 올릴 때 점검 결과
        checkpoint_T1-CI_*.json
    + 같은 구조의 zip, 그리고 tests/check_handoff.py 형식 검사 결과."""
    import hashlib
    import io as _io
    import zipfile
    from contextlib import redirect_stdout
    from .. import loop3d as LP
    d = pdir(name)
    rs = LP.rounds(d)
    rd = next((x for x in rs if x["round"] == n), None)
    if not rd:
        raise ValueError("판이 없습니다")
    if not rd.get("ai3d"):
        raise ValueError(f"{n}판에 회사 AI 3D가 없습니다 - 먼저 올리세요")
    pk = _loop_pkg(name, rd)
    od = d / "output" / "ISSUED" / f"3D제출_{n}판_{time.strftime('%Y%m%d_%H%M')}"
    out = od / pk.name                                     # T1-CI_scopeRevNN_ruleRevNN
    (out / "model").mkdir(parents=True, exist_ok=True)
    for f in SEVEN[:-1]:
        shutil.copy2(pk / f, out / f)
    for f in pk.glob("checkpoint_*.json"):
        shutil.copy2(f, out / f.name)
    shutil.copytree(pk / "evidence", out / "evidence", dirs_exist_ok=True)
    ev = out / "evidence"
    for f in ("BASE_SUMMARY.md", "PLOT_MARKUP.png", LP.PROMPT_NAME):
        if (pk / f).exists():
            shutil.copy2(pk / f, ev / f)
    (ev / "3D_검토기록.html").write_text(LP.review_log_html(name, rs, LP.load_rules(d)["comments"], d, n), encoding="utf-8")
    # v13.19 프로토콜 세트 = 완성하는 순간 기준: 항상(COMMON_PROTOCOL 최신) + 이번만(PROJECT_RULES) + 최종 그리기 코드(답안)
    try:
        from .. import orders as OR
        OR.load_common(HOME)
        for fn_, to_ in (("common_protocol.json", "COMMON_PROTOCOL.json"), ("공통프로토콜.md", "COMMON_PROTOCOL.md")):
            shutil.copy2(OR.proto_dir(HOME) / fn_, ev / to_)
    except Exception:                                      # noqa: BLE001 - the 판 copy stays
        pass
    pr_md, pr_js = LP.project_rules(LP.load_rules(d)["comments"], name)
    (ev / "PROJECT_RULES.md").write_text(pr_md, encoding="utf-8")
    (ev / "PROJECT_RULES.json").write_text(json.dumps(pr_js, ensure_ascii=False, indent=1), encoding="utf-8")
    kd_ = pk / LP.KIT_DIR
    if (kd_ / LP.ACCEPTED_LAYER).exists():
        shutil.copy2(kd_ / LP.ACCEPTED_LAYER, ev / f"{LP.LAYER_NAME}")          # 최종 3D를 그린 코드 (답안)
    if (kd_ / LP.START_NAME).exists():
        shutil.copy2(kd_ / LP.START_NAME, ev / f"코파일럿_{LP.START_NAME}")     # 그 판에 준 숙제 (규칙 목록)
    h6 = json.loads((pk / "06_model_handoff.json").read_text(encoding="utf-8"))
    m0 = json.loads((pk / "00_manifest.json").read_text(encoding="utf-8"))
    final = pk / "model" / rd["ai3d"]
    sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    # 가이드 '06 artifacts': model/<PROFILE>_Seed03_R<model_rev>.html + .json, 파일명을 장식하거나 임의 수정하지 않음
    mname = f"model/{LP.PROFILE}_Seed03_R{m0['model_rev']}.html"
    arts = []
    for a in h6.get("artifacts") or []:
        p_ = a["path"]
        if p_.endswith("_AI.html"):                        # the AI file itself: goes in below under the standard name
            continue
        if p_.endswith(".html") and (pk / p_).exists():    # pid_io's own drawing: evidence, not the model
            shutil.copy2(pk / p_, ev / f"pid_io_참고모델_{Path(p_).name}")
            continue
        if (pk / p_).exists():
            shutil.copy2(pk / p_, out / p_)
            arts.append({k: v for k, v in a.items() if k != "note"} | ({"note": a["note"]} if a.get("note") else {}))
    shutil.copy2(final, out / mname)
    arts.insert(0, {"path": mname, "kind": "SUPPLEMENTED_MODEL", "note": f"회사 AI(Copilot) {n}판 최종 3D (올린 파일 {rd['ai3d']})"})
    for a in arts:
        a["sha256"], a["size_bytes"] = sha(out / a["path"]), (out / a["path"]).stat().st_size
    h6["artifacts"] = arts
    chk = rd.get("check") or []
    (ev / "final_model_upload_checks.json").write_text(json.dumps({"round": n, "file": rd["ai3d"], "checks": chk}, ensure_ascii=False, indent=1),
                                                       encoding="utf-8")
    h6["rationale"] = (h6.get("rationale", "") + f" SUPPLEMENTED_MODEL = 회사 AI(Copilot)가 pid_io 계장 데이터(inst_data.js)와 그리기 코드(inst_layer.js)로 "
                       f"기준 Seed 위에 그린 {n}판 최종 3D (원본 파일 {rd['ai3d']}). STRUCTURED_MODEL_DATA는 같은 계장 객체의 DELTA. "
                       f"pid_io가 그린 참고 모델은 evidence/pid_io_참고모델_*.html.")
    ok_txt = ", ".join(("✓ " if c.get("ok") else "✗ ") + str(c.get("what", "")) for c in chk) or "올릴 때 점검 기록 없음"
    for c in h6.get("checks") or []:
        c["evidence"] = (c.get("evidence") or "") + f" · 최종 3D({n}판) 올릴 때 점검: {ok_txt} (evidence/final_model_upload_checks.json)"
    (out / "06_model_handoff.json").write_text(json.dumps(h6, ensure_ascii=False, indent=1), encoding="utf-8")
    import importlib.util as _iu                            # 형식 검사 (가이드 Developer_Validation과 같은 항목의 우리 검사기)
    buf, fails = _io.StringIO(), None
    try:
        spec = _iu.spec_from_file_location("check_handoff", Path(__file__).resolve().parents[2] / "tests" / "check_handoff.py")
        ch = _iu.module_from_spec(spec)
        spec.loader.exec_module(ch)
        with redirect_stdout(buf):
            ch.main(out)
        fails = list(ch.F)
    except SystemExit:
        pass
    except Exception as e:                                 # noqa: BLE001 - the package still goes out
        fails = [f"검사 실행 실패: {e}"]
    for x in rs:
        x.pop("final", None)
    rd["final"] = {"at": time.strftime("%Y-%m-%d %H:%M"), "dir": str(od.relative_to(d)), "package": out.name,
                   "html": f"{out.name}/" + next(a["path"] for a in h6["artifacts"] if a["kind"] == "SUPPLEMENTED_MODEL"),
                   "check_fail": fails, "check_text": buf.getvalue()[-2000:]}
    z = od / f"{name}_3D제출_{n}판.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(out.rglob("*")):
            if f.is_file():
                zf.write(f, str(f.relative_to(od)))
    rd["final"]["zip"] = str(z.relative_to(d))
    LP.save_rounds(d, rs)
    return loop_view(name)


def loop_attach_ai(name: str, n: int, fname: str, data: bytes):
    from .. import loop3d as LP
    d = pdir(name)
    rs = LP.rounds(d)
    rd = next((x for x in rs if x["round"] == n), None)
    if not rd:
        raise ValueError(f"R{n}이 없습니다")
    if b"<html" not in data[:5000].lower() and b"<!doctype" not in data[:200].lower():
        raise ValueError("HTML 파일이 아닙니다")
    (d / "input" / "ai3d").mkdir(parents=True, exist_ok=True)
    src = d / "input" / "ai3d" / f"R{n}_{re.sub(r'[^0-9A-Za-z가-힣._-]+', '_', fname)}"
    src.write_bytes(data)
    pk = _loop_pkg(name, rd)
    info = LP.attach_ai_model(pk, n, src)
    (pk / rd["zip"]).unlink(missing_ok=True)
    LP.make_zip(pk, n, "_7종" in rd["zip"])
    rd["ai3d"] = info["file"]
    rd["reviewed"] = False
    LP.save_rounds(d, rs)
    return loop_view(name)


def plot_vs_3d(name: str, s: dict) -> list:
    """protocol P11: where the plot plan and the 3D model differ, with the program's verdict. Criteria from the protocol."""
    from .. import twin
    P = proto_params()
    tol, det, same = float(P["P11.pos_tol_m"]), float(P["P11.detour_pct"]), float(P["P11.same_rack_pct"]) / 100
    files = meta(name).get("files", {})
    pl = plot_read(name)
    if not files.get("model3d") or not pl:
        return []
    v = s["values"]
    base = twin.parse_base(pdir(name) / "input" / files["model3d"])
    ours = [{"id": f"RACK-{i + 1:02d}", "rect_pt": r[:4], "axis": "x" if (r[4] if len(r) > 4 else "H") == "H" else "y"}
            for i, r in enumerate(pl.get("racks") or [])]
    tf = twin.fit(pl, ours, base)
    rows = []
    add = lambda kind, item, a, b, imp, verdict, action: rows.append([kind, item, a, b, imp, verdict, action, "P11"])
    # (1) heights
    allm = model_racks(name, {**v, "rack_refs": "사용", "rack_refs_off": ""}) or {}
    used = {r[4] for r in (model_racks(name, v) or {}).get("rects", [])} if v.get("rack_src") != "PLOT 인식" else set()
    for rid, el in (allm.get("cable_el") or {}).items():
        add("높이", f"랙 {rid}", "PLOT에 높이 없음", f"케이블 단 EL {el} m", "", "INFO", "3D 값 사용" if rid in used else "이 랙은 경로에 안 씀")
    # (2) equipment positions after the fit
    # v13.9 P11 rev 2: measured at the PLOT outline centre (twin.outline), never HOLD - the drawing follows 3D, quantities Base
    eq = tf.get("equipment") or []
    ok = [e for e in eq if e["d"] <= tol]
    if ok:
        nb = sum(1 for e in ok if e.get("basis") == "글자")
        add("장비 위치", f"{len(ok)}개", "PLOT 도형 중심" + (f" (글자 위치 {nb}개)" if nb else ""), f"차이 ≤ {tol:g} m", "", "INFO",
            "그림은 3D 위치, 물량은 Base")
    for e in eq:
        if e["d"] > tol:
            add("장비 위치", e["tag"], "PLOT " + ("도형 중심" if e.get("basis") == "도형" else "글자 위치 (도형 못 찾음)"),
                f"3D와 {e['d']} m 차이 (ΔX {e['dx']}, ΔZ {e['dz']})", "", "INFO 큰 차이", "그림은 3D 위치, 물량은 Base (묻지 않음)")
    # (3) racks: same / PLOT only / 3D only
    rects = allm.get("rects") or []
    ov = lambda r, q: max(0, min(r[2], q[2]) - max(r[0], q[0])) * max(0, min(r[3], q[3]) - max(r[1], q[1]))
    area = lambda r: max(1e-6, (r[2] - r[0]) * (r[3] - r[1]))
    pr = [r for r in (pl.get("racks") or [])]
    same_n = {}
    for i, r in enumerate(pr):
        best = max(rects, key=lambda q: ov(r, q), default=None)
        if best is not None and ov(r, best) / area(r) >= same:
            same_n[best[4]] = same_n.get(best[4], 0) + 1
        else:
            add("랙", f"PLOT 랙 {i + 1}", f"{[round(x) for x in r[:4]]} pt", "3D에 없음", "", "INFO", "Base(PLOT) 랙 유지, 배관팀에 알림")
    for rid, n in same_n.items():
        add("랙", f"3D 랙 {rid}", f"PLOT 랙 조각 {n}개", "같은 랙", "", "INFO", "하나의 랙으로, 형상은 3D")
    refs = {k: r for k, r in base["racks"].items() if r.get("ref")}
    if v.get("rack_src") in ("둘 다", "3D 모델 랙"):
        c0 = sum(c["length"] for c in cable_result(name)[1]["cables"])
        offs = {x.strip() for x in str(v.get("rack_refs_off") or "").split(",") if x.strip()}
        for rid, r in refs.items():
            if rid in same_n:                               # the plot shows it too: it is the same rack, not 3D-only
                continue
            on = (v.get("rack_refs") == "사용" or (v.get("rack_refs") == "서브 랙만" and r.get("kind") == "sub")) and rid not in offs
            alt = sorted(offs - {rid}) if not on else sorted(offs | {rid})
            c1 = sum(c["length"] for c in cable_result(name, {"rack_refs": "사용" if not on else v.get("rack_refs"),
                                                             "rack_refs_off": ",".join(alt)})[1]["cables"])
            with_, without = (c0, c1) if on else (c1, c0)
            dp = round(100 * (with_ - without) / max(1, without), 2)
            imp = f"넣으면 케이블 {with_ - without:+,.0f} m ({dp:+g}%)"
            if on:
                add("3D에만 있는 구조물", f"{rid} {r['name'][:40]}", "PLOT에 없음", f"EL {r['cable_el']} m", imp,
                    "INFO 큰 차이" if dp > det else "INFO", "그림은 3D대로, 케이블이 지나감 (Base 설정 · 사람 결정)")
            else:
                add("3D에만 있는 구조물", f"{rid} {r['name'][:40]}", "PLOT에 없음", f"EL {r['cable_el']} m", imp,
                    "INFO 큰 차이" if abs(dp) > det else "INFO", "그림은 3D대로, 케이블은 안 지나감 (Base 설정 · 사람 결정)")
    return rows


def vplan_view(name: str):
    """cases + the scope list to write expected values against (IDs, names, units - never the computed quantities)."""
    from collections import Counter
    from .. import handoff as HO
    c = computed(name)
    if not c:
        raise ValueError("먼저 추출을 실행해 주세요")
    s, res, lay = cable_result(name)
    dd = _plot_dec(name)
    tr = cable.TR.build(res, lay, s, dd)
    sp = cable.SP.build(tr, s["values"], lay.m_per_pt if lay else None, dd, _obstacles(lay))
    items = [{k: x[k] for k in ("scope_id", "item_name", "spec", "unit", "rule_id")} for x in HO.scope_items(c[4], res, tr, sp, s["values"])
             if x["disposition"] == "DIRECT"]
    last = None
    od = pdir(name) / "output"
    pk = sorted(od.glob("**/3D인계_*/T1-CI_*/00_manifest.json"), key=lambda p: p.stat().st_mtime)
    if pk:
        mf = json.loads(pk[-1].read_text(encoding="utf-8"))
        import csv as _csv
        v5 = list(_csv.DictReader(open(pk[-1].parent / "05_validation.csv", encoding="utf-8")))
        h6 = json.loads((pk[-1].parent / "06_model_handoff.json").read_text(encoding="utf-8"))
        last = {"set": pk[-1].parent.parent.name, "dir": pk[-1].parent.name, "status": mf["status"],
                "rev": f"scope {mf['scope_rev']} · rule {mf['rule_rev']} · model {mf['model_rev']}",
                "verdict": dict(Counter(r["verdict"] for r in v5)), "gates": [[g["gate_id"], g["status"]] for g in mf["gate_results"]],
                "checks": [[c_["check_id"], c_["evidence"][:90]] for c_ in h6["checks"]],
                "issues": [[i["issue_id"], i["reason"]] for i in mf["issues"] if i["status"] == "OPEN"],
                "fails": [r for r in v5 if r["verdict"] == "FAIL"][:30]}
    return {"plan": HO.load_plan(pdir(name)), "scope": items, "last": last}


def _handoff_ctx(name, version, base, base_path, model_file, inst, tf, s, c, res, tr, sp, lay, dd, am, ob, srcs, val, chk, od, d3_args):
    """everything handoff.write_package needs: inputs, a case runner (independent execution), a reproducer, corrections."""
    import copy as _cp
    from .. import basis, threed, twin, handoff as HO
    data, syms, notes, con, rows, log = c
    plot_rules = HO.PLOT_RULES

    def run_case(case):
        s2 = _cp.deepcopy(s)
        s2["values"].update(case.get("overrides") or {})
        r2, t2, p2 = basis.chain(rows, s2, am, lay, dd, ob)
        q = HO.quantities(rows, r2, t2, p2, s2["values"])
        items = {x["scope_id"]: x for x in HO.scope_items(rows, r2, t2, p2, s2["values"])}
        st = {}
        plot_gone = s2["values"].get("plot_use") != "사용" or not (r2.get("summary") or {}).get("by_plot")
        for sid in q:
            rid = (items.get(sid) or {}).get("rule_id", "")
            st[sid] = "HOLD" if (plot_gone and rid.startswith(plot_rules)) else "VALUE"
        return q, st, {"cables": len(r2["cables"]), "jbs": len(r2["jbs"]), "by_plot": (r2.get("summary") or {}).get("by_plot"), "plot_gone": plot_gone,
                       "note": "PLOT 좌표가 없어 길이·배치 물량은 가정값 → HOLD" if plot_gone else ""}

    def reproduce():
        s3, r3, l3 = cable_result(name)
        t3 = cable.TR.build(r3, l3, s3, _plot_dec(name))
        p3 = cable.SP.build(t3, s3["values"], l3.m_per_pt if l3 else None, _plot_dec(name), _obstacles(l3))
        d3 = threed.build(name, r3, l3, t3, p3, s3, d3_args[1])
        idx = {r.tag: r for r in rows if r.kind == "instrument"}
        for x in d3["instruments"]:
            r = idx.get(x["tag"])
            if r:
                x["index"] = {"Instrument Type": r.desc, "Service": getattr(r, "service", ""), "System": r.system, "I/O Type": r.io,
                              "P&ID No": r.dwg, "Equipment No": getattr(r, "equip", ""), "Status": r.status, "산출구분": r.origin}
        jbi = {j["no"]: j for j in r3["jbs"]}
        for j in d3["jbs"]:
            jj = jbi.get(j["no"]) or {}
            j["extra"] = {"멀티": jj.get("multi", ""), "멀티 크기": jj.get("multi_size", ""), "스페어": jj.get("spare", ""),
                          "단자": jj.get("terminals", ""), "태그": ", ".join(jj.get("tags") or [])[:300]}
        i3 = twin.to_model(d3, tf, base, s3["values"], proto_params())
        if inst.get("moves"):
            files = meta(name).get("files", {})
            twin.avoid(i3, twin.load_other(pdir(name) / "input" / files["other3d"]), base, s3["values"])
        return i3

    io_of = lambda rr: dict(Counter(r.io for r in rr if r.kind != "function"))
    from collections import Counter
    rows0, _ = compute(syms, notes, con, overrides=None)
    corr = HO.corrections(syms, overrides(name), ait.load(pdir(name) / "ai_suggestions.json", []), dec.load(pdir(name)), dd,
                          ait.load(pdir(name) / "decision_log.json", []), io_of(rows0), io_of(rows))
    bt = Path(base_path).read_text(encoding="utf-8")
    mods = [{"object_id": "SEED-CODE:title", "before": "<title>", "after": "<title>[계장 보강] ", "why": "보강본 표시"}]
    f_ = "(!state.section || h.point.y <= state.sectionH)"
    if f_ in bt:
        mods.insert(0, {"object_id": "SEED-CODE:raycast-filter", "before": f_,
                        "after": f_ + " && (!window.__pidClip || window.__pidClip(h.point))",
                        "why": "수직 단면(Section view)에서 잘려 안 보이는 쪽 객체는 클릭되지 않게"})
    d = pdir(name)
    latest_basis = sorted((d / "output").glob("**/산출근거_*.xlsx"), key=lambda p: p.stat().st_mtime)
    ev = [od / n for n in ("3D_REVIEW_PRECHECK.csv", "3D_REVIEW_PRECHECK.json", "3D_REVIEW_PROMPT.md", "3D_REVIEW_ANSWER_SCHEMA.json",
                           "COMMON_PROTOCOL.json", "COMMON_PROTOCOL.md", "clash_moves.json", "RULE_PROTOCOL.json")]
    ev += [d / "decision_log.json", d / "cable.json", d / "concept_values.json", d / "validation_plan.json", d / "plot_decisions.json"]
    ev += latest_basis[-1:]
    decisions_ = [{"decision": f"{x.get('what')}: {x.get('before')} → {x.get('after')}", "ref": f"decision_log.json {x.get('at')}",
                   "approved": x.get("approved")} for x in ait.load(d / "decision_log.json", [])]
    decisions_ += [{"decision": "중복 설정 합침 (C03·C04·H06 → STEP 6)", "ref": "인수인계 0-1c", "approved": "사용자 2026-11-27"},
                   {"decision": "패키지 멀티 중간 묶음 안 함", "ref": "인수인계 0-1c", "approved": "사용자 2026-11-27"}]
    try:
        p11 = plot_vs_3d(name, s)
    except Exception as e:                                 # noqa: BLE001 - the package still goes out
        p11 = [["오류", str(e)[:200], "", "", "", "HOLD", "plot_vs_3d 확인", "P11"]]
    return {"plot_vs_3d": p11, "project": name, "version": version, "pdir": d, "base": base, "base_path": base_path, "model_file": model_file, "inst": inst,
            "tf": tf, "s": s, "rows": rows, "res": res, "tr": tr, "sp": sp, "sources": srcs, "audit": val, "check_summary": chk,
            "run_case": run_case, "reproduce": reproduce, "corrections": corr, "seed_modifications": mods,
            "concept_items": {k: {"name": v.get("name"), "value": v.get("value")} for k, v in con.items.items()},
            "evidence_files": ev, "decisions": decisions_}


def export_twin(name: str):
    """supplemented model + standard 7 files + STRUCTURED_MODEL_DATA into output/3D인계_<stamp>/."""
    from .. import twin, basis, threed
    files = meta(name).get("files", {})
    if not files.get("model3d"):
        raise ValueError("배관 3D 모델(HTML)을 먼저 올려 주세요")
    c = computed(name)
    data, syms, notes, con, rows, log = c
    s, res, lay = cable_result(name)
    dd, am, ob = _plot_dec(name), _area_map(name), _obstacles(lay)
    tr = cable.TR.build(res, lay, s, dd)
    sp = cable.SP.build(tr, s["values"], lay.m_per_pt if lay else None, dd, ob)
    d3 = threed.build(name, res, lay, tr, sp, s, plot_read(name))
    # index fields on instruments / JB extras for the 3D popup
    idx = {r.tag: r for r in rows if r.kind == "instrument"}
    for x in d3["instruments"]:
        r = idx.get(x["tag"])
        if r:
            x["index"] = {"Instrument Type": r.desc, "Service": getattr(r, "service", ""), "System": r.system, "I/O Type": r.io,
                          "P&ID No": r.dwg, "Equipment No": getattr(r, "equip", ""), "Status": r.status, "산출구분": r.origin}
    jbi = {j["no"]: j for j in res["jbs"]}
    for j in d3["jbs"]:
        jj = jbi.get(j["no"]) or {}
        j["extra"] = {"멀티": jj.get("multi", ""), "멀티 크기": jj.get("multi_size", ""), "스페어": jj.get("spare", ""),
                      "단자": jj.get("terminals", ""), "태그": ", ".join(jj.get("tags") or [])[:300]}
    prog(20, "3D 모델 읽기 · 좌표 맞추기")
    base_path = pdir(name) / "input" / files["model3d"]
    base = twin.parse_base(base_path)
    tf = twin.fit(plot_read(name) or {}, d3["racks"], base)
    inst = twin.to_model(d3, tf, base, s["values"], proto_params())
    inst.update(version=VERSION, project=name)
    moves, other = [], None
    if files.get("other3d") and (pdir(name) / "input" / files["other3d"]).exists():
        other = twin.load_other(pdir(name) / "input" / files["other3d"])
        moves = twin.avoid(inst, other, base, s["values"])
    inst["moves"] = moves
    inst["other"] = {"discipline": other["discipline"], "file": other["file"], "objects": len(other["boxes"])} if other else None
    stamp = time.strftime("%Y%m%d_%H%M")
    od = _hist(name, "twin", "", stamp)
    od.mkdir(parents=True, exist_ok=True)
    model_file = od / f"{Path(files['model3d']).stem}_계장보강.html"
    prog(45, "모델에 계장 레이어 넣기")
    model_file.write_text(twin.build_html(base_path, inst), encoding="utf-8")
    data_file = od / "STRUCTURED_MODEL_DATA_FULL.json"
    data_file.write_text(json.dumps(inst, ensure_ascii=False), encoding="utf-8")
    # validation: audit invariants (NORMAL) + recorded changed / missing cases
    base_m = basis.metrics(rows, res, tr, sp, con)
    imap = cable.index_map(res, tr, sp)
    val = [["T-NORMAL", a["점검"], "OK (불변 조건)", a["결과"], "PASS" if a["결과"] == "OK" else ("HOLD" if a["결과"] == "주의" else "FAIL"),
            "pid_io audit", a["내용"][:200]] for a in basis.audit(rows, res, tr, sp, s, imap)]
    val.append(["T-NORMAL", "좌표 맞춤 잔차 (장비 기준 중앙값 / 최대)", "≤ 5 m / ≤ 15 m (개념 모델)", f"{tf['median_m']} / {tf['max_m']} m",
                "PASS" if tf["median_m"] <= 5 and tf["max_m"] <= 15 else "HOLD", "pid_io twin.fit", tf["formula"]])
    left = [m_ for m_ in moves if m_["action"].startswith("충돌")]
    val.append(["T-NORMAL", "다른 공종과 충돌 (계장이 비킴)", "남은 충돌 0",
                (f"{other['discipline']} {len(other['boxes'])}개와 비교: 회피 {len(moves) - len(left)} · 남음 {len(left)}" if other else "다른 공종 파일 없음"),
                ("PASS" if not left else "HOLD") if other else "NOT_APPLICABLE", "pid_io twin.avoid",
                "; ".join(f"{m_['tray']} {m_['action']}" for m_ in moves[:20])])
    from .. import review3d
    prog(65, "3D 사전 점검")
    rv = review3d.write_packet(od, name, inst, base, s["values"], model_file.name, data_file.name)
    sm = rv["summary"]
    val.append(["T-NORMAL", "3D 사전 점검 (장비 관통·랙 밖·떠 있는 트레이·겹침·JB 위치·남은 충돌)", "HOLD 0",
                f"HOLD {sm['hold']} · 전체 {sm['total']} (" + ", ".join(f"{k} {v_['n']}" for k, v_ in sm["by_rule"].items() if v_["n"]) + ")",
                "PASS" if not sm["hold"] else "HOLD", "pid_io review3d", "3D_REVIEW_PRECHECK.csv · 회사 AI 리뷰: 3D_REVIEW_PROMPT.md"])
    ait.save(pdir(name) / "review3d_last.json", {"dir": od.name, "issues": rv["issues"], "summary": sm})
    import copy as _cp
    for cid, key, val_ in (("T-CHANGED-JB60", "jb_sizes", "60"), ("T-CHANGED-AG", "trunk_off", "AG 서포트"), ("T-CHANGED-SPARE30", "jb_spare", 0.3),
                           ("T-MISSING-PLOT", "plot_use", "가정 길이만")):
        s2 = _cp.deepcopy(s)
        s2["values"][key] = val_
        m2 = basis.metrics(rows, *basis.chain(rows, s2, am, lay, dd, ob), con)
        val.append([cid, f"{key} = {val_}", "기대값 미잠금 (기록)", basis.words(base_m, m2) or "변화 없음", "RECORDED", "pid_io", "05 기대값은 담당자가 사전 잠금"])
    chk = f"pid_io audit NG {sum(1 for r in val if r[4] == 'FAIL')} · HOLD {sum(1 for r in val if r[4] == 'HOLD')}"
    srcs = {k: files.get(k) for k in ("pdf", "plot", "plotref", "template", "ref")}
    from .. import protocol
    (od / "RULE_PROTOCOL.json").write_text(json.dumps(protocol.build(con, s["values"]), ensure_ascii=False, indent=1, default=str),
                                           encoding="utf-8")
    try:
        take_snapshot(name, "3D 인계 " + od.name)
    except Exception:                                      # noqa: BLE001
        pass
    (od / "clash_moves.json").write_text(json.dumps({"other": inst["other"], "moves": moves}, ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        from .. import orders as OR
        OR.load_common(HOME)
        for fn in ("common_protocol.json", "공통프로토콜.md"):
            shutil.copy2(OR.proto_dir(HOME) / fn, od / ("COMMON_PROTOCOL.json" if fn.endswith(".json") else "COMMON_PROTOCOL.md"))
    except Exception:                                      # noqa: BLE001
        pass
    # v13.5 company standard package (AI3D-HANDOFF-1.1, 회사 가이드 Rev.6 T1-CI) inside the set folder
    prog(80, "회사 규격 패키지 (7종 · 모델 · 근거 · 독립 검증 실행)")
    from .. import handoff as HO
    pkg = HO.write_package(od, _handoff_ctx(name, VERSION, base, base_path, model_file, inst, tf, s, c, res, tr, sp, lay, dd, am, ob,
                                            srcs, val, chk, od, d3_args=(name, plot_read(name))))
    _finish(name, "twin", od)
    return {"files": [od.name], "dir": od.name, "counts": inst["counts"], "moves": len(moves), "review": sm, "package": pkg,
            "left": len(left), "fit": {k: tf[k] for k in ("median_m", "max_m", "anchors", "rack_anchors")}}


# ------------------------------------------------------------------ v13.2 결정 보호 + 3D 반영 관문
GATE_3D = {"rack_src": "둘 다", "rack_el_src": "3D 모델 케이블 단", "slot_3d_eq": "사용 (3D 모델 있을 때)"}
GATE_WHY = {"rack_src": "같은 랙은 하나로(형상은 3D), PLOT에만 있는 랙은 그대로, 3D에만 있는 랙은 추가 (프로토콜 P11, 사람이 그린 랙도 그대로)",
            "rack_el_src": "랙 위 트레이 EL = 3D 모델 케이블 단 EL",
            "slot_3d_eq": "3D 모델 장비 상자 안 자리에는 JB를 두지 않음 (자동 배치만, 사람이 옮긴 JB는 그대로)"}


def gate_propose(name: str, settings: dict | None = None, label: str = "3D 반영", source: str = "3D 팩트"):
    """preview a change without saving: numbers, JB moves, PLOT picture, touched person decisions."""
    from .. import basis, gate
    c = computed(name)
    if not c:
        raise ValueError("먼저 추출을 실행해 주세요")
    rows, con = c[4], c[3]
    cur = cable.load(pdir(name))["values"]
    if settings is None:
        if not meta(name).get("files", {}).get("model3d"):
            raise ValueError("배관 3D 모델(HTML)을 먼저 올려 주세요 (STEP 10)")
        settings = {k: v for k, v in GATE_3D.items() if cur.get(k) != v}
    settings = {k: v for k, v in settings.items() if cur.get(k) != v}
    if not settings:
        raise ValueError("바꿀 것이 없습니다 (이미 반영됨)")
    for k, v in settings.items():
        cable.set_value({"values": dict(cur)}, k, v)              # validates option names
    dd = _plot_dec(name)
    am = _area_map(name)
    s0, res0, lay0 = cable_result(name)
    s1, res1, lay1 = cable_result(name, settings)
    tr0, tr1 = cable.TR.build(res0, lay0, s0, dd), cable.TR.build(res1, lay1, s1, dd)
    sp0 = cable.SP.build(tr0, s0["values"], lay0.m_per_pt if lay0 else None, dd, _obstacles(lay0))
    sp1 = cable.SP.build(tr1, s1["values"], lay1.m_per_pt if lay1 else None, dd, _obstacles(lay1))
    m0, m1 = basis.metrics(rows, res0, tr0, sp0, con), basis.metrics(rows, res1, tr1, sp1, con)
    keys = [k for k in basis.NUM_KEYS if m0.get(k) != m1.get(k)]
    pid = time.strftime("%Y%m%d_%H%M%S")
    png = None
    if lay0 is not None and meta(name).get("files", {}).get("plot"):
        try:
            png = gate.preview_png(plot_png(name), plot_read(name)["size"], pdir(name) / "proposals" / f"{pid}.png",
                                   (lay0, res0), (lay1, res1)).name
        except Exception:                                  # noqa: BLE001 - picture is a help, not required
            png = None
    prop = {"id": pid, "label": label, "source": source, "at": time.strftime("%Y-%m-%d %H:%M"),
            "settings": [{"key": k, "name": cable.ITEMS[k]["name"], "from": cur.get(k), "to": v, "why": GATE_WHY.get(k, "")}
                         for k, v in settings.items()],
            "numbers": [{"key": k, "from": m0.get(k), "to": m1.get(k)} for k in keys], "words": basis.words(m0, m1),
            "jb": gate.jb_changes(res0, res1, lay1.m_per_pt if lay1 else None),
            "affected": gate.affected(dd, res1, lay1, tr1), "kept": gate.person_decisions(dd),
            "png": png, "priority": gate.PRIORITY}
    (pdir(name) / "proposals").mkdir(exist_ok=True)
    ait.save(pdir(name) / "proposals" / f"{pid}.json", prop)
    ait.save(pdir(name) / "proposal_pending.json", prop)
    return prop


def gate_view(name: str):
    d = pdir(name)
    return {"pending": ait.load(d / "proposal_pending.json", None), "log": ait.load(d / "decision_log.json", [])[-30:],
            "kept": __import__("pid_io.gate", fromlist=["x"]).person_decisions(_plot_dec(name))}


def gate_apply(name: str, pid: str, settings_ok: list | None = None, choices: dict | None = None):
    """approve: chosen settings are saved; touched person decisions follow the person's choice (default keep)."""
    from .. import gate
    d = pdir(name)
    prop = ait.load(d / "proposal_pending.json", None)
    if not prop or prop["id"] != pid:
        raise ValueError("승인할 제안이 없습니다 (다시 '3D 반영 제안 보기')")
    ok = set(settings_ok if settings_ok is not None else [x["key"] for x in prop["settings"]])
    s = cable.load(d)
    entries = []
    for x in prop["settings"]:
        if x["key"] in ok:
            cable.set_value(s, x["key"], x["to"])
            entries.append({"source": prop["source"], "what": f"설정 {x['name']}", "before": x["from"], "after": x["to"], "approved": "사람 승인"})
        else:
            entries.append({"source": prop["source"], "what": f"설정 {x['name']}", "before": x["from"], "after": x["from"], "approved": "사람 거절 (유지)"})
    cable.save(d, s)
    dd = _plot_dec(name)
    for a in prop["affected"]:
        ch = (choices or {}).get(f"{a['kind']}:{a['key']}", "keep")
        if ch == "follow":
            gate.drop_decision(dd, a["kind"], a["key"])
        entries.append({"source": prop["source"], "what": f"{a['label']} {a['key']}", "before": a["problem"],
                        "after": "3D 따름 (사람 결정 지움)" if ch == "follow" else "사람 결정 유지", "approved": "사람 선택"})
    (d / "plot_decisions.json").write_text(json.dumps(dd, ensure_ascii=False, indent=1), encoding="utf-8")
    gate.log(d, entries)
    prop["result"] = {"settings_ok": sorted(ok), "choices": choices or {}}
    ait.save(d / "proposals" / f"{pid}.json", prop)
    (d / "proposal_pending.json").unlink(missing_ok=True)
    try:
        take_snapshot(name, f"승인: {prop['label']}")
    except Exception:                                      # noqa: BLE001
        pass
    return {"ok": True, "applied": sorted(ok), "log": len(entries)}


def gate_cancel(name: str):
    (pdir(name) / "proposal_pending.json").unlink(missing_ok=True)
    return {"ok": True}


# ------------------------------------------------------------------ v13.2 주문 → 다음 파일 + 공통 프로토콜 학습
def _order_ids(name: str):
    s, res, lay = cable_result(name)
    tr = cable.TR.build(res, lay, s, _plot_dec(name))
    eq = set()
    try:
        mr = model_racks(name)
        eq |= {e[4] for e in (mr or {}).get("eq") or []}
    except Exception:                                      # noqa: BLE001
        mr = None
    if lay is not None:
        eq |= set((lay.plot.get("equipment") or {}).keys())
    return {"jbs": [j["no"] for j in res["jbs"]], "equipment": sorted(eq), "segs": [str(sg["id"]) for sg in tr["segments"]]}, res, lay, mr


def _near_slot(res, lay, mr, near: str):
    geo = res.get("geo") or {}
    slots = geo.get("slots") or []
    if any(x[0] == near for x in slots):
        return near
    box = next((e for e in ((mr or {}).get("eq") or []) if e[4] == near), None)
    if box:
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    else:
        pts = ((lay.plot.get("equipment") or {}).get(near) if lay is not None else None) or []
        if not pts:
            raise ValueError(f"{near} 위치를 찾지 못했습니다")
        cx, cy = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
        box = None
    free = [x for x in slots if not (box and box[0] <= x[1] <= box[2] and box[1] <= x[2] <= box[3])]
    if not free:
        raise ValueError("빈 JB 자리가 없습니다")
    return min(free, key=lambda x: (x[1] - cx) ** 2 + (x[2] - cy) ** 2)[0]


def _metrics_now(name: str):
    from .. import basis
    c = computed(name)
    s, res, lay = cable_result(name)
    dd = _plot_dec(name)
    tr = cable.TR.build(res, lay, s, dd)
    sp = cable.SP.build(tr, s["values"], lay.m_per_pt if lay else None, dd, _obstacles(lay))
    return basis.metrics(c[4], res, tr, sp, c[3])


def order_run(name: str, text: str, answer: str | None = None):
    """order -> actions (rules, else Copilot) -> apply -> next 3D set + precheck -> lesson candidate."""
    from .. import orders as OR, gate, basis
    text = (text or "").strip()
    if not text:
        raise ValueError("주문을 적어 주세요")
    d = pdir(name)
    sv = cable.load(d)
    items = cable.ITEMS
    ids, res, lay, mr = _order_ids(name)
    common = OR.load_common(HOME)
    by, explain, lesson, unclear = "규칙", "", None, ""
    acts = None if answer else OR.parse_rule(text, items, sv["values"], ids)
    if acts is None:
        st = ai.load_settings(HOME)
        prompt = OR.ai_prompt(text, items, sv["values"], ids, common)
        if answer is None:
            if st["provider"] == "none":
                raise ValueError("규칙으로 알아듣지 못했습니다. AI 설정(Copilot)을 켜거나 설정 이름·선택지 글자를 그대로 써 주세요")
            if st["provider"] == "manual":
                ait.save(d / "order_pending.json", {"text": text, "prompt": prompt})
                return {"manual": True, "prompt": prompt}
            answer = ai.ask(st, prompt)
        data = ait.extract_json(answer, want=("actions",))
        acts, explain = data.get("actions") or [], str(data.get("explain", ""))[:300]
        lesson, unclear = data.get("lesson") or None, str(data.get("unclear", ""))[:200]
        by = "AI (" + st["provider"] + ")" if st["provider"] != "manual" else "AI (수동)"
        (d / "order_pending.json").unlink(missing_ok=True)
    acts, bad = OR.validate(acts, items, ids)
    if not acts:
        raise ValueError("실행할 동작이 없습니다" + (": " + "; ".join(bad) if bad else "") + (f" (못 알아들은 부분: {unclear})" if unclear else ""))
    oid = time.strftime("%Y%m%d_%H%M%S")
    (d / "orders").mkdir(exist_ok=True)
    undo = {"cable": json.loads((d / "cable.json").read_text(encoding="utf-8")) if (d / "cable.json").exists() else None,
            "plot_decisions": _plot_dec(name)}
    ait.save(d / "orders" / f"{oid}_undo.json", undo)
    m0 = _metrics_now(name)
    done = []
    for a in acts:
        if a["type"] == "set":
            cable.set_value(sv, a["key"], a["value"])
            cable.save(d, sv)
        elif a["type"] == "jb_move":
            slot = _near_slot(res, lay, mr, a["near"])
            plot_update(name, {"jb_move": {"jbs": [a["jb"]], "slot": slot}})
            a["slot"] = slot
        elif a["type"] == "jb_reset":
            plot_update(name, {"jb_reset": a["jb"]})
        elif a["type"] == "tray_size":
            plot_update(name, {"tray_size": {k: a[k] for k in ("seg", "cls", "w", "n")}})
        elif a["type"] == "sup_over":
            plot_update(name, {"sup_over": {k: a[k] for k in ("seg", "type", "span") if k in a}})
        done.append(OR.describe(a, items) + (f" ({a['slot']})" if a.get("slot") else ""))
    m1 = _metrics_now(name)
    tw = None
    if meta(name).get("files", {}).get("model3d"):
        tw = export_twin(name)
    gate.log(d, [{"source": f"사람 주문 ({by} 해석)", "what": x, "before": text, "after": "반영", "approved": "주문 = 사람 결정"} for x in done])
    if lesson is None and any(a["type"] == "set" for a in acts):
        lesson = {"text": "이 프로젝트: " + ", ".join(OR.describe(a, items) for a in acts if a["type"] == "set"), "scope": "project"}
    les = OR.add_lesson(HOME, name, (lesson or {}).get("text", ""), (lesson or {}).get("scope", "project"), oid, by) if lesson else None
    rec = {"id": oid, "at": time.strftime("%Y-%m-%d %H:%M"), "text": text, "by": by, "explain": explain, "done": done, "bad": bad,
           "unclear": unclear, "words": basis.words(m0, m1), "set": tw["dir"] if tw else None,
           "hold": (tw or {}).get("review", {}).get("hold"), "lesson": les["id"] if les else None, "undone": False}
    allo = ait.load(d / "orders.json", [])
    allo.append(rec)
    ait.save(d / "orders.json", allo)
    return rec


def order_undo(name: str, oid: str):
    from .. import gate
    d = pdir(name)
    u = ait.load(d / "orders" / f"{oid}_undo.json", None)
    if not u:
        raise ValueError("되돌릴 기록이 없습니다")
    if u["cable"] is not None:
        (d / "cable.json").write_text(json.dumps(u["cable"], ensure_ascii=False, indent=1), encoding="utf-8")
    (d / "plot_decisions.json").write_text(json.dumps(u["plot_decisions"], ensure_ascii=False, indent=1), encoding="utf-8")
    allo = ait.load(d / "orders.json", [])
    for r in allo:
        if r["id"] == oid:
            r["undone"] = True
    ait.save(d / "orders.json", allo)
    gate.log(d, [{"source": "사람", "what": f"주문 되돌리기 {oid}", "before": "", "after": "주문 전 상태", "approved": "사람"}])
    tw = export_twin(name) if meta(name).get("files", {}).get("model3d") else None
    return {"ok": True, "set": tw["dir"] if tw else None}


def orders_view(name: str):
    from .. import common_rules as CR
    from .. import orders as OR
    c = OR.load_common(HOME)
    return {"orders": ait.load(pdir(name) / "orders.json", [])[-20:], "pending": ait.load(pdir(name) / "order_pending.json", None),
            "lessons": [x for x in OR.lessons(HOME) if x["status"] == "pending"][-30:],
            "common": {"version": c["version"], "notice": c.get("notice", ""), "rules": [CR.flat(r) if r.get("master") else r for r in c["rules"]],
                       "changelog": c.get("changelog", [])[-5:]},
            "actions": OR.ACTIONS}


def review3d_view(name: str):
    d = pdir(name)
    last = ait.load(d / "review3d_last.json", None)
    return {"last": last, "answer": ait.load(d / "review3d_answer.json", None)}


def review3d_answer(name: str, text: str):
    """company AI review answer (JSON) -> checked against precheck ids and model object ids, saved for people to decide."""
    from .. import review3d, twin
    d = pdir(name)
    last = ait.load(d / "review3d_last.json", None)
    if not last:
        raise ValueError("먼저 STEP 10 '3D 인계 세트 만들기'를 실행해 주세요 (사전 점검이 같이 만들어집니다)")
    ans = review3d.parse_answer(text, last["issues"])
    df = find_out(name, last["dir"]) / "STRUCTURED_MODEL_DATA_FULL.json"
    if df.exists():
        inst = json.loads(df.read_text(encoding="utf-8"))
        files = meta(name).get("files", {})
        base = twin.parse_base(d / "input" / files["model3d"]) if files.get("model3d") else {}
        ids = review3d.known_ids(inst, base)
        for a in ans["added"]:
            bad = [o for o in a["objects"] if o not in ids]
            a["unknown_ids"] = bad
            if bad:
                ans["errors"].append(f"데이터에 없는 객체 ID: {', '.join(bad[:5])}")
    ans["dir"] = last["dir"]
    ans["at"] = time.strftime("%Y-%m-%d %H:%M")
    ait.save(d / "review3d_answer.json", ans)
    (find_out(name, last["dir"]) / "3D_REVIEW_ANSWER.json").write_text(json.dumps(ans, ensure_ascii=False, indent=1), encoding="utf-8")
    return ans


def take_snapshot(name: str, label: str = ""):
    """whole result -> revisions/<stamp>.json (for 리비전 대조)."""
    from .. import revdiff, basis, twin
    c = computed(name)
    if not c:
        raise ValueError("먼저 추출을 실행해 주세요")
    rows, con = c[4], c[3]
    s, res, lay = cable_result(name)
    dd = _plot_dec(name)
    tr = cable.TR.build(res, lay, s, dd)
    sp = cable.SP.build(tr, s["values"], lay.m_per_pt if lay else None, dd, _obstacles(lay))
    files = meta(name).get("files", {})
    model = None
    if files.get("model3d") and (pdir(name) / "input" / files["model3d"]).exists():
        b = twin.parse_base(pdir(name) / "input" / files["model3d"])
        model = {"file": b["file"], "sha256": b["sha256"]}
    snap = revdiff.snapshot(name, rows, s, res, tr, sp, lay, plot_read(name), model, basis.metrics(rows, res, tr, sp, con), label)
    f = revdiff.save(pdir(name), snap)
    return {"id": f.stem}


def revisions_compare(name: str, a: str, b: str):
    from .. import revdiff
    old, new = revdiff.load(pdir(name), a), revdiff.load(pdir(name), b)
    if old["made"] > new["made"]:
        old, new = new, old
    names = {k: it["name"] for k, it in cable.ITEMS.items()}
    cmp_ = revdiff.compare(old, new, names)
    out = pdir(name) / "output" / "HISTORY" / f"리비전대조_{a}_vs_{b}.xlsx"
    revdiff.write_xlsx(out, cmp_)
    return {"files": [out.name], "words": cmp_["words"], "changes": len(cmp_["changes"]),
            "inputs": cmp_["inputs"][:30], "top": cmp_["changes"][:30]}


def data_3d(name: str):
    from .. import threed
    s, res, lay = cable_result(name)
    tr = cable.TR.build(res, lay, s, _plot_dec(name))
    sup = cable.SP.build(tr, s["values"], lay.m_per_pt if lay else None, _plot_dec(name), _obstacles(lay))
    return threed.build(name, res, lay, tr, sup, s, plot_read(name))


def _obstacles(lay):
    return (lay.plot.get("obstacles") or []) if lay is not None else []


def export_3d(name: str):
    from .. import threed
    data = data_3d(name)
    out = _hist(name, "json3d", ".json")
    threed.write(data, out)
    _finish(name, "json3d", out)
    return {"files": [out.name], "counts": data["counts"]}


def export(name: str, body: dict):
    c = computed(name)
    if not c:
        raise ValueError("먼저 추출을 실행해 주세요")
    data, syms, notes, con, rows, log = c
    d = pdir(name)
    m = meta(name)
    files = m.get("files", {})
    if not files.get("template"):
        raise ValueError("인덱스 양식(xlsx)을 올려 주세요")
    stamp = time.strftime("%Y%m%d_%H%M")
    out = _hist(name, "index", ".xlsx", stamp)
    syms_ov, _ = apply_overrides(syms, load_protocol(PROTO / "io_rules.yaml"), overrides(name))
    am = d / "area_map.yaml" if (d / "area_map.yaml").exists() else PROTO / "area_map.yaml"
    area = ((load_protocol(am) or {}).get("map") or {}) if am.exists() else {}
    with CALC:
        imp = impact(syms_ov, notes, con, top=None, decisions=dec.load(d))
    try:                                             # STEP 6/7 -> index Junction Box / multi columns
        cs, cres, clay = cable_result(name)
        ctr = cable.TR.build(cres, clay, cs, _plot_dec(name))
        csp = cable.SP.build(ctr, cs["values"], clay.m_per_pt if clay else None, _plot_dec(name), _obstacles(clay))
        cmap = cable.index_map(cres, ctr, csp)
    except Exception:
        cmap = None
    prog(35, "인덱스 엑셀 쓰는 중")
    write_template(rows, d / "input" / files["template"], out, files["pdf"], data.get("sheets"), con, log,
                   m.get("scenarios"), imp, area_map=area, cable_map=cmap)
    made = [out.name]
    warn = []
    _idx_out = out
    if files.get("ref"):
        try:
            pt = page_texts_cached(name)
        except protect.Protected as e:
            pt = None
            warn.append("레퍼런스 비교 시트는 빠졌습니다: " + str(e))
        if pt is not None:
            prog(65, "레퍼런스 비교 시트")
            compare(rows, load_reference(d / "input" / files["ref"], m.get("ref_map")), out, pt)
    _finish(name, "index", _idx_out)
    if body.get("overlay"):
        protect.require_pdf(d / "input" / files["pdf"], "검토용 P&ID PDF는 원본 도면 위에 그려야 하는데 P&ID PDF에 보안이 걸려 있는데",
                            "검토용 PDF 체크를 끄고 만들거나, P&ID를 다시 올린 직후에 만들어 주세요")
        prog(75, "검토용 P&ID PDF 그리는 중")
        from ..overlay import write_overlay
        ov = _hist(name, "pid_review", ".pdf", stamp)
        write_overlay(d / "input" / files["pdf"], syms, ov)
        _finish(name, "pid_review", ov)
        made.append(ov.name)
    return {"files": made, "warnings": warn}


def _check_xlsx(data: bytes, kind: str, fn: str, path: Path | None = None):
    import io
    import openpyxl
    try:
        if data[:8] == protect.OLE and path is not None:     # labelled: open through Excel
            path.write_bytes(data)
            wb = open_xlsx(path, read_only=True)
        else:
            wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True)
    except DirectOpenError:
        raise
    except Exception as e:
        raise ValueError(f"{fn}: 엑셀(xlsx)로 열 수 없습니다 - 암호/DRM 보호 파일이거나 손상된 파일입니다 ({e})")
    names = wb.sheetnames
    try:
        if kind == "template" and "Instrument_Index" not in names:
            raise ValueError(f"'Instrument_Index' 시트가 없습니다. 시트 목록: {', '.join(names[:12])}")
        if kind == "template":
            from ..export import template_problems
            bad = template_problems(wb["Instrument_Index"])
            if bad:
                raise ValueError("표준 인덱스 양식과 머리글(2행)이 다릅니다 - " + "; ".join(bad[:5])
                                 + (f" 외 {len(bad) - 5}곳" if len(bad) > 5 else "")
                                 + ". 프로그램은 열 위치대로 값을 쓰므로, '표준 양식 받기'로 받은 양식을 써 주세요")
        # kind == "ref": any layout is accepted (v13.4) - columns are found / chosen on the 채점 card
    except ValueError as e:
        raise ValueError(f"{fn}: {e}")
    finally:
        wb.close()


# ------------------------------------------------------------------ fonts
def _scan_fonts():
    dirs = [STATIC / "fonts", STATIC.parent.parent.parent / "fonts"]
    win = os.environ.get("WINDIR")
    if win:
        dirs.append(Path(win) / "Fonts")
    la = os.environ.get("LOCALAPPDATA")
    if la:
        dirs.append(Path(la) / "Microsoft" / "Windows" / "Fonts")
    found = {}
    for d in dirs:
        try:
            files = list(d.iterdir()) if d.exists() else []
        except OSError:
            continue
        for f in files:
            n = f.name.lower()
            if f.suffix.lower() not in (".ttf", ".otf", ".woff", ".woff2"):
                continue
            if "harmony" not in n and "하모니" not in f.name:
                continue
            stem = re.sub(r"[\s_\-]", "", f.stem).upper()
            if "LIGHT" in stem or stem.endswith("L"):
                w = "L"
            elif "MEDIUM" in stem or stem.endswith("M"):
                w = "M"
            elif "BOLD" in stem or stem.endswith("B"):
                w = "B"
            else:
                w = "R"
            found.setdefault(w, f)
    return found


FONTS = _scan_fonts()


def font_css() -> str:
    if not FONTS:
        return ""
    rules = []
    body = FONTS.get("L") or FONTS.get("R")
    if body:
        rules.append(f'@font-face{{font-family:"HDHarmonyApp";src:url(/font/{"L" if "L" in FONTS else "R"});font-weight:100 499}}')
    bold = FONTS.get("B") or FONTS.get("M")
    if bold:
        k = "B" if "B" in FONTS else "M"
        rules.append(f'@font-face{{font-family:"HDHarmonyApp";src:url(/font/{k});font-weight:500 900}}')
    return "\n".join(rules)


# ------------------------------------------------------------------ http
class H(BaseHTTPRequestHandler):
    server_version = "pid_io"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        buf, left = [], n
        while left > 0:
            chunk = self.rfile.read(min(left, 1 << 20))
            if not chunk:
                break
            buf.append(chunk)
            left -= len(chunk)
        return b"".join(buf)

    def _json(self):
        return json.loads(self._body() or b"{}")

    def _route(self, method):
        u = urlparse(self.path)
        parts = [unquote(p) for p in u.path.strip("/").split("/") if p]
        q = parse_qs(u.query)
        try:
            if method == "GET" and (not parts or parts[0] in ("index.html",)):
                html = (STATIC / "index.html").read_text(encoding="utf-8").replace("/*FONTFACE*/", font_css())
                return self._send(200, html, "text/html; charset=utf-8")
            if method == "GET" and parts[:1] == ["font"] and len(parts) == 2:
                f = FONTS.get(parts[1])
                if not f:
                    return self._send(404, {"error": "no font"})
                ctype = {".otf": "font/otf", ".woff": "font/woff", ".woff2": "font/woff2"}.get(f.suffix.lower(), "font/ttf")
                return self._send(200, f.read_bytes(), ctype, {"Cache-Control": "max-age=86400"})
            if method == "GET" and parts[:1] in (["icon.png"], ["icon192.png"], ["favicon.ico"]):
                f = STATIC / ("pid_io.ico" if parts[0] == "favicon.ico" else parts[0])
                return self._send(200, f.read_bytes(), "image/x-icon" if f.suffix == ".ico" else "image/png", {"Cache-Control": "max-age=86400"})
            if method == "GET" and parts[:1] == ["manifest.webmanifest"]:
                return self._send(200, json.dumps({"name": "계장 개념설계 IO 산출", "short_name": "계장 IO", "start_url": "/",
                                                   "display": "standalone", "background_color": "#ffffff", "theme_color": "#15ad60",
                                                   "icons": [{"src": "/icon192.png", "sizes": "192x192", "type": "image/png"},
                                                             {"src": "/icon.png", "sizes": "512x512", "type": "image/png"}]},
                                                  ensure_ascii=False), "application/manifest+json")
            if method == "GET" and parts[:1] == ["viewer3d"]:
                return self._send(200, (STATIC / "viewer3d.html").read_text(encoding="utf-8").replace("/*FONTFACE*/", font_css()),
                                  "text/html; charset=utf-8")
            if method == "GET" and parts[:2] == ["vendor", "three"] and len(parts) == 3:
                f = STATIC / "vendor" / "three" / Path(parts[2]).name
                if not f.exists() or f.suffix != ".js":
                    return self._send(404, {"error": "not found"})
                return self._send(200, f.read_bytes(), "text/javascript; charset=utf-8", {"Cache-Control": "max-age=86400"})
            if parts[:1] != ["api"]:
                return self._send(404, {"error": "not found"})
            if parts[1:] == ["projects"]:
                if method == "GET":
                    HOME.mkdir(parents=True, exist_ok=True)
                    out = []
                    for d in sorted(HOME.iterdir()):
                        if (d / "project.json").exists():
                            mm = json.loads((d / "project.json").read_text(encoding="utf-8"))
                            out.append({"name": d.name, "created": mm.get("created"), "extracted": mm.get("extracted"),
                                        "files": mm.get("files", {}), "loose": len(loose_outputs(d))})
                    tr = HOME / TRASH
                    trash = [{"dir": d.name, "name": re.sub(r"_\d{8}_\d{6}$", "", d.name), "at": time.strftime("%Y-%m-%d %H:%M", time.localtime(d.stat().st_mtime))}
                             for d in sorted(tr.iterdir(), reverse=True) if (d / "project.json").exists()] if tr.exists() else []
                    return self._send(200, {"projects": out, "home": str(HOME), "trash": trash})
                b = self._json()
                if b.get("delete"):                          # v13.11: delete = move to projects/_휴지통 (can be restored)
                    if b.get("confirm") != b["delete"]:
                        raise ValueError("확인용 이름이 다릅니다")
                    d = pdir(b["delete"])
                    if not (d / "project.json").exists():
                        raise ValueError("프로젝트가 없습니다")
                    if to_recycle_bin(d):                  # v13.19: Windows 휴지통 (되살리기 = 휴지통에서 '복원' → 원래 자리로)
                        return self._send(200, {"ok": True, "where": "windows"})
                    (HOME / TRASH).mkdir(exist_ok=True)
                    shutil.move(str(d), str(HOME / TRASH / f"{d.name}_{time.strftime('%Y%m%d_%H%M%S')}"))
                    return self._send(200, {"ok": True, "where": "app"})
                if b.get("trash_empty"):                     # v13.19: 앱 _휴지통 -> Windows 휴지통 (공간 확보, 거기서 되살릴 수 있음)
                    tr = HOME / TRASH
                    moved, left = 0, 0
                    for x in (sorted(tr.iterdir()) if tr.exists() else []):
                        if to_recycle_bin(x):
                            moved += 1
                        else:
                            left += 1
                    if left and os.name != "nt":
                        raise ValueError("이 PC에서는 Windows 휴지통을 쓸 수 없습니다 - 탐색기에서 _휴지통 폴더 안을 지우세요")
                    return self._send(200, {"ok": True, "moved": moved, "left": left})
                if b.get("restore"):
                    src = (HOME / TRASH / Path(b["restore"]).name)
                    name = re.sub(r"_\d{8}_\d{6}$", "", src.name)
                    if not src.exists():
                        raise ValueError("휴지통에 없습니다")
                    if (HOME / name).exists():
                        raise ValueError(f"같은 이름 '{name}' 프로젝트가 이미 있습니다")
                    shutil.move(str(src), str(HOME / name))
                    return self._send(200, {"ok": True, "name": name})
                create_project(b["name"])
                return self._send(200, {"ok": True})
            if parts[1:] == ["open"] and method == "POST":    # v13.16 폴더 열기
                b = self._json()
                return self._send(200, open_folder(b.get("project"), b.get("where", "project")))
            if parts[1:] == ["home"]:                         # v13.16 저장 폴더
                if method == "POST":
                    b = self._json()
                    return self._send(200, set_home(b.get("path", ""), bool(b.get("move"))))
                return self._send(200, home_info())
            if parts[1:] == ["update"] and method == "POST":  # v13.15: new program from GitHub main.zip, projects untouched
                return self._send(200, update_from_zip(self._body()))
            if parts[1:] == ["ping"]:
                LAST_PING[0] = time.time()
                return self._send(200, {"ok": True})
            if parts[1:] == ["shutdown"] and method == "POST":
                _shutdown(0.5, "화면에서 종료 / 업데이트")
                return self._send(200, {"ok": True})
            if parts[1:] == ["app_settings"]:
                return self._send(200, app_settings(self._json() if method == "POST" else None))
            if parts[1:] == ["font"]:
                return self._send(200, {"found": {k: str(v) for k, v in FONTS.items()}})
            if parts[1:] == ["template_std"]:                 # the standard index template to fill in
                from urllib.parse import quote
                f = PROTO / "Instrument_Index_Template.xlsx"
                return self._send(200, f.read_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                  {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(f.name)}"})
            if parts[1] == "ai":                          # global AI settings
                if parts[2:] == ["settings"]:
                    if method == "POST":
                        st = ai.load_settings(HOME)
                        st.update(self._json())
                        ai.save_settings(HOME, st)
                    return self._send(200, ai.load_settings(HOME))
                if parts[2:] == ["test"]:
                    try:
                        ans = ai.test(ai.load_settings(HOME))
                        ok = ait.extract_json(ans).get("ok") is True
                        return self._send(200, {"ok": ok, "answer": ans[:500]})
                    except ai.NeedsManual:
                        return self._send(200, {"ok": True, "answer": "수동 모드: 테스트할 연결이 없습니다"})
            name, act = parts[2], parts[3] if len(parts) > 3 else ""
            if act == "ai":
                sub = parts[4] if len(parts) > 4 else ""
                if sub == "" and method == "GET":
                    return self._send(200, ai_view(name))
                if sub == "redo" and method == "POST":        # drop pending suggestions of a kind, ask again
                    kind = self._json()["kind"]
                    f = pdir(name) / "ai_suggestions.json"
                    ait.save(f, [x for x in ait.load(f, []) if not (x["status"] == "pending" and x["kind"] == kind)])
                    return self._send(200, ai_run(name, kind))
                if sub == "run" and method == "POST":
                    return self._send(200, ai_run(name, self._json()["kind"]))
                if sub == "answer" and method == "POST":
                    b = self._json()
                    task = ait.load(pdir(name) / "ai_pending.json", None)
                    if not task or task["task_id"] != b.get("task_id"):
                        raise ValueError("대기 중인 질문이 없습니다. 다시 실행해 주세요")
                    n = ai_accept_answer(name, task, b.get("text", ""), "manual")
                    return self._send(200, {"ok": True, "added": n})
                if sub == "decide" and method == "POST":
                    b = self._json()
                    d = pdir(name)
                    if b.get("min_conf") is not None:
                        for x in ait.load(d / "ai_suggestions.json", []):
                            if x["status"] == "pending" and x.get("confidence", 0) >= float(b["min_conf"]):
                                ait.decide(d, x["sid"], True)
                    else:
                        ait.decide(d, b["sid"], bool(b["accept"]))
                    return self._send(200, ai_view(name))
                if sub == "crop":
                    f = pdir(name) / "cache" / "ai_crops" / Path(parts[5]).name
                    return self._send(200, f.read_bytes(), "image/png")
            if act == "" and method == "GET":
                return self._send(200, project_state(name))
            if act == "typical":                             # STEP 9 typical support picture per type
                t = q.get("t", [""])[0]
                if t not in cable.SP.TYPES:
                    raise ValueError("형식")
                f = typical_dir(name) / f"{t}.png"
                if method == "POST":
                    data = self._body()
                    if not data:
                        raise ValueError("파일 내용이 비어 있습니다")
                    if q.get("del"):
                        f.unlink(missing_ok=True)
                    else:
                        save_typical(f, data)
                    return self._send(200, cable_view(name))
                if not f.exists():
                    return self._send(404, {"error": "no typical"})
                return self._send(200, f.read_bytes(), "image/png", {"Cache-Control": "no-cache"})
            if act == "upload" and method == "POST":
                data = self._body()
                kind = q.get("kind", [""])[0]
                if kind not in KINDS:
                    raise ValueError("kind")
                fn = Path(unquote(self.headers.get("X-Filename", f"{kind}{KINDS[kind]}"))).name
                fn = re.sub(r'[\\/:*?"<>|]', "_", fn)
                if not fn.lower().endswith(KINDS[kind]):
                    raise ValueError(f"{KINDS[kind]} 파일이 필요합니다 (받은 파일: {fn})")
                if not data:
                    raise ValueError("파일 내용이 비어 있습니다. 엑셀/뷰어에서 열려 있으면 닫고 다시 선택하세요")
                d = pdir(name)
                if kind in ("template", "ref"):
                    try:
                        _check_xlsx(data, kind, fn, d / "input" / fn)
                    except Exception:
                        if data[:8] == protect.OLE:
                            (d / "input" / fn).unlink(missing_ok=True)
                        raise
                if kind == "concept":
                    (d / "concept.xlsx").write_bytes(data)
                    CACHE.get(name, {}).pop("concept", None)
                    Concept(d / "concept.xlsx")        # validate
                else:
                    if kind in ("plot", "plotref"):       # v13.19: a labelled PLOT is refused before it replaces anything
                        (d / "cache").mkdir(exist_ok=True)
                        tmp = d / "cache" / "_upload_check.pdf"
                        tmp.write_bytes(data)
                        try:
                            if protect.pdf_locked(tmp):
                                raise protect.Protected(fn, "올린 PLOT도 보안 표지만 있는 PDF라 도면을 읽을 수 없는데",
                                                        "내 권한으로 보안해제한 PLOT을 올려 주세요. 올린 뒤 다시 보안이 걸리는 것은 괜찮습니다 (지금 쓰던 PLOT은 그대로 둡니다)")
                        finally:
                            tmp.unlink(missing_ok=True)
                    (d / "input" / fn).write_bytes(data)
                m = meta(name)
                m.setdefault("files", {})[kind] = fn if kind != "concept" else "concept.xlsx"
                m.setdefault("file_info", {})[kind] = {"size": len(data), "time": time.strftime("%m-%d %H:%M")}
                if kind == "pdf":
                    try:
                        doc = fitz.open(d / "input" / fn)
                        doc.page_count
                    except Exception as e:
                        (d / "input" / fn).unlink(missing_ok=True)
                        raise ValueError(f"PDF를 열 수 없습니다 - 사내 보안(DRM)/암호 파일이거나 손상된 파일입니다 ({e})")
                    if protect.pdf_locked(d / "input" / fn):
                        doc.close()
                        (d / "input" / fn).unlink(missing_ok=True)
                        raise protect.Protected(fn, "올린 P&ID도 보안 표지만 있는 PDF라 도면을 읽을 수 없는데",
                                                "보안해제(권한)한 P&ID를 올려 주세요. 올린 뒤 다시 보안이 걸리는 것은 괜찮습니다")
                    m["pdf_info"] = {"pages": doc.page_count,
                                     "vector": sum(1 for p in doc if p.get_text().strip()) > doc.page_count / 2}
                save_meta(name, m)
                if kind == "plot":                       # positions picked on an older plot do not carry over
                    (d / "plot_decisions.json").unlink(missing_ok=True)
                if kind in ("plot", "plotref"):           # v13.19: read now, while readable (the label may re-wrap it later)
                    if m["files"].get("plot"):
                        (d / "cache" / "plot_50.png").unlink(missing_ok=True)
                        (d / "cache" / "plot_hi.png").unlink(missing_ok=True)
                        try:
                            plot_read(name)
                            plot_png(name)
                            plot_png_hi(name)                # v13.20: high quality too, while readable
                        except protect.Protected:
                            pass                         # the other plot file is the locked one: its own message comes on the screen
                if kind == "pdf":
                    shutil.rmtree(d / "cache" / "raster", ignore_errors=True)
                    (d / "cache" / "page_texts.json").unlink(missing_ok=True)
                    cache_pages(name)                    # readable now: save page images for later
                return self._send(200, {"ok": True, "meta": m})
            if act == "protocol" and method == "POST":   # v13.8 공통 프로토콜: 번역 확인 · 마스터 승인 · 번역 갱신
                from .. import orders as OR, common_rules as CR
                b = self._json()
                c = OR.load_common(HOME)
                if b.get("confirm"):
                    CR.confirm_translation(c, b["rule"], b["view"], b.get("by", ""))
                elif b.get("approve"):
                    CR.approve_master(c, b["rule"], b.get("by", ""))
                elif b.get("translation") is not None:
                    CR.set_translation(c, b["rule"], b["view"], b["translation"], b.get("by", "") or "사람 입력", b.get("questions") or [])
                OR.save_common(HOME, c)
                return self._send(200, {"common": {"version": c["version"], "notice": c.get("notice", ""),
                                                   "rules": [CR.flat(r) for r in c["rules"]], "changelog": c.get("changelog", [])[-5:]}})
            if act == "loop":                            # v13.6 3D 구현 루프
                from .. import loop3d as LP
                sub = parts[4] if len(parts) > 4 else ""
                if sub == "make" and method == "POST":
                    b = self._json()
                    return self._send(200, loop_make(name, bool(b.get("seven_only"))))
                if sub == "kit_refresh" and method == "POST":   # v13.19: 최신 규칙으로 숙제 다시 만들기 (같은 판)
                    return self._send(200, loop_kit_refresh(name, int(self._json()["round"])))
                if sub == "common_off" and method == "POST":    # v13.19: 이 프로젝트에서만 공통 규칙 끄기 / 켜기
                    b = self._json()
                    off = [x for x in LP.common_off(pdir(name)) if x != b["id"]] + ([b["id"]] if b.get("off") else [])
                    (pdir(name) / "common_off.json").write_text(json.dumps(off, ensure_ascii=False), encoding="utf-8")
                    return self._send(200, loop_view(name))
                if sub == "layer" and method == "POST":    # v13.19: 다음 판은 원래 그리기 코드로 처음부터 / 지난 답안으로 되돌리기
                    st = _layer_state(name)
                    st["reset"] = bool(self._json().get("reset"))
                    _layer_save(name, st)
                    return self._send(200, loop_view(name))
                if sub == "seven" and method == "POST":    # v13.19: 7종만 지금 버전 · 설정으로 다시 (판 번호 그대로)
                    with CALC:
                        export_twin(name)
                    return self._send(200, {"seven": seven_info(name)})
                if sub == "seven":                         # v13.19: 7종 zip
                    import io as _io
                    import zipfile as _zf
                    pk = _seven_pkg(name)
                    if not pk:
                        raise ValueError("아직 7종이 없습니다 - '1 보내기'에서 판을 만들거나 '지금 기준으로 다시 만들기'를 누르세요")
                    si = seven_info(name)
                    buf = _io.BytesIO()
                    with _zf.ZipFile(buf, "w", _zf.ZIP_DEFLATED) as zf:
                        for f in SEVEN:
                            if (pk / f).exists():
                                zf.write(pk / f, f"{pk.name}/{f}")
                    from urllib.parse import quote as _q
                    fn = f"{name}_표준인계7종_{si['version']}_{si['made_at'][:10]}.zip"
                    return self._send(200, buf.getvalue(), "application/zip", {"Content-Disposition": f"attachment; filename=\"T1-CI_7files_{si['version']}.zip\"; filename*=UTF-8''{_q(fn)}"})
                if sub == "comment" and method == "POST":
                    b = self._json()
                    dd_ = LP.comment_update(pdir(name), b)
                    c_ = next((x for x in dd_["comments"] if x["id"] == b.get("id")), None)
                    if b.get("approve") and c_ and c_.get("scope") == "공통" and not c_.get("common_id"):
                        from .. import orders as OR
                        cm = OR.add_common_rule(HOME, c_["rule_text"], c_["computer_text"], c_["maintenance_text"], c_["text"], "comment", c_.get("approved_by", ""))
                        c_["common_id"] = cm["rules"][-1]["id"]
                        LP.save_rules(pdir(name), dd_)
                    return self._send(200, loop_view(name))
                if sub == "answers" and method == "POST":   # v13.9 P12: Copilot answer file -> comments
                    b = self._json()
                    if b.get("json"):
                        data = json.loads(b["json"]) if isinstance(b["json"], str) else b["json"]
                    else:
                        rs_ = LP.rounds(pdir(name))
                        rd = next((x for x in rs_ if x["round"] == int(b.get("round", rs_[-1]["round"] if rs_ else 0))), None)
                        if not rd:
                            raise ValueError("라운드가 없습니다 - 먼저 3D 인계 파일을 만드세요")
                        f_ = _loop_pkg(name, rd) / LP.ANSWERS_NAME
                        if not f_.exists():
                            raise ValueError(f"R{rd['round']} 폴더에 {LP.ANSWERS_NAME}이 없습니다")
                        data = json.loads(f_.read_text(encoding="utf-8"))
                    out_ = LP.import_answers(pdir(name), data)
                    return self._send(200, {**loop_view(name), "imported": out_})
                if sub == "view3d":                          # v13.10: open a 3D with the capture / comment button
                    n = int(q.get("round", ["0"])[0])
                    rd = next((x for x in LP.rounds(pdir(name)) if x["round"] == n), None)
                    if not rd:
                        return self._send(404, {"error": "no round"})
                    pk = _loop_pkg(name, rd)
                    f = pk / "model" / rd["ai3d"] if q.get("f", ["ai3d"])[0] == "ai3d" and rd.get("ai3d") else \
                        next(iter(sorted((pk / "model").glob("*_R*[0-9].html"))), pk / "-")
                    if not f.exists():
                        return self._send(404, {"error": "not found"})
                    from urllib.parse import quote as _q
                    cm_ = LP.load_rules(pdir(name))["comments"]
                    pts_ = LP.obj_points(pk)                 # v13.18: where each object is, for '📍 그 위치로' without a saved view
                    cfg = {"api": "/api/p/" + _q(name), "round": n, "file": f.name,
                           "count": sum(1 for c in cm_ if c.get("src") == "capture" and c.get("round") == n),
                           "prev": [{"id": c["id"], "text": c["text"], "rule": c.get("rule_text"), "target": c.get("target", ""),
                                     "img": f"/api/p/{_q(name)}/loop/cimg?id={c['id']}" if c.get("image") else "", "again": LP.not_kept(c) is not None,
                                     "view": c.get("view"), "pos": LP.target_point(pts_, c.get("target", ""))}
                                    for c in LP.to_verify(cm_, n)] if q.get("f", ["ai3d"])[0] == "ai3d" else []}
                    g_ = next((c for c in cm_ if c["id"] == q.get("go", [""])[0]), None)
                    if g_:
                        cfg["go"] = {"id": g_["id"], "view": g_.get("view"), "target": g_.get("target", ""), "text": g_["text"],
                                     "pos": LP.target_point(pts_, g_.get("target", ""))}
                    return self._send(200, LP.with_capture(f.read_text(encoding="utf-8"), cfg), "text/html; charset=utf-8")
                if sub == "capture" and method == "POST":
                    import base64
                    b = self._json()
                    img = b.get("image") or ""
                    if not img.startswith("data:image/"):
                        raise ValueError("캡처 그림이 없습니다")
                    cd = pdir(name) / "review" / "comments"
                    cd.mkdir(parents=True, exist_ok=True)
                    cid = LP.next_comment_id(pdir(name))
                    (cd / f"{cid}.jpg").write_bytes(base64.b64decode(img.split(",", 1)[1]))
                    dd_ = LP.comment_update(pdir(name), {"add": {"text": b.get("text", ""), "target": b.get("target", ""), "kind": b.get("kind", "PROMPT"),
                                                                 "scope": b.get("scope", "프로젝트"), "by": b.get("by", ""), "round": b.get("round"),
                                                                 "src": "capture", "image": f"review/comments/{cid}.jpg", "file": b.get("file", ""),
                                                                 "view": b.get("view")}})
                    return self._send(200, {"id": dd_["comments"][-1]["id"],
                                            "count": sum(1 for c in dd_["comments"] if c.get("src") == "capture" and c.get("round") == b.get("round"))})
                if sub == "verify" and method == "POST":     # v13.13 지난 판 코멘트: 고쳐짐 / 안 고쳐짐
                    b = self._json()
                    c_ = LP.set_check(pdir(name), b["id"], int(b["round"]), bool(b.get("ok")), b.get("by", ""))
                    return self._send(200, {"ok": True, "id": c_["id"]})
                if sub == "reviewed" and method == "POST":   # 2단계 '다 봤음'
                    b = self._json()
                    rs_ = LP.rounds(pdir(name))
                    rd = next((x for x in rs_ if x["round"] == int(b["round"])), None)
                    if not rd:
                        raise ValueError("판이 없습니다")
                    rd["reviewed"] = bool(b.get("value", True))
                    if b.get("unfinal"):
                        rd.pop("final", None)
                    LP.save_rounds(pdir(name), rs_)
                    return self._send(200, loop_view(name))
                if sub == "apply" and method == "POST":      # 3단계 '반영하고 다음 판' (체크한 것 반영, 뺀 것 나중에)
                    b = self._json()
                    for it in b.get("items") or []:
                        upd = {"id": it["id"], "scope": it.get("scope") or "프로젝트"}
                        if it.get("take"):
                            upd["approve"] = True
                        else:
                            upd["hold"] = True
                        LP.comment_update(pdir(name), upd)
                        dd_ = LP.load_rules(pdir(name))
                        c_ = next((x for x in dd_["comments"] if x["id"] == it["id"]), None)
                        if it.get("take") and c_ and c_.get("scope") == "공통" and not c_.get("common_id") and c_.get("rule_id"):
                            from .. import orders as OR
                            cm = OR.add_common_rule(HOME, c_["rule_text"], c_["computer_text"], c_["maintenance_text"], c_["text"], "comment", c_.get("approved_by", ""))
                            c_["common_id"] = cm["rules"][-1]["id"]
                            LP.save_rules(pdir(name), dd_)
                    return self._send(200, loop_make(name, False))
                if sub == "finalize" and method == "POST":
                    return self._send(200, loop_finalize(name, int(self._json()["round"])))
                if sub == "reviewlog":
                    rs_ = LP.rounds(pdir(name))
                    fin = next((x["round"] for x in rs_ if x.get("final")), None)
                    return self._send(200, LP.review_log_html(name, rs_, LP.load_rules(pdir(name))["comments"], pdir(name), fin), "text/html; charset=utf-8")
                if sub == "final":
                    rd = next((x for x in LP.rounds(pdir(name)) if x.get("final")), None)
                    f = pdir(name) / rd["final"]["zip"] if rd else None
                    if not f or not f.exists():
                        return self._send(404, {"error": "not found"})
                    from urllib.parse import quote as _q
                    return self._send(200, f.read_bytes(), "application/zip", {"Content-Disposition": f"attachment; filename*=UTF-8''{_q(f.name)}"})
                if sub == "cimg":
                    c_ = next((x for x in LP.load_rules(pdir(name))["comments"] if x["id"] == q.get("id", [""])[0]), None)
                    f = pdir(name) / c_["image"] if c_ and c_.get("image") else None
                    if not f or not f.exists():
                        return self._send(404, {"error": "not found"})
                    return self._send(200, f.read_bytes(), "image/jpeg")
                if sub == "ai3d_files" and method == "POST":   # v13.14: 작업본.html + inst_layer.js -> one HTML + checks
                    b = self._json()
                    n = int(b["round"])
                    rd = next((x for x in LP.rounds(pdir(name)) if x["round"] == n), None)
                    if not rd:
                        raise ValueError("판이 없습니다")
                    fl_ = {f["name"]: f["text"] for f in b.get("files") or []}
                    html, checks = LP.assemble_upload(fl_, _loop_pkg(name, rd) / LP.KIT_DIR)
                    loop_attach_ai(name, n, "copilot_3d.html", html.encode("utf-8"))
                    lay_txt = next((v for k, v in fl_.items() if k.lower().endswith(".js") and "PIDIO_LAYER" in v), None)
                    if lay_txt:                            # v13.19: 이 판의 답안 -> 다음 판은 여기서 시작
                        (_loop_pkg(name, rd) / LP.KIT_DIR / LP.ACCEPTED_LAYER).write_text(lay_txt, encoding="utf-8")
                        _layer_save(name, {"round": n, "code": lay_txt, "at": time.strftime("%Y-%m-%d %H:%M"), "reset": False})
                    rs_ = LP.rounds(pdir(name))
                    rd = next(x for x in rs_ if x["round"] == n)
                    rd["check"] = checks
                    LP.save_rounds(pdir(name), rs_)
                    return self._send(200, {**loop_view(name), "check": checks})
                if sub == "ai3d" and method == "POST":
                    fn = Path(unquote(self.headers.get("X-Filename", "ai3d.html"))).name
                    return self._send(200, loop_attach_ai(name, int(q.get("round", ["0"])[0]), fn, self._body()))
                if sub == "file":
                    n = int(q.get("round", ["0"])[0])
                    rd = next((x for x in LP.rounds(pdir(name)) if x["round"] == n), None)
                    if not rd:
                        return self._send(404, {"error": "no round"})
                    pk = _loop_pkg(name, rd)
                    f = {"zip": pk / rd["zip"], "czip": pk / (rd.get("czip") or "-"), "start": pk / LP.KIT_DIR / LP.START_NAME, "prompt": pk / LP.PROMPT_NAME, "summary": pk / "BASE_SUMMARY.md",
                         "markup": pk / "PLOT_MARKUP.png", "guide": pk / LP.GUIDE_NAME, "answers": pk / LP.ANSWERS_NAME, "ai3d": pk / "model" / (rd.get("ai3d") or "-"),
                         "ref3d": next(iter(sorted((pk / "model").glob("*_R*[0-9].html"))), pk / "-")}.get(q.get("f", [""])[0])
                    if not f or not f.exists():
                        return self._send(404, {"error": "not found"})
                    from urllib.parse import quote
                    ct = {".zip": "application/zip", ".md": "text/markdown; charset=utf-8", ".png": "image/png",
                          ".html": "text/html; charset=utf-8", ".json": "application/json; charset=utf-8"}.get(f.suffix, "application/octet-stream")
                    dl = q.get("dl", [""])[0] == "1"
                    fn_ = f"{name}_{n}판_코파일럿3D.html" if (dl and f.suffix == ".html") else f.name
                    hd = {} if (f.suffix in (".png", ".html") and not dl) else {"Content-Disposition": f"attachment; filename=\"R{n}_{f.suffix.lstrip('.')}{f.suffix}\"; filename*=UTF-8''{quote(fn_)}"}
                    return self._send(200, f.read_bytes(), ct, hd)
                return self._send(200, loop_view(name))
            if act == "tidy" and method == "POST":           # v13.16 옛 출력 정리
                return self._send(200, tidy_outputs(name))
            if act == "vplan":                           # v13.5 독립 검증 기대값 (사전 잠금) - actual values are not sent here
                from .. import handoff as HO
                if method == "POST":
                    HO.plan_update(pdir(name), self._json())
                return self._send(200, vplan_view(name))
            if act == "simple":
                return self._send(200, simple_view(name))
            if act == "ref_score":                       # v13.4 레퍼런스 채점 (+ 열 지정 저장)
                if method == "POST":
                    b = self._json()
                    return self._send(200, ref_check(name, b.get("map") or {}, save=True))
                return self._send(200, ref_check(name))
            if act == "extract" and method == "POST":
                start_extract(name)
                return self._send(200, {"ok": True})
            if act == "job":
                return self._send(200, JOBS.get(name, {"state": "idle"}))
            if act == "concept":
                if method == "POST":
                  with CALC:
                    b = self._json()
                    con = concept(name)
                    for k, v in (b.get("set") or {}).items():
                        con.set(k, v)
                    for p in b.get("packages") or []:
                        con.set_package(p["tag"], p.get("conn"), p.get("qty"), dwg=p.get("dwg"), name=p.get("title"))
                    if b.get("reset"):
                        for it in con.items.values():
                            it["value"] = it["default"]
                    if b.get("scenario"):                  # restore a saved scenario's checklist values
                        sc = next((x for x in meta(name).get("scenarios", []) if x["name"] == b["scenario"]), None)
                        if not sc:
                            raise ValueError("시나리오를 찾지 못했습니다")
                        for it in con.items.values():
                            it["value"] = it["default"]
                        for iid, _n, val, _d in sc.get("changed", []):
                            if iid in con.items:
                                con.items[iid]["value"] = val
                    con.save()
                return self._send(200, concept_view(name))
            if act == "summary":
                return self._send(200, summary_view(name))
            if act == "impact":
                ex = extracted(name)
                if not ex:
                    return self._send(200, {"items": []})
                with CALC:
                    return self._send(200, impact(ex[1], ex[2], concept(name), decisions=dec.load(pdir(name))))
            if act == "scenario_del" and method == "POST":
                b = self._json()
                m = meta(name)
                m["scenarios"] = [x for x in m.get("scenarios", []) if x["name"] != b.get("name")]
                save_meta(name, m)
                return self._send(200, m["scenarios"])
            if act == "scenario" and method == "POST":
                b = self._json()
                s = summary_view(name)
                m = meta(name)
                m.setdefault("scenarios", [])
                m["scenarios"] = [x for x in m["scenarios"] if x["name"] != b["name"]]
                m["scenarios"].append({"name": b["name"], "hw": s["hw"], "comm": s["comm"], "rows": s["rows"],
                                       "cards": s["cards_total"], "per_origin": s["per_origin"],
                                       "changed": [list(x) for x in concept(name).changed()],
                                       "saved": time.strftime("%m-%d %H:%M")})
                save_meta(name, m)
                return self._send(200, m["scenarios"])
            if act == "review":
                return self._send(200, review_view(name, q))
            if act == "card":
                key = q.get("k", [""])[0]
                if not key:
                    return self._send(404, {"error": "no key"})
                return self._send(200, card_png(name, key).read_bytes(), "image/png",
                                  {"Cache-Control": "max-age=3600"})
            if act == "note":
                return self._send(200, note_png(name, int(q.get("page", ["1"])[0]), q.get("q", [""])[0]),
                                  "image/png", {"Cache-Control": "max-age=3600"})
            if act == "decisions" and method == "POST":
                b = self._json()
                d = pdir(name)
                with CALC:
                    dd = dec.load(d)
                    for k, v in (b.get("only_one") or {}).items():
                        v = str(v).strip()
                        if v in ("", "0"):
                            dd["only_one"].pop(k, None)          # back to 'count unknown' (flagged)
                        else:
                            dd["only_one"][k] = max(1, int(float(v)))
                    if "allowance" in b:
                        dd["allowance"] = {k: max(0, int(b["allowance"].get(k) or 0)) for k in ("AI", "AO", "DI", "DO")}
                    dec.save(d, dd)
                return self._send(200, concept_view(name))
            if act == "rowdecide" and method == "POST":
                with CALC:
                    return self._send(200, row_decide(name, self._json()))
            if act == "warm" and method == "POST":
                warm_pages(name)
                return self._send(200, {"ok": True})
            if act == "page":
                f = page_png(name, int(parts[4]))
                return self._send(200, f.read_bytes(), "image/png")
            if act == "export" and method == "POST":
                return self._send(200, export(name, self._json()))
            if act == "cable":
                with CALC:
                    if method == "POST":
                        return self._send(200, cable_update(name, self._json()))
                    return self._send(200, cable_view(name))
            if act == "plot" and method == "POST":
                with CALC:
                    plot_update(name, self._json())
                    return self._send(200, cable_view(name))
            if act == "plot_png":
                return self._send(200, plot_png(name).read_bytes(), "image/png", {"Cache-Control": "no-cache"})
            if act == "plot_png_hi":
                return self._send(200, plot_png_hi(name).read_bytes(), "image/png", {"Cache-Control": "no-cache"})
            if act == "capture_png" and method == "POST":
                return self._send(200, save_capture(name, (q.get("f") or [""])[0], self._body()))
            if act == "cable_export" and method == "POST":
                with CALC:
                    return self._send(200, cable_export(name))
            if act == "basis_export" and method == "POST":
                with CALC:
                    return self._send(200, export_basis(name, not self._json().get("quick")))
            if act == "twin" and len(parts) > 4:            # v13.18 3D 읽기 · 좌표 맞추기
                from .. import twin as TW
                sub = parts[4]
                files = meta(name).get("files", {})
                if not files.get("model3d"):
                    raise ValueError("배관 3D가 없습니다 - STEP 10 '1. 배관 3D 모델'에서 먼저 올리세요")
                seed = pdir(name) / "input" / files["model3d"]
                if sub == "seedview":
                    return self._send(200, TW.reader_html(seed.read_text(encoding="utf-8", errors="replace")), "text/html; charset=utf-8")
                if sub == "scene" and method == "POST":
                    b = self._json()
                    seed.with_suffix(".scene.json").write_text(json.dumps({"seed": seed.name, "at": time.strftime("%Y-%m-%d %H:%M"),
                                                                            "equipment": b.get("equipment") or [], "racks": b.get("racks") or []},
                                                                           ensure_ascii=False, indent=1), encoding="utf-8")
                    return self._send(200, twin_view(name))
                if sub == "manual" and method == "POST":
                    b = self._json()
                    pairs = [{"plot": a["plot"], "model": a["model"], "tag": a.get("tag", "")} for a in b.get("pairs") or []]
                    (pdir(name) / "input" / "twin_manual.json").write_text(json.dumps({"seed": seed.name, "at": time.strftime("%Y-%m-%d %H:%M"),
                                                                                        "pairs": pairs}, ensure_ascii=False, indent=1), encoding="utf-8")
                    return self._send(200, twin_view(name))
                if sub == "promise":
                    from urllib.parse import quote as _q
                    f = PROTO / "배관3D_인계약속.md"
                    return self._send(200, f.read_bytes(), "text/markdown; charset=utf-8", {"Content-Disposition": f"attachment; filename*=UTF-8''{_q(f.name)}"})
                return self._send(404, {"error": "unknown"})
            if act == "twin":
                with CALC:
                    if method == "POST":
                        return self._send(200, export_twin(name))
                    return self._send(200, twin_view(name))
            if act == "gate":                                   # 3D 반영 제안 (preview / approve / cancel)
                if method == "GET":
                    return self._send(200, gate_view(name))
                b = self._json()
                with CALC:
                    if b.get("apply"):
                        return self._send(200, gate_apply(name, b["apply"], b.get("settings_ok"), b.get("choices")))
                    if b.get("cancel"):
                        return self._send(200, gate_cancel(name))
                    return self._send(200, gate_propose(name, b.get("settings"), b.get("label") or "3D 반영"))
            if act == "gate_png" and len(parts) >= 5:
                f = pdir(name) / "proposals" / Path(parts[4]).name
                if not f.exists():
                    return self._send(404, {"error": "no file"})
                return self._send(200, f.read_bytes(), "image/png")
            if act == "orders":
                from .. import orders as OR
                if method == "GET":
                    return self._send(200, orders_view(name))
                b = self._json()
                with CALC:
                    if b.get("undo"):
                        return self._send(200, order_undo(name, b["undo"]))
                    if b.get("lesson"):
                        return self._send(200, OR.decide_lesson(HOME, b["lesson"], bool(b.get("accept")), b.get("text"), b.get("scope")))
                    if b.get("answer") is not None:
                        pend = ait.load(pdir(name) / "order_pending.json", None)
                        if not pend:
                            raise ValueError("대기 중인 주문이 없습니다")
                        return self._send(200, order_run(name, pend["text"], b["answer"]))
                    return self._send(200, order_run(name, b.get("text", "")))
            if act == "review3d":
                if method == "POST":
                    return self._send(200, review3d_answer(name, self._json().get("text", "")))
                return self._send(200, review3d_view(name))
            if act == "twin_set" and len(parts) >= 5:            # open the supplemented model of a set
                d_ = find_out(name, Path(parts[4]).name)
                f = next(iter(sorted(d_.glob("*_계장보강.html"))), None)
                if not f:
                    return self._send(404, {"error": "no model"})
                return self._send(200, f.read_bytes(), "text/html; charset=utf-8")
            if act == "twin_file" and len(parts) >= 6:          # /api/p/<name>/twin_file/<set>/<file>
                f = find_out(name, Path(parts[4]).name) / Path(parts[5]).name
                if not f.exists():
                    return self._send(404, {"error": "no file"})
                ct = {".html": "text/html; charset=utf-8", ".json": "application/json; charset=utf-8",
                      ".csv": "text/csv; charset=utf-8", ".md": "text/plain; charset=utf-8"}.get(f.suffix.lower(), "application/octet-stream")
                return self._send(200, f.read_bytes(), ct)
            if act == "revisions":
                from .. import revdiff
                with CALC:
                    if method == "POST":
                        b_ = self._json()
                        if b_.get("compare"):
                            return self._send(200, revisions_compare(name, b_["compare"][0], b_["compare"][1]))
                        take_snapshot(name, b_.get("label", "직접 저장"))
                    return self._send(200, {"list": revdiff.listing(pdir(name))})
            if act == "data3d":
                with CALC:
                    return self._send(200, data_3d(name))
            if act == "export_3d" and method == "POST":
                with CALC:
                    return self._send(200, export_3d(name))
            if act == "outputs":
                from .. import outputs as OUT
                d = pdir(name) / "output"
                OUT.dirs(pdir(name))
                info = lambda f, rel: {"name": rel, "size": f.stat().st_size if f.is_file() else sum(x.stat().st_size for x in f.rglob("*") if x.is_file()),
                                       "time": time.strftime("%m-%d %H:%M", time.localtime(f.stat().st_mtime)), "dir": f.is_dir()}
                lat = OUT.latest(pdir(name))
                hist = sorted([f for f in (d / "HISTORY").iterdir() if f.name != "history.json"], key=lambda p: -p.stat().st_mtime)
                old = sorted([f for f in d.iterdir() if f.name not in ("LATEST", "ISSUED", "HISTORY", "captures")], key=lambda p: -p.stat().st_mtime)
                _st = {}

                def now_state(ver):                        # v13.19: LATEST made before the settings / JB / inputs changed?
                    if ver not in _st:                     # (compared under the version that made the file: an update alone is not 'stale')
                        try:
                            _st[ver] = OUT.fingerprint(pdir(name), meta(name), cable.load(pdir(name))["values"], _plot_dec(name), ver)["state"]
                        except Exception:                  # noqa: BLE001
                            _st[ver] = None
                    return _st[ver]
                return self._send(200, {"latest": [{**info(d / "LATEST" / v["file"], "LATEST/" + v["file"]), "kind": k, "at": v["at"], "rev": v.get("rev", ""),
                                                    "stale": bool(v.get("state") and now_state(v.get("pid_io", "v13.18")) not in (None, v["state"]))}
                                                   for k, v in lat.items() if (d / "LATEST" / v["file"]).exists()],
                                        "issued": OUT.issued_list(pdir(name)), "rev": OUT.current_rev(pdir(name)),
                                        "history": [info(f, "HISTORY/" + f.name) for f in hist[:60]], "history_n": len(hist),
                                        "old": [info(f, f.name) for f in old[:80]], "old_n": len(old)})
            if act == "issue" and method == "POST":
                from .. import outputs as OUT
                return self._send(200, OUT.issue(pdir(name), self._json().get("note", "")))
            if act == "identify" and method == "POST":
                from .. import outputs as OUT
                n_ = int(self.headers.get("Content-Length", 0))
                tmp = pdir(name) / "cache" / ("identify" + Path(unquote(self.headers.get("X-Filename", "x.xlsx"))).suffix)
                tmp.write_bytes(self.rfile.read(n_))
                return self._send(200, OUT.identify(pdir(name), tmp))
            if act == "file":
                rel = unquote("/".join(parts[4:]))
                f = find_out(name, rel)
                if f.is_dir():
                    import io as _io
                    import zipfile as _zf
                    buf = _io.BytesIO()
                    with _zf.ZipFile(buf, "w", _zf.ZIP_DEFLATED) as z:
                        for x in f.rglob("*"):
                            if x.is_file():
                                z.write(x, x.relative_to(f.parent))
                    from urllib.parse import quote
                    return self._send(200, buf.getvalue(), "application/zip",
                                      {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(f.name)}.zip"})
                if not f.exists():
                    return self._send(404, {"error": "no file"})
                ctype = {".pdf": "application/pdf", ".json": "application/json", ".txt": "text/plain; charset=utf-8",
                         ".jpg": "image/jpeg", ".png": "image/png"}.get(
                    f.suffix.lower(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                from urllib.parse import quote
                return self._send(200, f.read_bytes(), ctype,
                                  {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(f.name)}"})
            return self._send(404, {"error": "unknown"})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
        except Exception as e:
            print(f"[오류] {method} {self.path}\n{traceback.format_exc()}")
            try:
                return self._send(400, {"error": str(e)})
            except OSError:
                return

    def _tracked(self, method):
        """v13.4 progress: every API call with an X-Op-Id header is timed; long ones report % (prog())."""
        oid = self.headers.get("X-Op-Id")
        u = urlparse(self.path)
        parts = [unquote(p) for p in u.path.strip("/").split("/") if p]
        if not oid or parts[:2] == ["api", "progress"]:
            return self._route(method)
        key = method + " " + (parts[3] if len(parts) > 3 and parts[1] == "p" else "/".join(parts[1:2]))
        if len(parts) > 4 and parts[1] == "p" and parts[3] in ("twin", "ai", "plot", "cable", "loop"):
            key += "/" + parts[4]
        PROG[oid] = {"key": key, "t0": time.time(), "pct": None, "msg": "", "expect": TIMING.get(key)}
        _TL.oid = oid
        try:
            self._route(method)
        finally:
            dt = time.time() - PROG[oid]["t0"]
            if dt > 0.3:
                old = TIMING.get(key)
                TIMING[key] = round(dt if old is None else 0.6 * old + 0.4 * dt, 2)
                _save_timing()
            PROG[oid].update(done=True, pct=100)
            _TL.oid = None
            for k in [k for k, v in PROG.items() if v.get("done") and time.time() - v["t0"] > 120]:
                PROG.pop(k, None)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/api/progress":
            oid = parse_qs(u.query).get("id", [""])[0]
            x = PROG.get(oid) or {}
            return self._send(200, {"pct": x.get("pct"), "msg": x.get("msg", ""), "expect": x.get("expect"), "key": x.get("key"),
                                    "elapsed": round(time.time() - x["t0"], 1) if x else 0, "done": bool(x.get("done"))})
        self._tracked("GET")

    def do_POST(self):
        self._tracked("POST")


def _app_browser():
    """Edge (or Chrome) for an app window: no address bar / tabs, own icon and title. Windows paths first."""
    import shutil as _sh
    cands = []
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base:
            cands += [Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                      Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"]
    for c in cands:
        if c.exists():
            return str(c)
    for n in ("msedge", "microsoft-edge", "google-chrome", "chromium", "chromium-browser"):
        if _sh.which(n):
            return _sh.which(n)
    return None


SRV = None


def _shutdown(delay: float = 0.3, why: str = ""):
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] 프로그램 종료 - {why or '이유 없음'}")   # v13.19: every stop leaves its reason in _app.log
    threading.Timer(delay, lambda: SRV and SRV.shutdown()).start()


def open_app_window(url: str) -> bool:
    """v13.4 app mode: a separate browser profile so the window is its own process; closing it ends the program."""
    import subprocess
    exe = _app_browser()
    if not exe or os.environ.get("PID_IO_BROWSER") == "default":
        webbrowser.open(url)
        return False
    prof = HOME / "_appwin"
    prof.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.Popen([exe, f"--app={url}", f"--user-data-dir={prof}", "--window-size=1600,1000",
                                 "--no-first-run", "--no-default-browser-check", "--disable-features=Translate",
                                 "--disable-extensions", "--disable-sync"])   # v13.18: no extension welcome pages (e.g. Listly) in the app window
    except Exception:                                      # noqa: BLE001
        webbrowser.open(url)
        return False

    def watch():
        # v13.19: the Edge process we started can end while the window is still open (Edge restarts or hands the window to
        # another process, a download, an update). Stopping right then cut the program off mid-work ("Failed to fetch" on
        # every click). Now: when that process ends, stop only if no window has pinged for 150 s (the page pings every 20 s, once a minute when minimised).
        t0 = time.time()
        proc.wait()
        if time.time() - t0 < 5:                           # handed over to an already running instance: keep serving
            return
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] 앱 창 프로세스가 끝남 - 창이 남아 있으면 계속 실행 (2분 30초 동안 창 응답 없으면 종료)")
        while True:
            time.sleep(10)
            if time.time() - LAST_PING[0] > 150:   # minimised windows ping only once a minute
                _shutdown(0.1, "창을 닫음 (2분 30초 동안 창 응답 없음)")
                return
    threading.Thread(target=watch, daemon=True).start()
    return True


LAST_PING = [time.time()]


def main(port: int = 8765, open_browser: bool = True):
    global SRV
    HOME.mkdir(parents=True, exist_ok=True)
    try:
        SRV = srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    except OSError:                                        # already running: just show the window again
        if open_browser:
            open_app_window(f"http://127.0.0.1:{port}/")
        return
    url = f"http://127.0.0.1:{port}/"
    print(f"계장 개념설계 IO 산출 - {url}  (프로젝트 폴더: {HOME})  종료: Ctrl+C 또는 창 닫기")
    print("글꼴: " + (", ".join(f"{k}={v}" for k, v in FONTS.items()) if FONTS else
                      "현대하모니 파일을 찾지 못함 → 맑은 고딕 (fonts 폴더에 ttf/otf를 넣으면 적용)"))
    if open_browser:
        threading.Timer(0.6, lambda: open_app_window(url)).start()
    if os.environ.get("PID_IO_NOCONSOLE"):                # no console to close: stop when no window has pinged for 10 min
        def idle():
            while True:
                time.sleep(30)
                if time.time() - LAST_PING[0] > 600:
                    _shutdown(0, "10분 동안 열린 창 없음")
                    return
        threading.Thread(target=idle, daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
