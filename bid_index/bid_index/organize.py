"""Folder plan (folders.yaml rules) and copying files into the sorted tree.

The original bid package is never moved or changed. 'apply' copies (or hard-links) each original once into
its folder. Archive members are extracted straight to their target. Duplicates are not copied again.
A '정리_기록.csv' next to the tree lists target <- source for every file, so the copy can be checked or undone
(delete the tree; the originals are untouched).
"""
from __future__ import annotations

import csv
import io
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from .scan import longpath, seven_zip, zip_name

STATUS_KO = {"ok": "정상", "scanned": "스캔본", "protected": "보안", "encrypted": "암호", "broken": "손상·오류",
             "unsupported": "이름만", "empty": "빈 파일"}
BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe(name: str) -> str:
    n = BAD.sub("_", name).strip(" .")
    return n or "_"


def _match(rule: dict, c: dict) -> bool:
    """All 'when' keys must match; any matching 'when_not' key rejects the rule."""
    for k, vals in (rule.get("when") or {}).items():
        if c.get(k) not in (vals if isinstance(vals, list) else [vals]):
            return False
    for k, vals in (rule.get("when_not") or {}).items():
        if (c.get(k) or "") in (vals if isinstance(vals, list) else [vals]):
            return False
    return True


def assign(items: list[dict], folders: dict, codes: dict) -> None:
    """Fill c['folder'] for every item (people's folder overrides win)."""
    dname = {k: v.get("name", k) for k, v in codes.get("disciplines", {}).items()}
    tname = {k: v.get("name", k) for k, v in codes.get("doctypes", {}).items()}
    keep = folders.get("keep_source_tree", False)
    for c in items:
        if c.get("dup_of") or c["kind"] == "archive":
            c["folder"] = ""
            continue
        if "folder" in c.get("edited", []) and c.get("folder"):
            continue
        for rule in folders.get("folders", []):
            if _match(rule, c):
                path = rule["path"].format(discipline=dname.get(c["discipline"], "공종미상"),
                                           doctype=tname.get(c["doctype"], "종류미상"), status=STATUS_KO.get(c["status"], c["status"]),
                                           relevance=c["relevance"])
                if keep:
                    sub = "/".join(c["src"].replace("!/", "/").split("/")[:-1])
                    path = f"{path}/{sub}" if sub else path
                c["folder"] = "/".join(safe(p) for p in path.split("/") if p)
                break
        else:
            c["folder"] = "99_미분류"


def target_name(c: dict, used: set) -> str:
    base = safe(c["name"])
    stem, ext = (base.rsplit(".", 1) + [""])[:2] if "." in base else (base, "")
    key = f"{c['folder']}/{base}".lower()
    n = 2
    while key in used:
        base = f"{stem} ({n}).{ext}" if ext else f"{stem} ({n})"
        key = f"{c['folder']}/{base}".lower()
        n += 1
    used.add(key)
    return base


def apply(items: list[dict], root: Path, dest: Path, mode: str = "copy", log=print) -> Path:
    """Copy every original (not duplicates) into dest/<folder>/<name>. mode: copy | link (hard link, same drive)."""
    root, dest = Path(root), Path(dest)
    if dest.resolve() == root.resolve() or root.resolve() in dest.resolve().parents:
        raise ValueError("정리 폴더를 원본 폴더 안에 만들 수 없습니다. 다른 위치를 고르세요.")
    dest.mkdir(parents=True, exist_ok=True)
    used: set = set()
    rows = []
    opened: dict[str, zipfile.ZipFile] = {}
    extracted: dict[str, Path] = {}
    tmp = Path(tempfile.mkdtemp(prefix="bid_index_org_"))
    todo = [c for c in items if not c.get("dup_of") and c.get("folder") and c["kind"] != "archive"]
    try:
        for i, c in enumerate(todo, 1):
            name = target_name(c, used)
            out = longpath(dest / c["folder"] / name)
            c["target"] = f"{c['folder']}/{name}"
            out.parent.mkdir(parents=True, exist_ok=True)
            how = "복사"
            try:
                if "!/" not in c["src"]:
                    src = longpath(root / c["src"])
                    if mode == "link":
                        try:
                            if out.exists():
                                out.unlink()
                            os.link(src, out)
                            how = "하드링크"
                        except OSError:
                            shutil.copy2(src, out)
                    else:
                        shutil.copy2(src, out)
                else:
                    _extract(root, c["src"], out, opened, extracted, tmp)
                    how = "압축에서 꺼냄"
                rows.append([c["folder"] + "/" + name, c["src"], how, c["docno"], c["relevance"], c["discipline"], c["doctype"]])
            except Exception as e:
                rows.append([c["folder"] + "/" + name, c["src"], f"실패: {e}", c["docno"], c["relevance"], c["discipline"], c["doctype"]])
            if i % 50 == 0 or i == len(todo):
                log(f"  정리 {i:,}/{len(todo):,}")
    finally:
        for z in opened.values():
            z.close()
        shutil.rmtree(tmp, ignore_errors=True)
    rec = dest / "정리_기록.csv"
    with open(rec, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["정리 위치", "원본 위치", "방법", "문서번호", "계장관련도", "공종", "문서종류"])
        w.writerows(rows)
    return rec


def _extract(root: Path, src: str, out: Path, opened: dict, extracted: dict, tmp: Path):
    """src = 'a.zip!/b/c.zip!/d.pdf' -> bytes of the innermost member written to out."""
    parts = src.split("!/")
    outer = longpath(root / parts[0])
    data = None
    for depth, member in enumerate(parts[1:], 1):
        arc_key = "!/".join(parts[:depth])
        ext = parts[depth - 1].rsplit(".", 1)[-1].lower()
        if ext == "zip":
            z = opened.get(arc_key)
            if z is None:
                z = zipfile.ZipFile(io.BytesIO(data) if data is not None else outer)
                opened[arc_key] = z
            names = {zip_name(i): i for i in z.infolist()}
            data = z.read(names[member])
        else:
            d = extracted.get(arc_key)
            if d is None:
                arc = outer
                if data is not None:
                    arc = tmp / f"a{len(extracted)}.{ext}"
                    arc.write_bytes(data)
                d = tmp / f"x{len(extracted)}"
                subprocess.run([seven_zip(), "x", "-y", "-p-", f"-o{d}", str(arc)], capture_output=True, check=False)
                extracted[arc_key] = d
            data = (d / member).read_bytes()
    out.write_bytes(data)
