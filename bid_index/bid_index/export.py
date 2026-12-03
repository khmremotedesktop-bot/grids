"""Index Excel: the deliverable people read and correct.

Sheets
  안내          what was scanned, counts, how to correct
  전체도서      every file, one row (duplicates marked), with reasons and correction columns (yellow)
  계장도서      핵심 + 관련 only, sorted by document type
  확인필요      rows with a review reason
  묶음PDF       documents inside bundled PDFs (page where each number starts)
  문서번호패턴  the numbering patterns learned from this package (which position is discipline / type)
  집계          discipline x relevance, document type x relevance

Correction columns (수정_*) are read back by read_edits(): fill them, save, run 'index' again.
"""
from __future__ import annotations

import os
from collections import Counter
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

FONT = "맑은 고딕"
HDR_FILL = PatternFill("solid", fgColor="1F3864")
EDIT_FILL = PatternFill("solid", fgColor="FFF2CC")
REL_FILL = {"핵심": "C6EFCE", "관련": "DDEBF7", "참고": "F2F2F2", "무관": "FFFFFF"}
THIN = Side(style="thin", color="BFBFBF")
from .organize import STATUS_KO  # noqa: E402
ROLE_KO = {"project": "프로젝트(고정)", "disc": "공종코드", "type": "문서종류코드", "seq": "일련번호", "area": "지역·유닛 번호",
           "num": "번호", "code": "기타 코드"}

MAIN_COLS = [
    # (header, key or callable, width)
    ("No", "id", 6), ("계장관련도", "relevance", 9), ("공종", "_disc", 11), ("문서종류", "_type", 13),
    ("문서번호", "docno", 24), ("제목", "title", 46), ("Rev", "rev", 5), ("정리 폴더", "folder", 30),
    ("원본 위치", "_src", 40), ("형식", "ext", 6), ("쪽수", "pages", 6), ("크기(MB)", "_mb", 8), ("상태", "_status", 8),
    ("확인필요", "_review", 34), ("관련도 근거", "rel_ev", 30), ("공종 근거", "_dev", 34), ("종류 근거", "_tev", 30),
    ("계장 키워드", "_inst", 30), ("공종 확신", "disc_conf", 7), ("종류 확신", "type_conf", 7), ("문서번호 출처", "docno_src", 9),
    ("제목 출처", "title_src", 9), ("용지", "paper", 11), ("중복 원본 No", "dup_of", 8), ("파일 ID", "sha1", 12),
]
EDIT_COLS = [("수정_계장관련도", "relevance"), ("수정_공종", "discipline"), ("수정_문서종류", "doctype"),
             ("수정_폴더", "folder"), ("수정_제목", "title"), ("수정_문서번호", "docno"), ("수정_Rev", "rev")]


def _val(c: dict, key: str, codes: dict, root: Path | None):
    if key == "_disc":
        return codes["disciplines"].get(c["discipline"], {}).get("name", c["discipline"]) if c["discipline"] else ""
    if key == "_type":
        return codes["doctypes"].get(c["doctype"], {}).get("name", c["doctype"]) if c["doctype"] else ""
    if key == "_src":
        return c["src"].replace("!/", " ▸ ")
    if key == "pages" and not c.get("pages"):
        return ""
    if key == "_mb":
        return round(c["size"] / 1e6, 2)
    if key == "_status":
        return STATUS_KO.get(c["status"], c["status"])
    if key == "_review":
        return " / ".join(c["review"])
    if key == "_dev":
        return " · ".join(c["disc_ev"])
    if key == "_tev":
        return " · ".join(c["type_ev"])
    if key == "_inst":
        return f"{c['inst_score']}점: " + ", ".join(c["inst_top"]) if c["inst_score"] else ""
    v = c.get(key, "")
    return "" if v is None else v


def _header(ws, cols, row=1, edit_from=None):
    for j, (h, *_rest) in enumerate(cols, 1):
        cell = ws.cell(row=row, column=j, value=h)
        cell.font = Font(name=FONT, bold=True, color="FFFFFF" if not (edit_from and j >= edit_from) else "000000", size=10)
        cell.fill = EDIT_FILL if (edit_from and j >= edit_from) else HDR_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = Border(top=THIN, bottom=THIN, left=THIN, right=THIN)
    ws.row_dimensions[row].height = 30
    ws.freeze_panes = ws.cell(row=row + 1, column=3)


def _widths(ws, widths):
    for j, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(j)].width = w


def _body_font(ws, n_rows, n_cols, start=2):
    f = Font(name=FONT, size=9)
    for row in ws.iter_rows(min_row=start, max_row=start + n_rows - 1, max_col=n_cols):
        for cell in row:
            cell.font = f
            cell.alignment = Alignment(vertical="top", wrap_text=False)


def _link(cell, c: dict, root: Path | None, xlsx_dir: Path, dest: Path | None):
    """Hyperlink: the sorted copy if it exists, else the original (archive members: the archive)."""
    target = None
    if dest is not None and c.get("target"):
        target = Path(dest) / c["target"]
    elif root is not None:
        target = Path(root) / c["src"].split("!/")[0]
    if target is None:
        return
    try:
        href = os.path.relpath(target, xlsx_dir)
    except ValueError:      # other drive on Windows
        href = str(target)
    cell.hyperlink = href.replace("\\", "/")
    cell.font = Font(name=FONT, size=9, color="0563C1", underline="single")


def write(items: list[dict], patterns: list[dict], codes: dict, out: Path, info: dict, root: Path | None = None,
          dest: Path | None = None, learned: dict | None = None) -> Path:
    out = Path(out)
    wb = Workbook()
    d_names = [v["name"] for v in codes["disciplines"].values()]
    t_names = [v["name"] for v in codes["doctypes"].values()]
    live = [c for c in items if not c.get("dup_of")]

    # ---------------------------------------------------------------- 안내
    ws = wb.active
    ws.title = "안내"
    rel = Counter(c["relevance"] for c in live)
    st = Counter(c["status"] for c in live)
    lines = [
        ("입찰도서 인덱스", ""),
        ("원본 폴더", info.get("root", "")),
        ("스캔 시각", info.get("scanned", "")),
        ("파일 수", f"{len(items):,}개 (중복 {len(items) - len(live):,}개 제외하면 {len(live):,}개)"),
        ("계장 관련도", " · ".join(f"{k} {rel.get(k, 0):,}" for k in ("핵심", "관련", "참고", "무관"))),
        ("읽기 상태", " · ".join(f"{STATUS_KO.get(k, k)} {n:,}" for k, n in st.most_common())),
        ("확인 필요", f"{sum(1 for c in live if c['review']):,}건 (확인필요 시트)"),
        ("문서번호 패턴", " / ".join(f"{p['example']} 형식 {p['count']:,}개" for p in patterns[:4]) or "찾지 못함"),
        ("", ""),
        ("계장 관련도 뜻", "핵심 = 계장 공종 문서 · C&E / 관련 = P&ID·PFD·제어설명, 또는 계장 내용이 많은 타공종 문서 / "
                       "참고 = 공통·상업 문서, 계장 말이 조금 나오는 문서 / 무관 = 계장 근거 없음"),
        ("근거 열", "모든 판단에 근거가 붙어 있습니다 (문서번호 코드 → 제목 → 원본 폴더 → 본문 키워드 순)."),
        ("고치는 법", "전체도서 시트 오른쪽 노란 '수정_' 열에 바른 값을 넣고 저장 → 'index'를 다시 실행하면 반영됩니다. "
                  "같은 문서번호 코드를 두 번 이상 같은 공종으로 고치면 그 코드를 배워서 나머지 파일에도 적용합니다."),
        ("원본", "원본 폴더는 바꾸지 않습니다. 정리 폴더에는 복사본(또는 하드링크)이 들어갑니다."),
    ]
    if learned and (learned.get("disc") or learned.get("type")):
        lines.append(("배운 코드", " · ".join(f"{k}→{v}" for k, v in {**learned.get('disc', {}), **learned.get('type', {})}.items())))
    for i, (a, b) in enumerate(lines, 1):
        ws.cell(row=i, column=1, value=a).font = Font(name=FONT, bold=True, size=11 if i > 1 else 14)
        ws.cell(row=i, column=2, value=b).font = Font(name=FONT, size=10)
        ws.cell(row=i, column=2).alignment = Alignment(wrap_text=True, vertical="top")
    _widths(ws, [16, 120])

    # ---------------------------------------------------------------- 전체도서
    ws = wb.create_sheet("전체도서")
    cols = MAIN_COLS + [(h, None, 14) for h, _ in EDIT_COLS]
    edit_from = len(MAIN_COLS) + 1
    _header(ws, cols, edit_from=edit_from)
    order = sorted(items, key=lambda c: (REL_RANK(c), c.get("doctype") or "~", c.get("docno") or "~", c["src"]))
    for i, c in enumerate(order, 2):
        for j, (_, key, _) in enumerate(MAIN_COLS, 1):
            ws.cell(row=i, column=j, value=_val(c, key, codes, root))
    n = len(order)
    _body_font(ws, n, len(cols))
    xdir = out.parent
    src_col = [h for h, *_ in MAIN_COLS].index("원본 위치") + 1
    for i, c in enumerate(order, 2):
        _link(ws.cell(row=i, column=src_col), c, root, xdir, dest)
        ov = c.get("override") or {}
        for k, (_, field) in enumerate(EDIT_COLS):
            cell = ws.cell(row=i, column=edit_from + k)
            cell.fill = EDIT_FILL
            v = ov.get(field)
            if v:
                if field == "discipline":
                    v = codes["disciplines"].get(v, {}).get("name", v)
                elif field == "doctype":
                    v = codes["doctypes"].get(v, {}).get("name", v)
                cell.value = v
    _widths(ws, [w for *_, w in cols])
    ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{n + 1}"
    for name, color in REL_FILL.items():
        ws.conditional_formatting.add(f"B2:B{n + 1}", FormulaRule(formula=[f'$B2="{name}"'], fill=PatternFill("solid", fgColor=color)))
    # drop-downs for the correction columns (lists on a hidden sheet)
    lists = wb.create_sheet("_목록")
    for j, vals in enumerate([["핵심", "관련", "참고", "무관"], d_names, t_names], 1):
        for i, v in enumerate(vals, 1):
            lists.cell(row=i, column=j, value=v)
    lists.sheet_state = "hidden"
    for j, (col, ln) in enumerate([(edit_from, 4), (edit_from + 1, len(d_names)), (edit_from + 2, len(t_names))]):
        L = get_column_letter(j + 1)
        dv = DataValidation(type="list", formula1=f"=_목록!${L}$1:${L}${ln}", allow_blank=True, showErrorMessage=False)
        ws.add_data_validation(dv)
        dv.add(f"{get_column_letter(col)}2:{get_column_letter(col)}{max(2, n + 1)}")

    # ---------------------------------------------------------------- 계장도서
    ws = wb.create_sheet("계장도서", 1)
    sub = [c for c in live if c["relevance"] in ("핵심", "관련")]
    sub.sort(key=lambda c: (REL_RANK(c), t_rank(codes, c), c.get("docno") or "~", c["name"]))
    cols2 = [MAIN_COLS[k] for k in (0, 1, 3, 2, 4, 5, 6, 10, 7, 8, 14, 13)]
    _header(ws, cols2)
    for i, c in enumerate(sub, 2):
        for j, (_, key, _) in enumerate(cols2, 1):
            ws.cell(row=i, column=j, value=_val(c, key, codes, root))
    _body_font(ws, len(sub), len(cols2))
    sc = [h for h, *_ in cols2].index("원본 위치") + 1
    for i, c in enumerate(sub, 2):
        _link(ws.cell(row=i, column=sc), c, root, xdir, dest)
    _widths(ws, [w for *_, w in cols2])
    ws.auto_filter.ref = f"A1:{get_column_letter(len(cols2))}{len(sub) + 1}"
    for name, color in REL_FILL.items():
        ws.conditional_formatting.add(f"B2:B{len(sub) + 1}", FormulaRule(formula=[f'$B2="{name}"'], fill=PatternFill("solid", fgColor=color)))

    # ---------------------------------------------------------------- 확인필요
    ws = wb.create_sheet("확인필요", 2)
    rv = [c for c in live if c["review"]]
    cols3 = [MAIN_COLS[k] for k in (0, 13, 1, 2, 3, 4, 5, 8, 12, 15, 16)]
    _header(ws, cols3)
    for i, c in enumerate(rv, 2):
        for j, (_, key, _) in enumerate(cols3, 1):
            ws.cell(row=i, column=j, value=_val(c, key, codes, root))
    _body_font(ws, len(rv), len(cols3))
    _widths(ws, [w for *_, w in cols3])
    ws.auto_filter.ref = f"A1:{get_column_letter(len(cols3))}{len(rv) + 1}"

    # ---------------------------------------------------------------- 묶음PDF
    ws = wb.create_sheet("묶음PDF")
    _header(ws, [("No", 0, 6), ("파일", 0, 50), ("시작 쪽", 0, 8), ("끝 쪽", 0, 8), ("문서번호", 0, 30), ("파일 계장관련도", 0, 10)])
    r = 2
    for c in live:
        pn = c.get("page_nos") or []
        for k, (page, num) in enumerate(pn):
            end = pn[k + 1][0] - 1 if k + 1 < len(pn) else c.get("pages", page)
            for j, v in enumerate([c["id"], c["src"].replace("!/", " ▸ "), page, end, num, c["relevance"]], 1):
                ws.cell(row=r, column=j, value=v).font = Font(name=FONT, size=9)
            r += 1
    _widths(ws, [6, 50, 8, 8, 30, 10])

    # ---------------------------------------------------------------- 문서번호패턴
    ws = wb.create_sheet("문서번호패턴")
    _header(ws, [("패턴", 0, 18), ("예", 0, 28), ("파일 수", 0, 8), ("비율", 0, 7), ("자리", 0, 6), ("읽은 뜻", 0, 14),
                 ("값 종류 수", 0, 9), ("자주 나온 값", 0, 60), ("공종코드 일치율", 0, 10), ("종류코드 일치율", 0, 10)])
    r = 2
    for p in patterns:
        for f in p["fields"]:
            vals = [p["shape"], p["example"], p["count"], p["share"], f["pos"] + 1, ROLE_KO.get(f["role"], f["role"]),
                    f["distinct"], ", ".join(f"{v}({n})" for v, n in f["top"]), f["disc_score"], f["type_score"]]
            for j, v in enumerate(vals, 1):
                ws.cell(row=r, column=j, value=v).font = Font(name=FONT, size=9, bold=f["role"] in ("disc", "type"))
            r += 1
        r += 1
    _widths(ws, [18, 28, 8, 7, 6, 14, 9, 60, 10, 10])

    # ---------------------------------------------------------------- 집계
    ws = wb.create_sheet("집계")
    rels = ["핵심", "관련", "참고", "무관"]
    r = 1
    for title, key, names in (("공종 × 계장관련도", "discipline", codes["disciplines"]), ("문서종류 × 계장관련도", "doctype", codes["doctypes"])):
        ws.cell(row=r, column=1, value=title).font = Font(name=FONT, bold=True, size=11)
        r += 1
        for j, h in enumerate([""] + rels + ["합계"], 1):
            cell = ws.cell(row=r, column=j, value=h)
            cell.font = Font(name=FONT, bold=True, color="FFFFFF", size=10)
            cell.fill = HDR_FILL
        r += 1
        cnt = Counter((c[key] or "-", c["relevance"]) for c in live)
        for k in list(names) + ["-"]:
            row = [cnt.get((k, x), 0) for x in rels]
            if not sum(row):
                continue
            ws.cell(row=r, column=1, value=names.get(k, {}).get("name", "미상") if k != "-" else "미상").font = Font(name=FONT, size=10)
            for j, v in enumerate(row + [sum(row)], 2):
                ws.cell(row=r, column=j, value=v or None).font = Font(name=FONT, size=10)
            r += 1
        r += 1
    _widths(ws, [22, 9, 9, 9, 9, 9])

    for w in wb.worksheets:      # print: landscape, all columns on one page width
        w.page_setup.orientation = "landscape"
        w.page_setup.paperSize = w.PAPERSIZE_A3
        w.sheet_properties.pageSetUpPr.fitToPage = True
        w.page_setup.fitToWidth, w.page_setup.fitToHeight = 1, 0
        if w.max_row > 1:
            w.print_title_rows = "1:1"
    wb.move_sheet("_목록", offset=len(wb.sheetnames) - 1 - wb.sheetnames.index("_목록"))
    wb.active = 0
    wb.save(out)
    return out


def REL_RANK(c):
    return ({"핵심": 0, "관련": 1, "참고": 2, "무관": 3}.get(c.get("relevance"), 4), 1 if c.get("dup_of") else 0)


def t_rank(codes, c):
    keys = list(codes["doctypes"])
    return keys.index(c["doctype"]) if c.get("doctype") in keys else 99


def read_edits(xlsx: Path, codes: dict) -> dict:
    """Correction columns of a returned index -> overrides {file ID (sha1) or src: {field: value}}."""
    wb = load_workbook(xlsx, read_only=True, data_only=True)
    try:
        ws = wb["전체도서"]
        rows = ws.iter_rows(values_only=True)
        hdr = [str(h or "") for h in next(rows)]
        idx = {h: i for i, h in enumerate(hdr)}
        d_back = {v["name"]: k for k, v in codes["disciplines"].items()} | {k: k for k in codes["disciplines"]}
        t_back = {v["name"]: k for k, v in codes["doctypes"].items()} | {k: k for k in codes["doctypes"]}
        out = {}
        for row in rows:
            fid = row[idx["파일 ID"]] if "파일 ID" in idx else None
            src = row[idx["원본 위치"]] if "원본 위치" in idx else None
            key = fid or (str(src).replace(" ▸ ", "!/") if src else None)
            if not key:
                continue
            ov = {}
            for h, field in EDIT_COLS:
                if h not in idx:
                    continue
                v = row[idx[h]]
                if v in (None, ""):
                    continue
                v = str(v).strip()
                if field == "discipline":
                    v = d_back.get(v, v)
                elif field == "doctype":
                    v = t_back.get(v, v)
                ov[field] = v
            if ov:
                out[key] = ov
        return out
    finally:
        wb.close()
