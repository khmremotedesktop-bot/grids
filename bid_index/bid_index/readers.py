"""Read one file (from disk or from bytes inside an archive) into a small summary.

Nothing here writes, moves or decrypts anything. Every reader returns a dict with:

  kind      pdf / excel / word / ppt / hwp / cad / model / image / text / mail / archive / other
  status    ok / scanned / protected / encrypted / broken / unsupported / empty
  note      one short Korean sentence when status is not ok (why we could not read it)
  pages     page / sheet / slide count (0 if unknown)
  paper     'A1 가로' style page size for PDFs ('' otherwise)
  meta      document title from file properties ('' if none or meaningless)
  head      first part of the text (cover page, first rows), normalised, <= HEAD_CHARS
  tblock    title-block / header-footer text of the first page (drawings and documents), <= TBLOCK_CHARS
  big       up to 3 largest-font lines of page 1 (title candidates)
  page_ids  PDF only: [[page, text]] title-block text sample per page (bundle detection, docno.py reads it)
  body      text used for keyword counting (not stored; scan.py counts and drops it)
"""
from __future__ import annotations

import email
import email.policy
import io
import re
import zipfile
from xml.etree import ElementTree as ET

OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
HEAD_CHARS = 1500
TBLOCK_CHARS = 700
BODY_PAGES = 40          # pages used for keyword counting (deep mode: all)
PAGEID_PAGES = 1500      # pages scanned for per-page document numbers
BODY_CHARS = 400_000

KIND_BY_EXT = {
    "pdf": "pdf",
    "xlsx": "excel", "xlsm": "excel", "xls": "excel", "xlsb": "excel", "csv": "text", "tsv": "text",
    "docx": "word", "docm": "word", "doc": "word", "rtf": "text",
    "pptx": "ppt", "ppt": "ppt",
    "hwp": "hwp", "hwpx": "hwp",
    "dwg": "cad", "dxf": "cad", "dgn": "cad",
    "nwd": "model", "nwc": "model", "nwf": "model", "rvt": "model", "ifc": "model", "step": "model", "stp": "model",
    "tif": "image", "tiff": "image", "jpg": "image", "jpeg": "image", "png": "image", "bmp": "image", "gif": "image",
    "txt": "text", "xml": "text", "htm": "text", "html": "text", "json": "text", "md": "text", "log": "text",
    "msg": "mail", "eml": "mail",
    "zip": "archive", "7z": "archive", "rar": "archive", "tar": "archive", "gz": "archive",
}

# ISO / ANSI paper sizes in mm (short, long)
PAPER = [("A0", 841, 1189), ("A1", 594, 841), ("A2", 420, 594), ("A3", 297, 420), ("A4", 210, 297),
         ("Letter", 216, 279), ("Legal", 216, 356), ("Tabloid", 279, 432), ("ANSI D", 559, 864), ("ANSI E", 864, 1118)]

AIP_WORDS = ("Azure Information Protection", "Microsoft Purview", "보호된 문서", "Rights Management",
             "Microsoft Information Protection", "This document is protected")


def kind_of(ext: str) -> str:
    return KIND_BY_EXT.get(ext.lower(), "other")


def norm(t: str) -> str:
    """Collapse whitespace, drop control characters."""
    t = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f​﻿]", " ", t or "")
    return re.sub(r"\s+", " ", t).strip()


def _base(kind: str) -> dict:
    return {"kind": kind, "status": "ok", "note": "", "pages": 0, "paper": "", "meta": "", "head": "",
            "tblock": "", "big": [], "page_ids": [], "body": ""}


def _fail(r: dict, status: str, note: str) -> dict:
    r["status"], r["note"] = status, note
    return r


def read(name: str, ext: str, data: bytes | None = None, path=None, deep: bool = False) -> dict:
    """Read a file. Give either data (bytes, e.g. an archive member) or path."""
    kind = kind_of(ext)
    r = _base(kind)
    try:
        if data is None and path is not None:
            size = path.stat().st_size
        else:
            size = len(data or b"")
        if size == 0:
            return _fail(r, "empty", "빈 파일(0바이트)입니다.")
        if data is not None:
            first = data[:1024]
        else:
            with open(path, "rb") as f:
                first = f.read(1024)
        bad = _magic_mismatch(ext, first)
        if bad:
            return _fail(r, "protected", bad)
        fn = {"pdf": _pdf, "excel": _excel, "word": _word, "ppt": _ppt, "hwp": _hwp, "cad": _cad,
              "image": _image, "text": _text, "mail": _mail}.get(kind)
        if fn is None:
            if kind == "model":
                return _fail(r, "unsupported", "3D 모델 파일이라 내용은 읽지 않고 이름으로만 분류합니다.")
            if kind == "archive":
                return r          # scan.py opens archives itself
            return _fail(r, "unsupported", f"'{ext}' 형식은 내용을 읽지 않고 이름으로만 분류합니다.")
        if data is None:
            # the big readers can stream from the path; small ones read bytes
            if kind == "pdf":
                return _pdf(r, ext, None, path, deep)
            with open(path, "rb") as f:
                data = f.read()
        return fn(r, ext, data, None, deep)
    except MemoryError:
        return _fail(r, "broken", "파일이 너무 커서 메모리에 올리지 못했습니다.")
    except Exception as e:  # one bad file must never stop a scan of thousands
        return _fail(r, "broken", f"읽는 중 오류: {type(e).__name__}: {str(e)[:120]}")


MAGIC = {
    "pdf": (b"%PDF",), "docx": (b"PK", OLE), "xlsx": (b"PK", OLE), "xlsm": (b"PK", OLE), "pptx": (b"PK", OLE),
    "docm": (b"PK", OLE), "hwpx": (b"PK",), "hwp": (OLE, b"PK"), "doc": (OLE,), "xls": (OLE,), "ppt": (OLE,), "msg": (OLE,),
    "zip": (b"PK",), "7z": (b"7z\xbc\xaf",), "rar": (b"Rar!",), "dwg": (b"AC",),
}


def _magic_mismatch(ext: str, first: bytes) -> str:
    """Korean company DRM (Fasoo, SoftCamp, MarkAny ...) wraps files in its own container: the extension
    stays but the first bytes change. PDF may have junk before %PDF (allowed within 1 KB)."""
    want = MAGIC.get(ext.lower())
    if not want:
        return ""
    if ext.lower() == "pdf":
        ok = b"%PDF" in first
    else:
        ok = any(first.startswith(m) for m in want)
    if ok:
        return ""
    head = first[:64].decode("latin-1", "ignore")
    who = next((n for n in ("Fasoo", "SoftCamp", "SCDSA", "MarkAny", "DRMONE", "Document Security") if n.lower() in head.lower()), "")
    if who:
        return f"회사 문서보안({who})이 걸려 있어 내용을 읽지 못했습니다. 이름으로만 분류합니다."
    return f"확장자({ext})와 실제 파일 형식이 다릅니다 (문서보안 또는 손상 추정). 이름으로만 분류합니다."


# ---------------------------------------------------------------- OLE (old Office, encrypted / labelled Office, HWP, MSG)

def _ole_streams(data: bytes) -> list[str]:
    try:
        import olefile
    except ImportError:
        return []
    try:
        ole = olefile.OleFileIO(io.BytesIO(data))
        try:
            return ["/".join(s) for s in ole.listdir(streams=True, storages=True)]
        finally:
            ole.close()
    except Exception:
        return []


def _ole_read(data: bytes, stream: str) -> bytes:
    import olefile
    ole = olefile.OleFileIO(io.BytesIO(data))
    try:
        return ole.openstream(stream).read() if ole.exists(stream) else b""
    finally:
        ole.close()


def _office_locked(r: dict, data: bytes) -> dict | None:
    """A .docx / .xlsx / .pptx that is an OLE container = encrypted. Label (AIP/DRM) or password?"""
    if not data.startswith(OLE):
        return None
    names = " ".join(_ole_streams(data)).lower()
    if names:
        drm = "drm" in names or ("dataspaces" in names and "encryptioninfo" not in names)
        enc = "encryptedpackage" in names
    else:                               # olefile missing: look at the raw directory bytes
        raw = data[:4_000_000]
        drm = b"D\x00R\x00M\x00E\x00n\x00c\x00r" in raw or b"DRMEncrypted" in raw
        enc = b"E\x00n\x00c\x00r\x00y\x00p\x00t\x00e\x00d\x00P\x00a\x00c\x00k" in raw
    if drm:
        return _fail(r, "protected", "회사 보안(AIP·DRM) 레이블이 걸려 있어 내용을 읽지 못했습니다. 이름으로만 분류합니다.")
    if enc:
        return _fail(r, "encrypted", "암호가 걸린 Office 파일이라 내용을 읽지 못했습니다. 이름으로만 분류합니다.")
    return None


def _utf16_runs(b: bytes, min_len: int = 4) -> str:
    """Printable UTF-16LE runs from a binary stream (old .doc / .xls / .ppt fallback)."""
    out = []
    for m in re.finditer(rb"(?:[\x20-\x7e\t\r\n]\x00|[\x00-\xff][\xac-\xd7]){%d,}" % min_len, b):
        try:
            out.append(m.group().decode("utf-16-le", "ignore"))
        except Exception:
            pass
        if sum(map(len, out)) > BODY_CHARS:
            break
    return norm(" ".join(out))


def _ascii_runs(b: bytes, min_len: int = 5) -> str:
    out = [m.group().decode("latin-1") for m in re.finditer(rb"[\x20-\x7e]{%d,}" % min_len, b[:5_000_000])]
    return norm(" ".join(out))


# ---------------------------------------------------------------- PDF

def _paper(w_pt: float, h_pt: float) -> str:
    w, h = w_pt / 72 * 25.4, h_pt / 72 * 25.4
    s, l = sorted((w, h))
    orient = "가로" if w > h else "세로"
    for nm, ps, pl in PAPER:
        if abs(s - ps) <= max(8, ps * 0.03) and abs(l - pl) <= max(8, pl * 0.03):
            return f"{nm} {orient}"
    return f"{round(w)}x{round(h)}mm {orient}"


def is_drawing_paper(paper: str) -> bool:
    """Large sheet or landscape A3 = drawing sheet (title block bottom right)."""
    if not paper:
        return False
    nm = paper.split()[0]
    if nm in ("A0", "A1", "A2", "ANSI", "Tabloid"):
        return True
    if nm == "A3" and "가로" in paper:
        return True
    m = re.match(r"(\d+)x(\d+)mm", paper)
    return bool(m and max(int(m.group(1)), int(m.group(2))) > 450)


def _region_text(page, x0, y0, x1, y1) -> str:
    W, H = page.rect.width, page.rect.height
    words = page.get_text("words")
    sel = [w for w in words if w[0] >= x0 * W and w[1] >= y0 * H and w[2] <= x1 * W + 2 and w[3] <= y1 * H + 2]
    sel.sort(key=lambda w: (round(w[1] / 3), w[0]))
    return norm(" ".join(w[4] for w in sel))


def _tblock(page, drawing: bool) -> str:
    if drawing:
        # title block: bottom-right corner; some companies put it along the whole bottom or right edge
        t = _region_text(page, 0.55, 0.70, 1.0, 1.0)
        if len(t) < 20:
            t = _region_text(page, 0.0, 0.85, 1.0, 1.0) + " " + _region_text(page, 0.80, 0.0, 1.0, 1.0)
        return norm(t)
    # document: header + footer (document number / rev usually live there)
    return norm(_region_text(page, 0, 0, 1, 0.16) + " | " + _region_text(page, 0, 0.88, 1, 1))


def _big_lines(page, limit=3) -> list[str]:
    """Largest-font lines of the page (title candidates)."""
    try:
        d = page.get_text("dict")
    except Exception:
        return []
    lines = []
    for b in d.get("blocks", []):
        for ln in b.get("lines", []):
            spans = [s for s in ln.get("spans", []) if s.get("text", "").strip()]
            if not spans:
                continue
            txt = norm(" ".join(s["text"] for s in spans))
            size = max(s.get("size", 0) for s in spans)
            if len(txt) >= 4 and re.search(r"[A-Za-z가-힣]{3}", txt):
                lines.append((round(size, 1), txt))
    if not lines:
        return []
    lines.sort(key=lambda x: -x[0])
    out, seen = [], set()
    top = lines[0][0]
    for size, txt in lines:
        if size < top * 0.6 or len(out) >= limit:
            break
        k = txt.upper()
        if k not in seen:
            seen.add(k)
            out.append(txt[:160])
    return out


def _pdf(r, ext, data, path, deep):
    import pymupdf as fitz
    try:
        if data is None:
            try:
                doc = fitz.open(path)
            except Exception:
                # MuPDF may not accept a \\?\ long path or a name in another code page: hand it the bytes
                with open(path, "rb") as f:
                    data = f.read()
        if data is not None:
            doc = fitz.open(stream=data, filetype="pdf")
    except Exception as e:
        return _fail(r, "broken", f"PDF를 열 수 없습니다 (손상 또는 PDF가 아님): {str(e)[:80]}")
    try:
        if doc.needs_pass:
            return _fail(r, "encrypted", "암호가 걸린 PDF라 내용을 읽지 못했습니다. 이름으로만 분류합니다.")
        n = doc.page_count
        r["pages"] = n
        if n == 0:
            return _fail(r, "broken", "쪽이 없는 PDF입니다.")
        p0 = doc[0]
        r["paper"] = _paper(p0.rect.width, p0.rect.height)
        md = doc.metadata or {}
        r["meta"] = _meaningful_title(md.get("title", "")) or _meaningful_title(md.get("subject", ""))
        first = norm(p0.get_text())
        if n <= 3 and any(w.lower() in first.lower() for w in AIP_WORDS):
            return _fail(r, "protected", "회사 보안(AIP) 표지만 보이는 PDF라 내용을 읽지 못했습니다. 이름으로만 분류합니다.")
        drawing = is_drawing_paper(r["paper"])
        r["tblock"] = _tblock(p0, drawing)[:TBLOCK_CHARS]
        r["big"] = _big_lines(p0)
        body, head = [], []
        lim = n if deep else min(n, BODY_PAGES)
        total = 0
        for i in range(lim):
            t = norm(doc[i].get_text()) if i else first
            if i < 3:
                head.append(t)
            body.append(t)
            total += len(t)
            if total > BODY_CHARS:
                break
        r["head"] = norm(" ".join(head))[:HEAD_CHARS]
        r["body"] = " ".join(body)
        # scanned: almost no text on the first pages but images present
        if len(norm(" ".join(head))) < 40:
            has_img = any(doc[i].get_images() for i in range(min(n, 3)))
            if has_img:
                _fail(r, "scanned", "글자가 없는 스캔(그림) PDF입니다. 이름으로만 분류했고, 필요하면 OCR이 필요합니다.")
        # per-page title-block text for bundle detection (drawings: every sheet; documents: header/footer)
        ids = []
        if n > 1:
            for i in range(min(n, PAGEID_PAGES)):
                pg = doc[i]
                dr = is_drawing_paper(_paper(pg.rect.width, pg.rect.height))
                ids.append([i + 1, _tblock(pg, dr)[:300]])
        r["page_ids"] = ids
        return r
    finally:
        doc.close()


def _meaningful_title(t: str) -> str:
    t = norm(t)
    if not t or len(t) < 4:
        return ""
    low = t.lower()
    if low.startswith(("microsoft word", "microsoft excel", "untitled", "document", "drawing1", "layout1", "model")) \
            or re.fullmatch(r"[\w\- ]*\.(dwg|doc|docx|xls|xlsx|pdf)", low) or low in ("title", "제목 없음"):
        return ""
    return t[:200]


# ---------------------------------------------------------------- Office (OOXML)

def _xml_text(xml: bytes, tags=("t",)) -> str:
    """All text nodes with the given local tag names, in document order."""
    out = []
    try:
        for el in ET.iterparse(io.BytesIO(xml), events=("end",)):
            e = el[1]
            tag = e.tag.rsplit("}", 1)[-1]
            if tag in tags and e.text:
                out.append(e.text)
            elif tag in ("p", "br", "tab", "tr") and out and not out[-1].endswith(" "):
                out.append(" ")
    except ET.ParseError:
        return norm(re.sub(rb"<[^>]+>", b" ", xml).decode("utf-8", "ignore"))
    return norm("".join(out))


def _core_title(z: zipfile.ZipFile) -> str:
    try:
        x = z.read("docProps/core.xml")
    except KeyError:
        return ""
    m = re.search(rb"<dc:title>(.*?)</dc:title>", x, re.S)
    t = m.group(1).decode("utf-8", "ignore") if m else ""
    if not t:
        m = re.search(rb"<dc:subject>(.*?)</dc:subject>", x, re.S)
        t = m.group(1).decode("utf-8", "ignore") if m else ""
    return _meaningful_title(t)


def _open_zip(r, data) -> zipfile.ZipFile | None:
    locked = _office_locked(r, data)
    if locked:
        return None
    try:
        return zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        _fail(r, "broken", "Office 파일 구조가 깨져 있어 읽지 못했습니다.")
        return None


def _excel(r, ext, data, path, deep):
    if data.startswith(OLE):            # old .xls, or an encrypted / labelled .xlsx
        locked = _office_locked(r, data)
        if locked:
            return locked
        txt = _utf16_runs(_ole_read(data, "Workbook") or _ole_read(data, "Book") or data)
        if len(txt) < 20:
            txt = _ascii_runs(data)
        r["head"], r["body"] = txt[:HEAD_CHARS], txt[:BODY_CHARS]
        return r
    if ext.lower() == "xlsb":
        return _fail(r, "unsupported", "xlsb(이진 엑셀)는 내용을 읽지 않고 이름으로만 분류합니다.")
    z = _open_zip(r, data)
    if z is None:
        return r
    with z:
        r["meta"] = _core_title(z)
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:
        return _fail(r, "broken", f"엑셀을 열 수 없습니다: {str(e)[:80]}")
    try:
        r["pages"] = len(wb.sheetnames)
        parts, body, total = [f"[시트] {' / '.join(wb.sheetnames[:20])}"], [], 0
        for si, ws in enumerate(wb.worksheets):
            if si >= (50 if deep else 8):
                break
            rows = []
            for ri, row in enumerate(ws.iter_rows(values_only=True)):
                if ri >= (5000 if deep else 400):
                    break
                cells = [str(v) for v in row[:40] if v not in (None, "")]
                if cells:
                    rows.append(" ".join(cells))
            t = norm(" | ".join(rows))
            if si < 2:
                parts.append(f"[{ws.title}] " + t[:800])
            body.append(t)
            total += len(t)
            if total > BODY_CHARS:
                break
        r["head"] = norm(" ".join(parts))[:HEAD_CHARS]
        # header / title: first 12 rows of the first sheet carry the title block in most company forms
        r["tblock"] = norm(" ".join(parts[1:2]))[:TBLOCK_CHARS]
        r["body"] = " ".join(body)
        return r
    finally:
        wb.close()


def _word(r, ext, data, path, deep):
    if data.startswith(OLE):            # old .doc, or an encrypted / labelled .docx
        locked = _office_locked(r, data)
        if locked:
            return locked
        txt = _utf16_runs(_ole_read(data, "WordDocument") or data)
        if len(txt) < 40:
            txt = _ascii_runs(data)
        r["head"], r["body"] = txt[:HEAD_CHARS], txt[:BODY_CHARS]
        return r
    z = _open_zip(r, data)
    if z is None:
        return r
    with z:
        r["meta"] = _core_title(z)
        body = _xml_text(z.read("word/document.xml"), tags=("t",)) if "word/document.xml" in z.namelist() else ""
        hf = [n for n in z.namelist() if re.match(r"word/(header|footer)\d*\.xml", n)]
        r["tblock"] = norm(" | ".join(_xml_text(z.read(n), tags=("t",)) for n in hf))[:TBLOCK_CHARS]
    r["head"], r["body"] = body[:HEAD_CHARS], body[:BODY_CHARS]
    r["pages"] = 0
    return r


def _ppt(r, ext, data, path, deep):
    if data.startswith(OLE):
        locked = _office_locked(r, data)
        if locked:
            return locked
        txt = _utf16_runs(data)
        r["head"], r["body"] = txt[:HEAD_CHARS], txt[:BODY_CHARS]
        return r
    z = _open_zip(r, data)
    if z is None:
        return r
    with z:
        r["meta"] = _core_title(z)
        slides = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                        key=lambda n: int(re.search(r"(\d+)", n.rsplit("/", 1)[1]).group(1)))
        r["pages"] = len(slides)
        texts = [_xml_text(z.read(n), tags=("t",)) for n in slides[: (500 if deep else 60)]]
    if texts:
        r["big"] = [texts[0][:160]]
    body = " ".join(texts)
    r["head"], r["body"] = body[:HEAD_CHARS], body[:BODY_CHARS]
    return r


# ---------------------------------------------------------------- HWP / HWPX

def _hwp(r, ext, data, path, deep):
    if data[:4] == b"PK\x03\x04":       # HWPX (zip + xml)
        try:
            z = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile:
            return _fail(r, "broken", "HWPX 구조가 깨져 있어 읽지 못했습니다.")
        with z:
            names = z.namelist()
            secs = sorted(n for n in names if re.match(r"Contents/section\d+\.xml$", n))
            body = " ".join(_xml_text(z.read(n), tags=("t",)) for n in secs)
            if not body and "Preview/PrvText.txt" in names:
                body = norm(z.read("Preview/PrvText.txt").decode("utf-8", "ignore"))
            r["pages"] = len(secs)
        r["head"], r["body"] = body[:HEAD_CHARS], body[:BODY_CHARS]
        return r
    if not data.startswith(OLE):
        return _fail(r, "broken", "HWP 파일 구조가 아닙니다.")
    hdr = _ole_read(data, "FileHeader")
    if len(hdr) >= 40:
        flags = int.from_bytes(hdr[36:40], "little")
        if flags & 0x02:
            return _fail(r, "encrypted", "암호가 걸린 HWP라 내용을 읽지 못했습니다. 이름으로만 분류합니다.")
        if flags & 0x10:
            return _fail(r, "protected", "DRM 보안이 걸린 HWP라 내용을 읽지 못했습니다. 이름으로만 분류합니다.")
    prv = _ole_read(data, "PrvText")
    body = norm(prv.decode("utf-16-le", "ignore")) if prv else ""
    # BodyText sections are zlib-compressed records; the preview text (first ~1 KB) is enough to classify
    if len(body) < 40:
        body = _hwp_body(data) or body
    r["head"], r["body"] = body[:HEAD_CHARS], body[:BODY_CHARS]
    return r


def _hwp_body(data: bytes) -> str:
    """Full text of an HWP 5 file: BodyText/SectionN streams, zlib (raw deflate), HWPTAG_PARA_TEXT records."""
    import zlib
    try:
        import olefile
        ole = olefile.OleFileIO(io.BytesIO(data))
    except Exception:
        return ""
    out = []
    try:
        hdr = ole.openstream("FileHeader").read()
        compressed = bool(int.from_bytes(hdr[36:40], "little") & 0x01)
        secs = sorted((s for s in ole.listdir() if len(s) == 2 and s[0] == "BodyText"), key=lambda s: int(s[1][7:] or 0))
        for s in secs:
            raw = ole.openstream(s).read()
            if compressed:
                raw = zlib.decompress(raw, -15)
            i = 0
            while i + 4 <= len(raw):
                h = int.from_bytes(raw[i:i + 4], "little")
                tag, size = h & 0x3FF, (h >> 20) & 0xFFF
                i += 4
                if size == 0xFFF:
                    size = int.from_bytes(raw[i:i + 4], "little")
                    i += 4
                if tag == 67:   # HWPTAG_PARA_TEXT
                    t = raw[i:i + size].decode("utf-16-le", "ignore")
                    out.append(re.sub(r"[\x00-\x1f]", " ", t))
                i += size
            if sum(map(len, out)) > BODY_CHARS:
                break
    except Exception:
        pass
    finally:
        ole.close()
    return norm(" ".join(out))


# ---------------------------------------------------------------- CAD / image / text / mail

DWG_VER = {"AC1015": "AutoCAD 2000", "AC1018": "AutoCAD 2004", "AC1021": "AutoCAD 2007", "AC1024": "AutoCAD 2010",
           "AC1027": "AutoCAD 2013", "AC1032": "AutoCAD 2018"}


def _cad(r, ext, data, path, deep):
    e = ext.lower()
    if e == "dwg":
        v = data[:6].decode("latin-1", "ignore")
        r["meta"] = ""
        r["head"] = f"[DWG {DWG_VER.get(v, v)}]"
        # DWG text is compressed; the title-block attributes are not readable without a CAD engine
        return _fail(r, "unsupported", "DWG는 내용을 읽지 않고 이름으로만 분류합니다 (같은 번호의 도면 PDF가 있으면 그쪽이 근거).")
    if e == "dxf":
        txt = data[:20_000_000].decode("utf-8", "ignore")
        vals = re.findall(r"\n\s*1\s*\n([^\n]{2,200})\n", txt)       # group code 1 = text value
        body = norm(" ".join(vals))
        r["head"], r["body"] = body[:HEAD_CHARS], body[:BODY_CHARS]
        return r
    return _fail(r, "unsupported", f"{e} CAD 파일은 이름으로만 분류합니다.")


def _image(r, ext, data, path, deep):
    try:
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = None
        with Image.open(io.BytesIO(data)) as im:
            w, h = im.size
            n = getattr(im, "n_frames", 1)
        r["pages"] = n
        dpi = 200
        r["paper"] = _paper(w / dpi * 72, h / dpi * 72) + " (200dpi 가정)"
    except Exception:
        pass
    return _fail(r, "scanned", "그림 파일이라 글자를 읽지 못했습니다. 이름으로만 분류합니다.")


def _decode(b: bytes) -> str:
    for enc in ("utf-8-sig", "cp949", "utf-16"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode("latin-1", "ignore")


def _text(r, ext, data, path, deep):
    t = _decode(data[:BODY_CHARS * 2])
    if ext.lower() in ("htm", "html", "xml"):
        t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", t, flags=re.S | re.I)
        t = re.sub(r"<[^>]+>", " ", t)
    t = norm(t)
    r["head"], r["body"] = t[:HEAD_CHARS], t[:BODY_CHARS]
    return r


def _mail(r, ext, data, path, deep):
    if ext.lower() == "eml":
        m = email.message_from_bytes(data, policy=email.policy.default)
        subj = str(m.get("subject", ""))
        parts = []
        for p in m.walk():
            if p.get_content_type() == "text/plain":
                try:
                    parts.append(p.get_content())
                except Exception:
                    pass
            elif p.get_filename():
                parts.append(f"[첨부] {p.get_filename()}")
        body = norm(" ".join(parts))
    else:
        subj = norm(_ole_read(data, "__substg1.0_0037001F").decode("utf-16-le", "ignore")) if data.startswith(OLE) else ""
        body = norm(_ole_read(data, "__substg1.0_1000001F").decode("utf-16-le", "ignore")) if data.startswith(OLE) else ""
    r["meta"] = subj[:200]
    r["big"] = [subj[:160]] if subj else []
    r["head"], r["body"] = norm(subj + " " + body)[:HEAD_CHARS], body[:BODY_CHARS]
    return r
