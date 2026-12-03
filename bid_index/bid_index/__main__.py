"""Command line.

  python -m bid_index scan  <입찰도서 폴더> [--out 결과폴더] [--deep]
  python -m bid_index index <결과폴더>                       (scan 결과 → 분류 → 인덱스 엑셀, 고친 값 반영)
  python -m bid_index organize <결과폴더> --to <정리폴더> [--link]
  python -m bid_index all   <입찰도서 폴더> [--out 결과폴더] [--to 정리폴더]
  python -m bid_index open-sent <보내기_스캔요약.zip> --out <결과폴더>   (받은 스캔 요약으로 index 돌리기)
  python -m bid_index from-list <목록.txt> --out <결과폴더>              ('dir /s /b' 목록만으로 미리 분류)

결과폴더 기본값: 입찰도서 폴더 옆 '<폴더이름>_인덱스'.
"""
from __future__ import annotations

import argparse
import re
import json
import sys
import time
from pathlib import Path

import yaml

from . import __version__, classify, export, organize, scan

HERE = Path(__file__).resolve().parent.parent
PROTO = HERE / "protocols"

PROJECT_TEMPLATE = """# 이 프로젝트만의 설정 (비워 두면 기본 규칙만 씀)
#
# docno_regex: 문서번호를 직접 지정할 때 (이름 붙은 그룹 disc / type / seq). 비우면 자동으로 찾은 패턴을 씀.
#   예) docno_regex: '^(?P<project>\\w+)-(?P<disc>[A-Z]+)-(?P<type>[A-Z]+)-(?P<seq>\\d+)'
docno_regex: ''

# code_map: 문서번호 코드 → 공종 / 문서 종류 (codes.yaml의 키). 사람이 같은 코드를 두 번 이상 같은 값으로 고치면
#           프로그램이 여기에 자동으로 적어 넣습니다 (learned 표시).
code_map:
  disc: {}
  type: {}
"""


def _say(m):
    scan._say(m)


def load_codes(path: Path | None = None) -> dict:
    with open(path or PROTO / "codes.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_folders(path: Path | None = None) -> dict:
    with open(path or PROTO / "folders.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def default_out(src: Path) -> Path:
    src = Path(src).resolve()
    return src.parent / f"{src.name}_인덱스"


def cmd_scan(src: Path, out: Path | None, deep: bool, fresh: bool) -> Path:
    src = Path(src)
    if not src.is_dir():
        sys.exit(f"폴더가 아닙니다: {src}")
    out = Path(out) if out else default_out(src)
    scan.Scanner(src, out, load_codes(), deep=deep, resume=not fresh).run()
    return out


def _project(out: Path) -> dict:
    p = out / "project.yaml"
    if not p.exists():
        p.write_text(PROJECT_TEMPLATE, encoding="utf-8")
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {}


def _save_learned(out: Path, learned: dict) -> dict:
    """Add learned codes to project.yaml (never overwrite a code a person wrote there)."""
    p = out / "project.yaml"
    proj = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    cm = proj.setdefault("code_map", {}) or {}
    proj["code_map"] = cm
    added = {}
    for fld in ("disc", "type"):
        cur = cm.get(fld) or {}
        for code, k in learned.get(fld, {}).items():
            if code not in cur:
                cur[code] = k
                added[code] = k
        cm[fld] = cur
    if added:
        text = p.read_text(encoding="utf-8")
        m = re.search(r"^code_map:", text, re.M)
        head = text[:m.start()] if m else text.rstrip() + "\n\n"
        body = yaml.safe_dump({"code_map": cm}, allow_unicode=True, sort_keys=False)
        p.write_text(head + body.replace("code_map:\n", "code_map:   # learned: 사람이 고친 것에서 배움\n", 1), encoding="utf-8")
    return added


def cmd_index(out: Path, root: Path | None = None, dest: Path | None = None, items_hook=None) -> tuple[Path, list]:
    out = Path(out)
    recs, info = scan.load(out)
    codes = load_codes()
    folders = load_folders(out / "folders.yaml" if (out / "folders.yaml").exists() else None)
    proj = _project(out)
    xlsx = out / "입찰도서_인덱스.xlsx"
    ov_path = out / "overrides.json"
    overrides = json.loads(ov_path.read_text(encoding="utf-8")) if ov_path.exists() else {}
    if xlsx.exists():
        try:
            overrides = export.read_edits(xlsx, codes)
            _say(f"인덱스 엑셀의 '수정_' 열에서 고친 값 {len(overrides):,}건을 읽었습니다.")
        except Exception as e:
            _say(f"[주의] 지난 인덱스 엑셀을 읽지 못해 overrides.json을 씁니다: {e}")
    ov_path.write_text(json.dumps(overrides, ensure_ascii=False, indent=1), encoding="utf-8")

    cl = classify.Classifier(codes, proj)
    pats = cl.learn_numbers(recs)
    items = cl.run(recs, overrides)
    learned = classify.learn_codes(items)
    added = _save_learned(out, learned) if (learned["disc"] or learned["type"]) else {}
    if added:
        _say(f"고친 값에서 문서번호 코드 {len(added)}개를 배웠습니다: {added} → 다시 분류합니다.")
        cl = classify.Classifier(codes, _project(out))
        cl.patterns = pats
        items = cl.run(recs, overrides)
    for c in items:
        c["override"] = overrides.get(c.get("sha1") or "") or overrides.get(c["src"]) or {}
    organize.assign(items, folders, codes)
    if items_hook:
        items_hook(items)
    root = Path(root) if root else (Path(info["root"]) if info.get("root") else None)
    try:
        export.write(items, pats, codes, xlsx, info, root=root, dest=dest, learned=(proj.get("code_map") or {}))
    except PermissionError:
        xlsx = out / f"입찰도서_인덱스_{time.strftime('%H%M%S')}.xlsx"
        export.write(items, pats, codes, xlsx, info, root=root, dest=dest, learned=(proj.get("code_map") or {}))
        _say("[주의] 인덱스 엑셀이 열려 있어 새 이름으로 저장했습니다. 고친 값은 원래 파일에서 읽었습니다.")
    (out / "index.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    s = classify.summary(items)
    _say(f"인덱스: {xlsx}")
    _say("  계장 관련도 " + " · ".join(f"{k} {s['relevance'].get(k, 0):,}" for k in ("핵심", "관련", "참고", "무관"))
         + f" · 확인필요 {s['review']:,}")
    if pats:
        _say("  문서번호 패턴: " + " / ".join(f"{p['example']} ({p['count']:,}개)" for p in pats[:3]))
    return xlsx, items


def cmd_organize(out: Path, dest: Path, link: bool) -> Path:
    out = Path(out)
    recs, info = scan.load(out)
    root = Path(info["root"])
    holder = {}

    def hook(items):
        holder["items"] = items

    cmd_index(out, items_hook=hook)
    items = holder["items"]
    _say(f"정리 폴더에 {'하드링크' if link else '복사'}합니다: {dest}")
    rec = organize.apply(items, root, Path(dest), "link" if link else "copy", log=_say)
    # write the index again inside the sorted tree, links pointing at the sorted copies
    codes = load_codes()
    pats = classify.Classifier(codes, _project(out)).learn_numbers(recs)
    export.write(items, pats, codes, Path(dest) / "입찰도서_인덱스.xlsx", info, root=root, dest=Path(dest))
    _say(f"끝. 정리 기록: {rec}")
    return rec


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(prog="bid_index", description=f"입찰도서 정리 · 인덱스 v{__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("scan", help="입찰도서 폴더 읽기 (원본은 그대로)")
    a.add_argument("src")
    a.add_argument("--out")
    a.add_argument("--deep", action="store_true", help="PDF 전체 쪽 · 엑셀 전체 행까지 키워드를 셈 (느림)")
    a.add_argument("--fresh", action="store_true", help="이어하기 없이 처음부터")
    a = sub.add_parser("index", help="분류 + 인덱스 엑셀")
    a.add_argument("out")
    a = sub.add_parser("organize", help="정리 폴더로 복사")
    a.add_argument("out")
    a.add_argument("--to", help="기본: 원본 폴더 옆 '<폴더이름>_정리'")
    a.add_argument("--link", action="store_true", help="복사 대신 하드링크 (같은 드라이브, 용량 안 늘어남)")
    a = sub.add_parser("all", help="scan + index (+ organize)")
    a.add_argument("src")
    a.add_argument("--out")
    a.add_argument("--to")
    a.add_argument("--link", action="store_true")
    a.add_argument("--deep", action="store_true")
    a = sub.add_parser("from-list", help="'dir /s /b' 파일 목록만으로 미리 분류 (내용 없이 이름만)")
    a.add_argument("list")
    a.add_argument("--out", required=True)
    a = sub.add_parser("open-sent", help="받은 '보내기_스캔요약.zip'으로 인덱스 만들기")
    a.add_argument("zip")
    a.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    if args.cmd == "scan":
        cmd_scan(Path(args.src), args.out, args.deep, args.fresh)
    elif args.cmd == "index":
        cmd_index(Path(args.out))
    elif args.cmd == "organize":
        to = args.to
        if not to:
            _recs, info = scan.load(Path(args.out))
            r = Path(info["root"])
            to = r.parent / f"{r.name}_정리"
        cmd_organize(Path(args.out), Path(to), args.link)
    elif args.cmd == "all":
        out = cmd_scan(Path(args.src), args.out, args.deep, False)
        if args.to:
            cmd_organize(out, Path(args.to), args.link)
        else:
            cmd_index(out)
    elif args.cmd == "from-list":
        scan.from_list(Path(args.list), Path(args.out), load_codes())
        cmd_index(Path(args.out))
    elif args.cmd == "open-sent":
        out = scan.unpack_sent(Path(args.zip), Path(args.out))
        cmd_index(out)


if __name__ == "__main__":
    main()
