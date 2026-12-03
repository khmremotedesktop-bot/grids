"""Scan a bid package: every file (also inside zip / 7z / rar, nested) -> one line in scan.jsonl.

Read only. The original folder is never changed. Results go to the output folder:

  scan.jsonl          one JSON record per file (see readers.py for the fields, plus the ones below)
  scan_info.json      root folder, time, counts, program version
  보내기_스캔요약.zip  scan.jsonl + scan_info.json compressed: the file to send for development

Record fields added here:
  id, src (path relative to the root; archive members as 'a.zip!/b/c.pdf'), name, ext, size, mtime,
  sha1, dup_of (id of the first identical file), arc (True for archive members),
  cands [[docno, source]], page_nos [[page, docno]] (only where the number changes), kw {term: count}

Interrupted scans continue where they stopped (records with the same src / size / mtime are reused).
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from . import __version__, docno, readers
from .terms import all_terms, matcher

MAX_MEMBER = 800 * 1024 * 1024     # archive members larger than this are listed, not read
SKIP_NAMES = {"thumbs.db", "desktop.ini", ".ds_store"}


def _say(msg: str):
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:
        print(msg.encode("ascii", "replace").decode(), flush=True)


def longpath(p, force: bool = False) -> Path:
    r"""Windows refuses paths over 260 characters unless they carry the \\?\ prefix (deep bid package folders)."""
    p = Path(p)
    if os.name != "nt":
        return p
    s = str(p.absolute())
    if (len(s) < 240 and not force) or s.startswith("\\\\?\\"):
        return p
    return Path("\\\\?\\UNC\\" + s[2:] if s.startswith("\\\\") else "\\\\?\\" + s)


def _sha1_path(p: Path) -> str:
    h = hashlib.sha1()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def zip_name(info: zipfile.ZipInfo) -> str:
    """Korean file names in zips made on Windows are CP949 without the UTF-8 flag."""
    if info.flag_bits & 0x800:
        return info.filename
    raw = info.filename.encode("cp437", "replace")
    for enc in ("utf-8", "cp949"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return info.filename


def seven_zip() -> str:
    for c in ("7z", "7za", r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe"):
        p = shutil.which(c) or (c if os.path.isfile(c) else None)
        if p:
            return p
    return ""


class Scanner:
    def __init__(self, root: Path, out: Path, codes: dict, deep: bool = False, resume: bool = True):
        self.root, self.out, self.codes, self.deep = Path(root), Path(out), codes, deep
        self.match = matcher(all_terms(codes))
        self.records: list[dict] = []
        self.by_sha: dict[str, int] = {}
        self.prev: dict[tuple, dict] = {}
        self.t0 = time.time()
        self.bytes = 0
        # an interrupted scan leaves scan.jsonl.part: both are reused
        for fn in ("scan.jsonl", "scan.jsonl.part") if resume else ():
            if (self.out / fn).exists():
                for line in (self.out / fn).read_text(encoding="utf-8").splitlines():
                    try:
                        r = json.loads(line)
                        self.prev[(r["src"], r["size"], r["mtime"])] = r
                    except (ValueError, KeyError):
                        pass

    # ------------------------------------------------------------ walking

    def run(self) -> list[dict]:
        self.out.mkdir(parents=True, exist_ok=True)
        files = []
        walk_root = longpath(self.root, force=True)     # walk with the long-path prefix on Windows
        skip = longpath(self.out, force=True).resolve()
        for dp, dns, fns in os.walk(walk_root):
            dns[:] = sorted(d for d in dns if Path(dp, d).resolve() != skip)
            for fn in sorted(fns):
                if fn.lower() in SKIP_NAMES or fn.startswith("~$"):
                    continue
                files.append(Path(dp, fn))
        _say(f"파일 {len(files):,}개 찾음. 읽기 시작 (원본은 건드리지 않습니다).")
        self.fh = open(self.out / "scan.jsonl.part", "w", encoding="utf-8")
        try:
            for i, p in enumerate(files, 1):
                rel = p.relative_to(walk_root).as_posix()
                try:
                    st = p.stat()
                except OSError as e:
                    self._emit(self._stub(rel, p.name, 0, 0, "broken", f"파일 정보를 읽을 수 없습니다: {e}"))
                    continue
                self._file(rel, p.name, st.st_size, int(st.st_mtime), path=p)
                if i % 25 == 0 or i == len(files):
                    el = time.time() - self.t0
                    _say(f"  {i:,}/{len(files):,} 파일 · 기록 {len(self.records):,}건 · {self.bytes / 1e9:.2f} GB · {el:.0f}초")
        finally:
            self.fh.close()
        os.replace(self.out / "scan.jsonl.part", self.out / "scan.jsonl")
        self._info()
        return self.records

    def _stub(self, src, name, size, mtime, status="ok", note="") -> dict:
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        r = readers._base(readers.kind_of(ext))
        r.update({"src": src, "name": name, "ext": ext, "size": size, "mtime": mtime, "sha1": "", "dup_of": None,
                  "arc": "!/" in src, "cands": [], "page_nos": [], "kw": {}, "status": status, "note": note})
        return r

    def _emit(self, r: dict):
        r["id"] = len(self.records) + 1
        r.pop("body", None)
        r.pop("page_ids", None)
        self.records.append(r)
        self.fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        self.fh.flush()

    def _file(self, src: str, name: str, size: int, mtime: int, path: Path | None = None, data: bytes | None = None):
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        old = self.prev.get((src, size, mtime))
        if old and old.get("sha1") and readers.kind_of(ext) != "archive":
            r = dict(old)
            r["dup_of"] = self.by_sha.get(r["sha1"])
            if r["dup_of"] is None:
                self.by_sha[r["sha1"]] = len(self.records) + 1
            self.bytes += size
            self._emit(r)
            return
        r = self._stub(src, name, size, mtime)
        try:
            r["sha1"] = hashlib.sha1(data).hexdigest() if data is not None else _sha1_path(path)
        except OSError as e:
            r.update(status="broken", note=f"파일을 읽을 수 없습니다 (열려 있거나 권한 없음): {str(e)[:80]}")
            self._emit(r)
            return
        self.bytes += size
        first = self.by_sha.get(r["sha1"])
        if first is not None:
            base = self.records[first - 1]
            for k in ("kind", "status", "note", "pages", "paper", "meta", "head", "tblock", "big", "cands", "page_nos", "kw"):
                r[k] = base[k]
            r["dup_of"] = first
            self._emit(r)
            return
        self.by_sha[r["sha1"]] = len(self.records) + 1
        if readers.kind_of(ext) == "archive":
            r["status"] = "ok"
            r["note"] = "압축 파일 - 안의 파일을 하나씩 따로 기록했습니다."
            self._emit(r)
            self._archive(src, name, ext, path, data)
            return
        info = readers.read(name, ext, data=data, path=path, deep=self.deep)
        r.update(info)
        self._enrich(r, info)
        self._emit(r)

    def _enrich(self, r: dict, info: dict):
        stem = r["name"].rsplit(".", 1)[0]
        cands = [(c, "파일명") for c in docno.candidates(stem, 4)]
        cands += [(c, "속성") for c in docno.candidates(info.get("meta", ""), 3)]
        cands += [(c, "타이틀블록") for c in docno.candidates(info.get("tblock", ""), 6)]
        head = info.get("head", "")
        head = head[:600].rsplit(" ", 1)[0] if len(head) > 600 else head      # never cut a number in half
        cands += [(c, "표지") for c in docno.candidates(" ".join(info.get("big", [])) + " " + head, 6)]
        seen, out = set(), []
        for c, s in cands:
            if c not in seen:
                seen.add(c)
                out.append([c, s])
        r["cands"] = out[:14]
        # per-page document numbers (bundled PDFs): keep only where the first number on the page changes
        pn, last = [], None
        for page, txt in info.get("page_ids", []):
            c = docno.candidates(txt, 2)
            first = c[0] if c else ""
            if first and first != last:
                pn.append([page, first])
                last = first
        r["page_nos"] = pn if len(pn) > 1 else []
        kw = self.match.count(" ".join([info.get("body", ""), info.get("tblock", "")]))
        r["kw"] = dict(kw.most_common(80))

    # ------------------------------------------------------------ archives

    def _archive(self, src: str, name: str, ext: str, path: Path | None, data: bytes | None):
        if ext == "zip":
            try:
                zf = zipfile.ZipFile(io.BytesIO(data) if data is not None else path)
            except (zipfile.BadZipFile, OSError) as e:
                self.records[-1].update(status="broken", note=f"압축을 열 수 없습니다: {str(e)[:80]}")
                return
            with zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    nm = zip_name(info)
                    base = nm.rsplit("/", 1)[-1]
                    if base.lower() in SKIP_NAMES or base.startswith("~$"):
                        continue
                    msrc = f"{src}!/{nm}"
                    mt = int(time.mktime(info.date_time + (0, 0, -1))) if info.date_time[0] >= 1980 else 0
                    if info.flag_bits & 0x1:
                        self._emit(self._stub(msrc, base, info.file_size, mt, "encrypted", "암호가 걸린 압축 안의 파일입니다."))
                        continue
                    if info.file_size > MAX_MEMBER:
                        self._emit(self._stub(msrc, base, info.file_size, mt, "unsupported",
                                              "압축 안의 파일이 너무 커서(800 MB 초과) 이름으로만 분류합니다."))
                        continue
                    try:
                        b = zf.read(info)
                    except Exception as e:
                        self._emit(self._stub(msrc, base, info.file_size, mt, "broken", f"압축에서 꺼낼 수 없습니다: {str(e)[:80]}"))
                        continue
                    self._file(msrc, base, len(b), mt, data=b)
            return
        exe = seven_zip()
        if not exe:
            self.records[-1].update(status="unsupported", note=f"{ext} 압축은 7-Zip이 있어야 풉니다 (7-Zip 설치 후 다시 스캔).")
            return
        tmp = Path(tempfile.mkdtemp(prefix="bid_index_", dir=self.out))
        try:
            arc = path
            if data is not None:
                arc = tmp / f"_arc.{ext}"
                arc.write_bytes(data)
            res = subprocess.run([exe, "x", "-y", "-p-", f"-o{tmp / 'x'}", str(arc)], capture_output=True)
            if res.returncode not in (0, 1):
                self.records[-1].update(status="broken", note="7-Zip으로 풀 수 없습니다 (손상 또는 암호).")
                return
            for dp, _, fns in os.walk(tmp / "x"):
                for fn in sorted(fns):
                    p = Path(dp, fn)
                    rel = p.relative_to(tmp / "x").as_posix()
                    st = p.stat()
                    self._file(f"{src}!/{rel}", fn, st.st_size, int(st.st_mtime), data=p.read_bytes())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # ------------------------------------------------------------ summary

    def _info(self):
        from collections import Counter
        st = Counter(r["status"] for r in self.records)
        kinds = Counter(r["kind"] for r in self.records)
        info = {"root": str(self.root.resolve()), "scanned": time.strftime("%Y-%m-%d %H:%M"), "version": __version__,
                "files": len(self.records), "bytes": sum(r["size"] for r in self.records if not r["arc"]),
                "duplicates": sum(1 for r in self.records if r["dup_of"]), "status": dict(st), "kinds": dict(kinds),
                "seconds": round(time.time() - self.t0), "deep": self.deep}
        (self.out / "scan_info.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
        with zipfile.ZipFile(self.out / "보내기_스캔요약.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            z.write(self.out / "scan.jsonl", "scan.jsonl")
            z.write(self.out / "scan_info.json", "scan_info.json")
        size = (self.out / "보내기_스캔요약.zip").stat().st_size
        _say(f"끝. 기록 {info['files']:,}건 (중복 {info['duplicates']:,}) · 상태 {dict(st)} · {info['seconds']}초")
        _say(f"보낼 파일: {self.out / '보내기_스캔요약.zip'} ({size / 1e6:.1f} MB)")


def from_list(list_file: Path, out: Path, codes: dict) -> Path:
    """Records from a plain file list ('dir /s /b > 목록.txt' on Windows): names only, no content.
    Lets the numbering patterns and name-based classification be checked before the real scan runs.
    Folders are recognised as lines that are the parent of another line."""
    raw = Path(list_file).read_bytes()
    text = None
    for enc in ("utf-16", "utf-8-sig", "cp949") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp949", "utf-16"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    lines = [x.strip().strip('"') for x in (text or raw.decode("latin-1")).splitlines() if x.strip()]
    lines = [x.replace("\\", "/") for x in lines]
    parents = {x.rsplit("/", 1)[0] for x in lines if "/" in x}
    files = [x for x in lines if x not in parents and x.rsplit("/", 1)[-1].lower() not in SKIP_NAMES
             and not x.rsplit("/", 1)[-1].startswith("~$")]
    root = os.path.commonpath(files) if len(files) > 1 else (files[0].rsplit("/", 1)[0] if files else "")
    if root in files:
        root = root.rsplit("/", 1)[0]
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    sc = Scanner.__new__(Scanner)
    sc.records, sc.out, sc.t0, sc.root = [], out, time.time(), Path(root)
    sc.fh = open(out / "scan.jsonl", "w", encoding="utf-8")
    try:
        for f in files:
            rel = f[len(root):].lstrip("/") if root else f
            name = rel.rsplit("/", 1)[-1]
            r = sc._stub(rel, name, 0, 0, "unsupported", "파일 목록만 받음 (내용은 회사 PC에서 스캔)")
            r["sha1"] = hashlib.sha1(rel.encode()).hexdigest()
            stem = name.rsplit(".", 1)[0]
            r["cands"] = [[c, "파일명"] for c in docno.candidates(stem, 4)]
            sc._emit(r)
    finally:
        sc.fh.close()
    info = {"root": root, "scanned": time.strftime("%Y-%m-%d %H:%M") + " (파일 목록만)", "version": __version__,
            "files": len(sc.records), "bytes": 0, "duplicates": 0, "status": {"unsupported": len(sc.records)},
            "kinds": {}, "seconds": 0, "deep": False, "from_list": str(list_file)}
    (out / "scan_info.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    _say(f"목록에서 파일 {len(sc.records):,}개 (폴더 {len(parents):,}개 제외). 공통 상위 폴더: {root}")
    return out


def load(out: Path) -> tuple[list[dict], dict]:
    out = Path(out)
    recs = [json.loads(x) for x in (out / "scan.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    info = json.loads((out / "scan_info.json").read_text(encoding="utf-8")) if (out / "scan_info.json").exists() else {}
    return recs, info


def unpack_sent(zip_path: Path, out: Path) -> Path:
    """Open a '보내기_스캔요약.zip' someone sent: extract it into out (for index / development)."""
    out.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(out)
    return out


if __name__ == "__main__":
    sys.exit("python -m bid_index scan <폴더> 로 실행하세요.")
