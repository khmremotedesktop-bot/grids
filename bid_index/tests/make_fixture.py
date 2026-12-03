"""Make two fake bid packages for testing (no real project data).

  P1 'ITB_Alpha'  numbering XYZ-<disc>-<type>-<seq>      (IN, PR, EL, ME, CV, GN, HS ...)
  P2 'ITB_Beta'   numbering 2468-<area>-<disc>-<type>-<seq> (J, E, M, P, Q(unknown code) ...)

Edge cases: bundled PDFs (several document numbers), P&ID sheets (A1), scanned PDF, password PDF, AIP cover PDF,
company-DRM container, nested zip with a CP949 Korean name, duplicate file, DWG, HWPX, EML, legacy-like files.

  python tests/make_fixture.py <dir>
"""
from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path

import pymupdf as fitz
from openpyxl import Workbook

A4 = fitz.paper_rect("a4")
A1L = fitz.Rect(0, 0, 2384, 1684)       # A1 landscape in points

INST_TEXT = ("This specification covers field instruments: pressure transmitters, temperature transmitters with RTD and "
             "thermocouple, flow meters, control valves with positioners, on-off valves with solenoid valves and limit switches. "
             "All signals 4-20mA HART to the DCS. Safety functions to the SIS / ESD system with SIL 2. Fire and gas detectors "
             "(gas detector, flame detector) to the F&G system. Junction boxes and instrument cables, marshalling cabinets in the LER. ")
ELEC_TEXT = ("Electrical design basis: switchgear, transformers, MCC, lighting, earthing, cable sizing. Motor control from DCS "
             "via MCC interface (start / stop / running / trip signals). ")
MECH_PKG_TEXT = ("Compressor package with unit control panel (UCP) and PLC. Package instruments: vibration monitoring, pressure "
                 "transmitters, temperature transmitters, control valves, anti-surge control valve, solenoid valves, limit switches. "
                 "Serial link Modbus to DCS, hardwired ESD trip signals to SIS. Gas detectors inside the enclosure to F&G. ")
CIVIL_TEXT = "Foundation layout, concrete, piles, steel structure, road and drainage. "
COMM_TEXT = ("Instructions to bidders. Bid submission, form of tender, bank guarantee, price schedule, conditions of contract. "
             "Bidders shall submit technical and commercial proposals. ")


def pdf_doc(path: Path, docnos: list[str], title: str, body: str, pages_per_doc: int = 1, cover_big: bool = True,
            meta_title: str = ""):
    doc = fitz.open()
    for dn in docnos:
        for k in range(pages_per_doc):
            pg = doc.new_page(width=A4.width, height=A4.height)
            pg.insert_text((50, 40), f"PROJECT ALPHA EXPANSION        Doc No: {dn}    Rev: B", fontsize=8)
            if k == 0 and cover_big:
                pg.insert_text((60, 200), title, fontsize=20)
            y = 260
            for i in range(0, len(body), 95):
                pg.insert_text((50, y), body[i:i + 95], fontsize=9)
                y += 12
                if y > 760:
                    break
            pg.insert_text((50, 815), f"{dn}   Page {k + 1}", fontsize=8)
    if meta_title:
        doc.set_metadata({"title": meta_title})
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    doc.close()


def pdf_drawing(path: Path, sheets: list[tuple[str, str]], label: str = "PIPING AND INSTRUMENT DIAGRAM"):
    doc = fitz.open()
    for dn, title in sheets:
        pg = doc.new_page(width=A1L.width, height=A1L.height)
        # some drawing content
        for i in range(12):
            pg.draw_rect(fitz.Rect(200 + i * 140, 300, 300 + i * 140, 400))
            pg.insert_text((210 + i * 140, 360), f"PT-{1000 + i}", fontsize=10)
        # title block bottom right
        x0, y0 = A1L.width * 0.62, A1L.height * 0.80
        pg.draw_rect(fitz.Rect(x0, y0, A1L.width - 20, A1L.height - 20))
        pg.insert_text((x0 + 10, y0 + 30), "CLIENT: ALPHA ENERGY    CONTRACTOR: BIDDER", fontsize=11)
        pg.insert_text((x0 + 10, y0 + 70), f"TITLE: {label} {title}", fontsize=16)
        pg.insert_text((x0 + 10, y0 + 120), f"DWG NO. {dn}    REV 0    SCALE NTS", fontsize=13)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    doc.close()


def pdf_scanned(path: Path):
    doc = fitz.open()
    pg = doc.new_page(width=A1L.width, height=A1L.height)
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 400, 280), False)
    pix.set_rect(pix.irect, (230, 230, 230))
    pg.insert_image(pg.rect, pixmap=pix)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    doc.close()


def pdf_encrypted(path: Path, dn: str):
    doc = fitz.open()
    pg = doc.new_page()
    pg.insert_text((50, 100), f"{dn} ANALYZER SPECIFICATION", fontsize=14)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")
    doc.close()


def pdf_aip(path: Path):
    doc = fitz.open()
    pg = doc.new_page()
    pg.insert_text((50, 100), "This document is protected by Microsoft Azure Information Protection.", fontsize=12)
    pg.insert_text((50, 130), "Open it with a supported viewer.", fontsize=12)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path)
    doc.close()


def xlsx(path: Path, title_rows: list[list], rows: list[list], props_title: str = ""):
    wb = Workbook()
    ws = wb.active
    ws.title = "Index"
    for r in title_rows + rows:
        ws.append(r)
    if props_title:
        wb.properties.title = props_title
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


def docx(path: Path, text: str, header: str = "", title: str = ""):
    path.parent.mkdir(parents=True, exist_ok=True)
    paras = "".join(f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>" for t in text.split("\n"))
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
           f'wordprocessingml/2006/main"><w:body>{paras}</w:body></w:document>')
    hdr = ('<?xml version="1.0" encoding="UTF-8"?><w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           f'<w:p><w:r><w:t>{header}</w:t></w:r></w:p></w:hdr>')
    core = ('<?xml version="1.0" encoding="UTF-8"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/'
            'metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f'<dc:title>{title}</dc:title></cp:coreProperties>')
    ct = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="xml" ContentType="application/xml"/></Types>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("word/document.xml", doc)
        z.writestr("word/header1.xml", hdr)
        z.writestr("docProps/core.xml", core)


def hwpx(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    sec = ('<?xml version="1.0" encoding="UTF-8"?><hs:sec xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
           'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph">'
           f'<hp:p><hp:run><hp:t>{text}</hp:t></hp:run></hp:p></hs:sec>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/hwp+zip")
        z.writestr("Contents/section0.xml", sec)


def drm_file(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"<!-- FasooSecureContainer -->" + b"\x00" * 200 + b"encrypted payload" * 50)


def zip_cp949(path: Path, members: dict[str, bytes]):
    """Write a zip whose names are raw CP949 bytes without the UTF-8 flag (what Windows' built-in zip does).
    Python's zipfile always flags non-ASCII names as UTF-8, so write ASCII placeholders of the same byte length
    and swap the bytes afterwards."""
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    swap = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i, (name, data) in enumerate(members.items()):
            raw = name.encode("cp949")
            ph = (f"~{i}~" + "x" * len(raw))[:len(raw)].encode()
            swap.append((ph, raw))
            z.writestr(zipfile.ZipInfo(ph.decode(), date_time=(2026, 11, 1, 12, 0, 0)), data, zipfile.ZIP_DEFLATED)
    b = buf.getvalue()
    for ph, raw in swap:
        assert b.count(ph) == 2, "placeholder must appear in the local header and the central directory only"
        b = b.replace(ph, raw)
    path.write_bytes(b)


def _bytes(fn, *a, **k) -> bytes:
    tmp = Path(__file__).parent / "_tmp_member"
    fn(tmp, *a, **k)
    b = tmp.read_bytes()
    tmp.unlink()
    return b


def make_alpha(root: Path):
    R = root / "ITB_Alpha"
    T = R / "02. Technical"
    pdf_doc(R / "01. Commercial" / "ITB-CM-0001 Instructions to Bidders.pdf", ["XYZ-CM-ITB-0001"], "INSTRUCTIONS TO BIDDERS", COMM_TEXT * 4)
    docx(R / "01. Commercial" / "Form of Tender.docx", "FORM OF TENDER\nThe bidder offers ...", title="Form of Tender")
    pdf_doc(T / "General" / "XYZ-GN-SP-0001_Rev0_Project Specification.pdf", ["XYZ-GN-SP-0001"], "PROJECT SPECIFICATION",
            "Units of measurement, site data, painting, insulation. " * 6)
    docx(T / "General" / "XYZ-GN-PRC-0002 Document Numbering Procedure.docx", "DOCUMENT NUMBERING PROCEDURE\nDiscipline codes: IN, PR, EL",
         header="XYZ-GN-PRC-0002 Rev A")
    pdf_doc(T / "Instrumentation" / "XYZ-IN-SP-0001_Rev.B_General Instrument Specification.pdf", ["XYZ-IN-SP-0001"],
            "GENERAL INSTRUMENT SPECIFICATION", INST_TEXT * 3, pages_per_doc=3)
    pdf_doc(T / "Instrumentation" / "XYZ-IN-SP-0002 Control Valve Specification.pdf", ["XYZ-IN-SP-0002"], "CONTROL VALVE SPECIFICATION",
            INST_TEXT * 2)
    pdf_doc(T / "Instrumentation" / "XYZ-IN-DS-0001 Pressure Transmitter Data Sheets.pdf",
            ["XYZ-IN-DS-0001", "XYZ-IN-DS-0002", "XYZ-IN-DS-0003"], "INSTRUMENT DATA SHEET", INST_TEXT, pages_per_doc=2)
    xlsx(T / "Instrumentation" / "XYZ-IN-LI-0001 Instrument Index.xlsx", [["INSTRUMENT INDEX", "", "XYZ-IN-LI-0001"], []],
         [["TAG", "SERVICE", "I/O"], ["10-PT-0601", "Pressure transmitter", "AI"], ["10-FV-0602", "Control valve", "AO"]])
    docx(T / "Instrumentation" / "XYZ-IN-PH-0001 ICSS Philosophy.docx", "ICSS PHILOSOPHY\n" + INST_TEXT, header="XYZ-IN-PH-0001")
    pdf_doc(T / "Instrumentation" / "XYZ-IN-CE-0001.pdf", ["XYZ-IN-CE-0001"], "CAUSE AND EFFECT DIAGRAM", INST_TEXT)
    pdf_drawing(T / "Process" / "XYZ-PR-PID-1001.pdf", [("XYZ-PR-PID-1001", "FEED SECTION")])
    pdf_drawing(T / "Process" / "XYZ-PR-PID-1002.pdf", [("XYZ-PR-PID-1002", "COMPRESSION")])
    pdf_drawing(T / "Process" / "P&ID set 1003-1005.pdf", [("XYZ-PR-PID-1003", "SHEET 1"), ("XYZ-PR-PID-1004", "SHEET 2"),
                                                           ("XYZ-PR-PID-1005", "SHEET 3")])
    pdf_drawing(T / "Process" / "XYZ-PR-PFD-0001 Process Flow Diagram.pdf", [("XYZ-PR-PFD-0001", "OVERALL")], label="PROCESS FLOW DIAGRAM")
    pdf_doc(T / "Electrical" / "XYZ-EL-SP-0001 Electrical Design Basis.pdf", ["XYZ-EL-SP-0001"], "ELECTRICAL DESIGN BASIS", ELEC_TEXT * 4)
    (T / "Electrical").mkdir(parents=True, exist_ok=True)
    (T / "Electrical" / "XYZ-EL-DW-0001 Single Line Diagram.dwg").write_bytes(b"AC1032" + b"\x00" * 500)
    pdf_doc(T / "Mechanical" / "XYZ-ME-DS-0001 Centrifugal Pump Data Sheet.pdf", ["XYZ-ME-DS-0001"], "CENTRIFUGAL PUMP DATA SHEET",
            "Pump, impeller, casing, bearings, seal plan, driver motor. " * 5)
    pdf_doc(T / "Mechanical" / "XYZ-ME-SP-0003 Compressor Package Specification.pdf", ["XYZ-ME-SP-0003"],
            "COMPRESSOR PACKAGE SPECIFICATION", MECH_PKG_TEXT * 4, pages_per_doc=2)
    pdf_drawing(T / "Civil" / "XYZ-CV-DW-0001 Foundation Layout.pdf", [("XYZ-CV-DW-0001", "FOUNDATION LAYOUT")], label="")
    hwpx(T / "HSE" / "XYZ-HS-RP-0001 HAZOP Report.hwpx", "HAZOP REPORT 위험성 검토 보고서. 안전 환경 소방.")
    pdf_scanned(R / "Scanned" / "old_drawing_scan.pdf")
    pdf_encrypted(R / "Secure" / "XYZ-IN-SP-0009 Analyzer Specification.pdf", "XYZ-IN-SP-0009")
    pdf_aip(R / "Secure" / "XYZ-IN-SP-0010 Metering Specification.pdf")
    drm_file(R / "Secure" / "XYZ-IN-LI-0002 IO List.xlsx")
    inner_zip = _bytes(zip_cp949, {"계장_표준도면_XYZ-IN-SD-0001.pdf": _bytes(
        pdf_drawing, [("XYZ-IN-SD-0001", "INSTRUMENT HOOK-UP STANDARD")], label="TYPICAL HOOK-UP DRAWING")})
    zip_cp949(R / "Vendor_List.zip", {
        "벤더/XYZ-GN-VL-0001 Approved Vendor List.xlsx": _bytes(xlsx, [["APPROVED VENDOR LIST"]], [["ITEM", "VENDOR"], ["Transmitter", "A"]]),
        "Instrument_Std.zip": inner_zip,
    })
    dup = R / "99. Old"
    dup.mkdir(parents=True, exist_ok=True)
    (dup / "copy of spec.pdf").write_bytes((T / "Instrumentation" / "XYZ-IN-SP-0001_Rev.B_General Instrument Specification.pdf").read_bytes())
    (R / "readme.txt").write_text("Bid package for project Alpha. See ITB.", encoding="utf-8")
    eml = ("Subject: TQ-001 Clarification on DCS scope\r\nFrom: client@example.com\r\nContent-Type: text/plain\r\n\r\n"
           "Please clarify the DCS and SIS vendor package interface.\r\n")
    (R / "Clarification").mkdir(parents=True, exist_ok=True)
    (R / "Clarification" / "TQ-001.eml").write_bytes(eml.encode())
    (R / "Thumbs.db").write_bytes(b"x")
    return R


def make_beta(root: Path):
    R = root / "ITB_Beta"
    pdf_doc(R / "J" / "2468-10-J-SPC-001 Instrument Specification.pdf", ["2468-10-J-SPC-001"], "INSTRUMENT SPECIFICATION", INST_TEXT * 2)
    pdf_doc(R / "J" / "2468-10-J-DTS-002 Flow Meter Data Sheet.pdf", ["2468-10-J-DTS-002"], "FLOW METER DATA SHEET", INST_TEXT)
    xlsx(R / "J" / "2468-20-J-LST-003 IO List.xlsx", [["I/O LIST"]], [["TAG", "IO"], ["PT-1", "AI"]])
    pdf_doc(R / "E" / "2468-10-E-SPC-001 Electrical Specification.pdf", ["2468-10-E-SPC-001"], "ELECTRICAL SPECIFICATION", ELEC_TEXT * 3)
    pdf_doc(R / "E" / "2468-20-E-LST-002 Load List.pdf", ["2468-20-E-LST-002"], "ELECTRICAL LOAD LIST", ELEC_TEXT)
    pdf_doc(R / "M" / "2468-10-M-DTS-001 Pump Data Sheet.pdf", ["2468-10-M-DTS-001"], "PUMP DATA SHEET", "Pump casing impeller. " * 8)
    pdf_doc(R / "M" / "2468-10-M-SPC-002 Vessel Specification.pdf", ["2468-10-M-SPC-002"], "PRESSURE VESSEL SPECIFICATION",
            "Vessel shell head nozzle. " * 8)
    pdf_drawing(R / "P" / "2468-10-P-DWG-101.pdf", [("2468-10-P-DWG-101", "UNIT 10")])
    pdf_drawing(R / "P" / "2468-20-P-DWG-102.pdf", [("2468-20-P-DWG-102", "UNIT 20")])
    # 'Q' = this client's (made-up) code for telecom-instrument systems: not in the dictionary, numbers only in names
    pdf_doc(R / "Q" / "2468-10-Q-SPC-001.pdf", ["2468-10-Q-SPC-001"], "SYSTEM SPECIFICATION", "General requirements. " * 5, cover_big=False)
    pdf_doc(R / "Q" / "2468-10-Q-SPC-002.pdf", ["2468-10-Q-SPC-002"], "SYSTEM SPECIFICATION", "General requirements. " * 5, cover_big=False)
    pdf_doc(R / "Q" / "2468-20-Q-SPC-003.pdf", ["2468-20-Q-SPC-003"], "SYSTEM SPECIFICATION", "General requirements. " * 5, cover_big=False)
    pdf_doc(R / "G" / "2468-00-G-PRC-001 Coordination Procedure.pdf", ["2468-00-G-PRC-001"], "COORDINATION PROCEDURE", "Procedure. " * 9)
    pdf_doc(R / "G" / "2468-00-G-SOW-002 Scope of Work.pdf", ["2468-00-G-SOW-002"], "SCOPE OF WORK", "Scope of work for EPC. " * 9)
    return R


if __name__ == "__main__":
    d = Path(sys.argv[1] if len(sys.argv) > 1 else "fixture")
    a, b = make_alpha(d), make_beta(d)
    print("made", a, b)
