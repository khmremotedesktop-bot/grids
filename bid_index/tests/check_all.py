"""End-to-end check on the two fake bid packages. Prints PASS / FAIL per item, exit code = number of FAILs.

  python tests/check_all.py
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import make_fixture  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from bid_index.__main__ import main  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  -> {detail}"))
    if not ok:
        FAILS.append(name)


def tree_hash(root: Path) -> str:
    h = hashlib.sha1()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(root).as_posix().encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def by_doc(items, dn):
    return next((c for c in items if c["docno"] == dn and not c.get("dup_of")), None)


def check_patterns():
    """Pattern roles must not depend on package size (bug found with 2,000 files: codes taken as 'project')."""
    import random
    import yaml
    from bid_index import docno
    codes = yaml.safe_load((HERE.parent / "protocols" / "codes.yaml").read_text(encoding="utf-8"))
    random.seed(7)
    for n in (30, 300, 3000):
        nums = [f"BIG-{random.choice(['IN', 'EL', 'ME', 'CV', 'GN', 'PR'])}-{random.choice(['SP', 'DS', 'DW', 'PRC', 'PID'])}-{i:05d}"
                for i in range(n)]
        p = docno.learn(nums, codes)[0]
        roles = [f["role"] for f in p["fields"]]
        check(f"번호 패턴 자리 찾기 ({n:,}개)", roles == ["project", "disc", "type", "seq"], roles)


def run():
    check_patterns()
    tmp = Path(tempfile.mkdtemp(prefix="bid_index_check_"))
    try:
        A = make_fixture.make_alpha(tmp)
        B = make_fixture.make_beta(tmp)
        before = tree_hash(A)

        # ---------------------------------------------------------------- Alpha: scan + index
        main(["all", str(A), "--out", str(tmp / "oa")])
        recs = [json.loads(x) for x in (tmp / "oa" / "scan.jsonl").read_text(encoding="utf-8").splitlines()]
        items = json.loads((tmp / "oa" / "index.json").read_text(encoding="utf-8"))
        st = {r["name"]: r["status"] for r in recs}
        check("Thumbs.db 건너뜀", "Thumbs.db" not in st)
        check("압축 안 CP949 한글 이름", any("계장_표준도면_XYZ-IN-SD-0001.pdf" in r["src"] for r in recs), [r["src"] for r in recs if "!/" in r["src"]])
        check("압축 속 압축까지 읽음", any(r["src"].count("!/") == 2 for r in recs))
        check("암호 PDF = encrypted", st.get("XYZ-IN-SP-0009 Analyzer Specification.pdf") == "encrypted", st)
        check("AIP 표지 PDF = protected", st.get("XYZ-IN-SP-0010 Metering Specification.pdf") == "protected")
        check("회사 DRM(Fasoo) 엑셀 = protected", st.get("XYZ-IN-LI-0002 IO List.xlsx") == "protected")
        check("스캔 PDF = scanned", st.get("old_drawing_scan.pdf") == "scanned")
        check("DWG = 이름만", st.get("XYZ-EL-DW-0001 Single Line Diagram.dwg") == "unsupported")
        dup = [r for r in recs if r["name"] == "copy of spec.pdf"][0]
        check("중복 파일 표시", bool(dup["dup_of"]))
        check("보내기 zip 생성", (tmp / "oa" / "보내기_스캔요약.zip").exists())

        exp = {  # docno -> (discipline, doctype, relevance)
            "XYZ-IN-SP-0001": ("INST", "SPEC", "핵심"), "XYZ-IN-DS-0001": ("INST", "DS", "핵심"),
            "XYZ-IN-LI-0001": ("INST", "LIST", "핵심"), "XYZ-IN-PH-0001": ("INST", "PHIL", "핵심"),
            "XYZ-IN-CE-0001": ("INST", "CE", "핵심"), "XYZ-PR-PID-1001": ("PROC", "PID", "관련"),
            "XYZ-PR-PFD-0001": ("PROC", "PFD", "관련"), "XYZ-EL-SP-0001": ("ELEC", "SPEC", "관련"),
            "XYZ-ME-DS-0001": ("MECH", "DS", "무관"), "XYZ-ME-SP-0003": ("MECH", "SPEC", "핵심"),
            "XYZ-CV-DW-0001": ("CIVIL", "DWG", "무관"), "XYZ-GN-SP-0001": ("GEN", "SPEC", "참고"),
            "XYZ-CM-ITB-0001": ("COMM", "COMM", "참고"), "XYZ-IN-SP-0009": ("INST", "SPEC", "핵심"),
            "XYZ-IN-SD-0001": ("INST", "STD", "핵심"),
        }
        for dn, (d, t, rel) in exp.items():
            c = by_doc(items, dn)
            got = (c["discipline"], c["doctype"], c["relevance"]) if c else None
            check(f"분류 {dn}", got == (d, t, rel), got)
        ds = by_doc(items, "XYZ-IN-DS-0001")
        check("묶음 PDF 문서번호 3개", ds and len(ds["page_nos"]) == 3, ds and ds["page_nos"])
        check("Rev 읽기 (파일명 Rev.B)", by_doc(items, "XYZ-IN-SP-0001")["rev"] == "B")
        check("제목: 번호만 있는 파일은 표지 큰 글자", by_doc(items, "XYZ-IN-CE-0001")["title"] == "CAUSE AND EFFECT DIAGRAM")
        check("제목: P&ID는 타이틀블록", "PIPING AND INSTRUMENT" in by_doc(items, "XYZ-PR-PID-1001")["title"])
        check("모든 판단에 근거", all(c["rel_ev"] for c in items if c["kind"] != "archive"))

        wb = load_workbook(tmp / "oa" / "입찰도서_인덱스.xlsx", read_only=True)
        check("엑셀 시트", wb.sheetnames[:7] == ["안내", "계장도서", "확인필요", "전체도서", "묶음PDF", "문서번호패턴", "집계"], wb.sheetnames)
        n_inst = sum(1 for _ in wb["계장도서"].iter_rows(min_row=2))
        check("계장도서 = 핵심 + 관련", n_inst == sum(1 for c in items if c["relevance"] in ("핵심", "관련") and not c.get("dup_of")), n_inst)
        wb.close()

        # ---------------------------------------------------------------- Alpha: organize
        main(["organize", str(tmp / "oa"), "--to", str(tmp / "sa")])
        check("원본 그대로", tree_hash(A) == before)
        files = {p.relative_to(tmp / "sa").as_posix() for p in (tmp / "sa").rglob("*") if p.is_file()}
        check("계장 사양서 폴더", "10_계장/11_사양서/XYZ-IN-SP-0002 Control Valve Specification.pdf" in files, sorted(files)[:5])
        check("압축 속 압축 파일 꺼냄", "10_계장/15_도면(구성·루프·훅업·배치)/계장_표준도면_XYZ-IN-SD-0001.pdf" in files)
        check("패키지 사양은 타공종 쪽", "40_계장관련_타공종/기계/XYZ-ME-SP-0003 Compressor Package Specification.pdf" in files)
        check("보안 파일도 이름으로 제자리", "10_계장/13_리스트(Index·IO·Cable)/XYZ-IN-LI-0002 IO List.xlsx" in files)
        check("중복은 한 번만", not any("copy of spec" in f for f in files))
        check("정리 기록 + 인덱스", "정리_기록.csv" in files and "입찰도서_인덱스.xlsx" in files)
        n_live = sum(1 for c in items if not c.get("dup_of") and c["kind"] != "archive")
        check("정리된 파일 수 = 원본 파일 수", len(files) - 2 == n_live, (len(files) - 2, n_live))

        # ---------------------------------------------------------------- Beta: other numbering + learning from edits
        main(["all", str(B), "--out", str(tmp / "ob")])
        items = json.loads((tmp / "ob" / "index.json").read_text(encoding="utf-8"))
        c = by_doc(items, "2468-10-J-SPC-001")
        check("다른 번호체계: 공종코드 자리 찾음", c and c["fields"].get("disc") == "J" and c["fields"].get("type") == "SPC", c and c["fields"])
        check("다른 번호체계: J = 계장", c and c["discipline"] == "INST" and c["relevance"] == "핵심")
        q = by_doc(items, "2468-20-Q-SPC-003")
        check("모르는 코드 Q는 확인필요", q and any("모르는 공종코드" in x for x in q["review"]), q and q["review"])
        x = tmp / "ob" / "입찰도서_인덱스.xlsx"
        wb = load_workbook(x)
        ws = wb["전체도서"]
        hdr = [h.value for h in ws[1]]
        for r in range(2, ws.max_row + 1):
            if ws.cell(r, hdr.index("문서번호") + 1).value in ("2468-10-Q-SPC-001", "2468-10-Q-SPC-002"):
                ws.cell(r, hdr.index("수정_공종") + 1).value = "계장"
        wb.save(x)
        main(["index", str(tmp / "ob")])
        items = json.loads((tmp / "ob" / "index.json").read_text(encoding="utf-8"))
        q = by_doc(items, "2468-20-Q-SPC-003")
        check("고친 값에서 코드 Q 배움 → 안 고친 파일도 계장", q and q["discipline"] == "INST", q and (q["discipline"], q["disc_ev"]))
        check("project.yaml에 배운 코드", "Q: INST" in (tmp / "ob" / "project.yaml").read_text(encoding="utf-8"))
        main(["index", str(tmp / "ob")])
        items2 = json.loads((tmp / "ob" / "index.json").read_text(encoding="utf-8"))
        check("다시 돌려도 같은 결과", [(c["discipline"], c["relevance"]) for c in items] == [(c["discipline"], c["relevance"]) for c in items2])

        # ---------------------------------------------------------------- 'dir /s /b' list only (CP949, Windows paths)
        lines = ["D:\\입찰\\ITB_Alpha\\" + str(p.relative_to(A)).replace("/", "\\") for p in sorted(A.rglob("*"))]
        (tmp / "목록.txt").write_bytes("\r\n".join(lines).encode("cp949"))
        main(["from-list", str(tmp / "목록.txt"), "--out", str(tmp / "ol")])
        items = json.loads((tmp / "ol" / "index.json").read_text(encoding="utf-8"))
        check("목록만: 폴더 줄은 빼고 파일만", len(items) == sum(1 for p in A.rglob("*") if p.is_file() and p.name != "Thumbs.db"), len(items))
        check("목록만: 한글 경로", any("ITB_Alpha" not in c["src"] and "Commercial" in c["src"] for c in items))
        c = by_doc(items, "XYZ-IN-SP-0002")
        check("목록만: 이름으로 계장 핵심", c and c["relevance"] == "핵심", c and c["relevance"])

        # ---------------------------------------------------------------- resume
        os.utime(B / "J" / "2468-10-J-SPC-001 Instrument Specification.pdf")
        main(["scan", str(B), "--out", str(tmp / "ob")])
        check("이어하기 스캔 후에도 인덱스 동작", (tmp / "ob" / "scan.jsonl").exists())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n점검 {'통과' if not FAILS else '실패 ' + str(len(FAILS)) + '건: ' + ', '.join(FAILS)}")
    return len(FAILS)


if __name__ == "__main__":
    sys.exit(run())
