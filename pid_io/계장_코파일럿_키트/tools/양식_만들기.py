"""계장 코파일럿 키트 - 7종 양식 만들기.

A_팀기준값.csv (숫자 기준 한 곳)를 읽어 F_7종_양식/ 의 00~06 · checkpoint · 구조화 데이터 양식을 다시 만든다.
엔지니어가 CSV를 고친 뒤 이 스크립트를 돌리면 양식의 기본값(02 fields default_value, 03 steps 참조)이 따라온다.

    python tools/양식_만들기.py          (키트 폴더에서)

양식은 '팀 범위 · 규칙 · 기준값'만 채우고, 프로젝트 결과 · 승인 칸은 비워 둔다 (status DRAFT_NOT_READY).
"""
import csv
import json
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
OUT = KIT / "F_7종_양식"
SCHEMA = "AI3D-HANDOFF-1.1"
PROFILE = "T1-CI"
KIT_REV = "TEAM-R03"
META = {"schema_version": SCHEMA, "profile_id": PROFILE, "scope_rev": "scopeRev01", "rule_rev": "ruleRev01", "model_rev": "R01"}

# ------------------------------------------------------------------ 기준값
K = {}
# 엑셀이 'CSV (쉼표로 분리)'로 저장하면 CP949가 되므로 둘 다 읽는다
_raw = (KIT / "A_팀기준값.csv").read_bytes()
try:
    _txt = _raw.decode("utf-8-sig")
except UnicodeDecodeError:
    _txt = _raw.decode("cp949")
    (KIT / "A_팀기준값.csv").write_text(_txt, encoding="utf-8-sig")   # UTF-8(BOM)으로 되돌려 저장
for r in csv.DictReader(_txt.splitlines()):
    K[r["ID"]] = r


def kv(k):
    return K[k]["값"]


# ------------------------------------------------------------------ 범위 (C 파일 8절과 같아야 함)
DIRECT = [
    # scope_id, item_name, item_type, spec, unit, rule_id, include, exclude, layer
    ("CI-JB", "필드 · Skid 정션박스", "JUNCTION_BOX", "크기 K-JB-01 · 사양 K-JB-18", "EA", "R-JB",
     "필드 계기 · 패키지 경계 안 계기를 받는 JB (분리 묶음별)",
     "패키지 제어반(UCP) 내부 단자 · IRP · 마샬링 캐비닛 · 벤더 Skid 내부 JB(벤더 공급)", "inst_jb"),
    ("CI-CB-FIELD", "분기 케이블 (계기 → JB)", "CABLE", "K-CB-01 · K-CB-02 · K-CB-03", "m", "R-CB-FIELD",
     "하드와이어 IO 1점 = 1가닥, 계기 → 필드/Skid JB",
     "스페어 IO · 소프트 태그 · IO 없는 계기 · 벤더 PLC IO · 룸 안 계기 · 계기 전원 · 튜빙", "-"),
    ("CI-CB-MULTI", "JB 멀티 케이블 (JB → 룸)", "CABLE", "K-CB-04 · K-CB-05", "m", "R-CB-MULTI",
     "필드 · Skid JB마다 1가닥, JB → 도착 룸(K-GEN-04)", "룸 안 캐비닛 간 배선", "inst_cable"),
    ("CI-CB-PKG", "패키지 직결 멀티 (UCP → 룸)", "CABLE", "K-CB-04 · K-CB-06", "m", "R-CB-PKG",
     "패키지 하드와이어 인터페이스 신호 (K-IO-08), 패키지 · 시스템 · 신호마다", "패키지 내부 배선(벤더)", "inst_cable"),
    ("CI-CB-IRP", "IRP 멀티 (IRP → 룸)", "CABLE", "K-CB-04 · K-CB-06", "m", "R-CB-IRP",
     "MCC 신호의 IRP → 룸 구간 (K-IO-11)", "MCC ↔ IRP 배선 (전기 범위)", "inst_cable"),
    ("CI-CB-COMM", "통신 케이블 (패키지 · IRP → 룸)", "CABLE", "K-CB-08", "m", "R-CB-COMM",
     "패키지 PLC 통신 포트마다 1가닥 (K-IO-09)", "룸 안 네트워크 · 스위치 패치", "inst_cable"),
    ("CI-TR-LADDER", "사다리 트레이 (랙 위 + 드롭)", "CABLE_TRAY", "폭 K-TR-01 × 높이 K-TR-02, 구분 신호/통신/IS, 드롭 K-TR-18", "m", "R-TR-LADDER",
     "간선 케이블이 지나가는 랙(오버브리지 · 서브 랙 포함) 위 구간 (적층은 길이 × 단) + 랙 → JB 드롭 트레이(수직)",
     "분기 케이블용 Perforated · 랙 밖 AG 사다리 · 서포트 · 전기 트레이", "inst_tray"),
    ("CI-UG-TRENCH", "UG 케이블 트렌치", "TRENCH", "폭 K-UG-01, 유효 높이 K-UG-02", "m", "R-UG-TRENCH",
     "랙 밖 간선 구간 (K-RT-03)", "도로 횡단 덕트 · 토목 굴착 · 되메우기(토목) · 전기 트렌치", "inst_tray"),
]
NONDIRECT = [
    ("CI-X-INST", "계기 (수량)", "INSTRUMENT", "OUT_OF_SCOPE", "이번 팀 범위 아님. 케이블 산출의 중간값으로만 씀 (evidence/INSTRUMENTS.csv)"),
    ("CI-X-IO", "IO 점수", "IO", "OUT_OF_SCOPE", "이번 팀 범위 아님. 케이블 · JB 산출의 중간값으로만 씀"),
    ("CI-X-PERF", "Perforated 트레이 (분기)", "CABLE_TRAY", "OUT_OF_SCOPE", "팀 결정 2026-12-01 (사다리 · 트렌치 · JB · 케이블만)"),
    ("CI-X-SUP", "트레이 · 트렌치 서포트", "SUPPORT", "OUT_OF_SCOPE", "팀 결정 2026-12-01"),
    ("CI-X-AGTRAY", "랙 밖 AG 사다리 트레이", "CABLE_TRAY", "OUT_OF_SCOPE", "랙 밖 간선은 UG 트렌치(K-RT-03). AG로 바꾸면 서포트가 필요해 범위 재확인"),
    ("CI-X-MCCIRP", "MCC ↔ IRP 배선", "CABLE", "OTHER_PACKAGE", "전기(T1-EL) 범위"),
    ("CI-X-VENDOR", "벤더 패키지 내부 계기 · 배선", "PACKAGE", "OTHER_PACKAGE", "벤더 공급 범위"),
    ("CI-X-FG", "F&G 검지기 · 경보", "INSTRUMENT", "HOLD", "P&ID에 없음. 포함 여부와 개략값 기준(면적당 개수 등) 결정 필요"),
]
DIRECT_IDS = [d[0] for d in DIRECT]

SOURCES = [
    {"source_id": "SRC-3D", "filename": "<배관팀 3D HTML 실제 파일명>", "revision": "<Rev>", "authority": "SEED_PROTOTYPE",
     "checksum": "<SHA-256>", "note": "이 프로젝트의 기준 원본(baseline). 읽기만"},
    {"source_id": "SRC-PID", "filename": "<P&ID 파일명>", "revision": "<Rev>", "authority": "VERIFIED_SOURCE", "checksum": None, "note": "계기 · 패키지 · 신호"},
    {"source_id": "SRC-PFD", "filename": "<PFD 파일명>", "revision": "<Rev>", "authority": "VERIFIED_SOURCE", "checksum": None, "note": "장비 · 유닛 대조"},
    {"source_id": "SRC-PLOT", "filename": "<PLOT PLAN 파일명>", "revision": "<Rev>", "authority": "VERIFIED_SOURCE", "checksum": None, "note": "룸 · 도로 · 3D 대조"},
    {"source_id": "SRC-IDX", "filename": "<Instrument Index 파일명 - 없으면 이 줄 삭제>", "revision": "<Rev>", "authority": "VERIFIED_SOURCE", "checksum": None, "note": "있으면 계기 목록 우선"},
    {"source_id": "SRC-KIT-A", "filename": "A_팀기준값.csv", "revision": KIT_REV, "authority": "REFERENCE", "checksum": None,
     "note": "계장팀 기준값. 공종 책임자 승인 후 APPROVED_ENGINEERING"},
    {"source_id": "SRC-KIT-B", "filename": "B_계장_3D_그리기_방법.md", "revision": KIT_REV, "authority": "REFERENCE", "checksum": None, "note": "그리기 규칙 D-xx"},
    {"source_id": "SRC-KIT-C", "filename": "C_계장_물량_기준.md", "revision": KIT_REV, "authority": "REFERENCE", "checksum": None, "note": "물량 규칙 C-xx"},
    {"source_id": "SRC-CAT", "filename": "케이블 외경 (제조사 공개 카탈로그 검색값)", "revision": "2026-11", "authority": "REFERENCE", "checksum": None,
     "note": "K-CB-12~15. 회사 데이터시트 오면 교체"},
]

# ------------------------------------------------------------------ 규칙 steps (C 파일과 같은 말)
RULES = {
    "R-JB": ("정션박스 개수 · 크기 · 자리", ["K-JB-01", "K-JB-02", "K-JB-03", "K-JB-04", "K-JB-05", "K-JB-06", "K-JB-07", "K-JB-08", "K-JB-09",
             "K-JB-10", "K-JB-11", "K-JB-12", "K-JB-13", "K-JB-14", "K-JB-15"], [
        ("S1", "분리 묶음 = (가는 길: 필드/Skid, 유닛 K-JB-05, 시스템 K-JB-06, 신호 K-JB-07~09, IS K-JB-10). 묶음이 다르면 같은 JB 금지 (C-JB-01)", "groups"),
        ("S2", "묶음마다 서쪽 · 북쪽 계기부터 반경 K-JB-03 안 계기를 한 JB로. 한 JB 최대 가닥 = floor(max(K-JB-01) / (1 + K-JB-02)) (C-JB-02)", "clusters"),
        ("S3", "JB 크기 = K-JB-01 중 n × (1 + K-JB-02) 이상인 최소값, RTD는 T (C-JB-03)", "jb_size"),
        ("S4", "사용 ≤ K-JB-04인 JB는 같은 묶음 가까운 JB(반경 × 2 안)에 크기 여유 있으면 합침 (C-JB-04)", "merged"),
        ("S5", "자리: 묶음 중심 K-JB-12 안 랙 기둥 자리(기둥에서 바깥 K-JB-13) 우선, 없으면 장비 자리(외곽에서 K-JB-14). 랙 칸 · 3D 장비 상자 안 금지. 비용 = 분기 길이 합 + 멀티 경로 길이, 자리당 최대 K-JB-15 (C-JB-05 · 06)", "jb_slot"),
        ("S6", "자리 확정 뒤 계기를 가장 가까운 같은 묶음 JB로 재배정 2회 → 크기 재계산. 번호 JB-nnn 제어실 경로 가까운 순 (C-JB-06 · 07)", "jb_list"),
        ("S7", "출력 = JB 개수 (크기 · 종류 · 시스템별)", "CI-JB")]),
    "R-CB-FIELD": ("분기 케이블 길이 (계기 → JB)", ["K-CB-01", "K-CB-02", "K-CB-03", "K-CB-09", "K-CB-10", "K-RT-08", "K-JB-16", "K-GEN-01", "K-GEN-02"], [
        ("S1", "하드와이어 IO 1점 = 1가닥. 사양 AI · AO · DI = K-CB-01, DO = K-CB-02, RTD = K-CB-03 (C-CB-01)", "field_cables"),
        ("S2", "d = |ΔX| + |ΔZ| + |EL(K-RT-08) − EL(K-JB-16)|, 수평 < K-CB-10이면 K-CB-10 (C-CB-02)", "d"),
        ("S3", "L = ceil(d × K-CB-09 × (1 + K-GEN-01) / K-GEN-02) × K-GEN-02", "length"),
        ("S4", "출력 = 사양별 m 합 (가닥 수 같이 표시)", "CI-CB-FIELD")]),
    "R-CB-MULTI": ("JB 멀티 케이블 길이 (JB → 룸)", ["K-RT-10", "K-RT-11", "K-RT-12", "K-RT-13", "K-CB-04", "K-CB-05", "K-RT-01", "K-RT-02", "K-RT-04", "K-RT-05", "K-RT-06", "K-RT-07", "K-RT-09", "K-TR-09", "K-GEN-01", "K-GEN-02", "K-GEN-04"], [
        ("S1", "JB당 1가닥, 크기 = JB 크기 (K-CB-05), 굵기 · 차폐 K-CB-04 (C-CB-03)", "multi_cables"),
        ("S2", "경로: 3D 위 1 m 격자 4방향, 랙 칸 비용 1 / 랙 밖 K-RT-02, 3D 장비 상자 · 기초 · 건물 통과 불가, 경계석 · 전기 띠 K-RT-12 안 막음. 룸(K-GEN-04)에서 최단 경로 (C-RT-01)", "route"),
        ("S3", "랙 칸 = 3D 랙 중심선 ± (폭/2 + K-RT-06). 경로 · 트레이 종류 · 높이 모두 이 한 가지 판정 (C-RT-02)", "rack_cells"),
        ("S4", "높이: 랙 칸 = 그 랙 cable_el (K-TR-09), 랙 밖 = K-RT-07, 출발 JB 중심 EL → 룸 인입 K-RT-09. 오르내림 높이 합산, 라이저는 랙 밖 · 금지 위치(K-RT-13) 피함, 메인 트레이 아래로 빠짐 (C-RT-03)", "path_3d"),
        ("S5", "L = ceil((수평 + 오르내림) × (1 + K-GEN-01) / K-GEN-02) × K-GEN-02 (C-RT-04)", "length"),
        ("S6", "출력 = 사양별 m 합", "CI-CB-MULTI")]),
    "R-CB-PKG": ("패키지 직결 멀티 (UCP → 룸)", ["K-IO-07", "K-IO-08", "K-CB-04", "K-CB-06", "K-JB-02", "K-GEN-01", "K-GEN-02"], [
        ("S1", "패키지 · 시스템 · 아날로그/디지털마다 1가닥, 점수 = K-IO-08 합 (C-CB-04)", "pkg_groups"),
        ("S2", "크기 = K-CB-06 중 점수 × (1 + K-JB-02) 이상 최소, 48P 넘으면 나눔", "size"),
        ("S3", "출발 = 패키지 제어반 (모르면 패키지 장비 중심, 추정 표시), 경로 · 길이는 R-CB-MULTI S2~S5", "length"),
        ("S4", "출력 = 사양별 m 합", "CI-CB-PKG")]),
    "R-CB-IRP": ("IRP 멀티 (IRP → 룸)", ["K-IO-10", "K-IO-11", "K-CB-04", "K-CB-06", "K-JB-02", "K-GEN-01", "K-GEN-02"], [
        ("S1", "MCC 신호(K-IO-10)를 시스템 · 신호별로 묶음, 출발 = 전기실 IRP (K-IO-11). MCC ↔ IRP는 안 셈 (C-CB-05)", "irp_groups"),
        ("S2", "크기 = K-CB-06 중 점수 × (1 + K-JB-02) 이상 최소", "size"),
        ("S3", "경로 · 길이 = R-CB-MULTI S2~S5", "length"),
        ("S4", "출력 = 사양별 m 합", "CI-CB-IRP")]),
    "R-CB-COMM": ("통신 케이블", ["K-IO-09", "K-CB-08", "K-GEN-01", "K-GEN-02"], [
        ("S1", "패키지 통신 포트마다 1가닥 (K-IO-09), 사양 K-CB-08 (C-CB-06)", "comm_cables"),
        ("S2", "경로 · 길이 = R-CB-MULTI S2~S5", "length"),
        ("S3", "출력 = 사양별 m 합", "CI-CB-COMM")]),
    "R-TR-LADDER": ("사다리 트레이 (랙 위 + 드롭)", ["K-TR-17", "K-TR-18", "K-TR-01", "K-TR-02", "K-TR-03", "K-TR-04", "K-TR-05", "K-TR-06", "K-TR-07", "K-TR-08", "K-CB-12", "K-CB-13", "K-CB-14", "K-CB-15", "K-RT-05"], [
        ("S0", "받침 구조물(랙 · 오버브리지 · 서브 랙)이 3D에 있는 칸에만 사다리 트레이. 받침 없으면 트레이 없음 - 물량 · 그림 모두 (K-TR-17, C-TR-00)", "supported_cells"),
        ("S1", "간선 경로를 1 m 격자 변으로 쪼개 변마다 지나가는 케이블 목록. 같은 목록이 지나가는 일직선 = 구간 1개. 받침 있는 랙 칸 구간만 (C-TR-01)", "segments"),
        ("S2", "구분: 신호 / 통신(K-TR-06) / IS(K-TR-07) (C-TR-02)", "classes"),
        ("S3", "A = Σ π/4 × OD² (OD = K-CB-12~15). 폭 = K-TR-01 중 A ≤ 폭 × K-TR-02 × K-TR-03 최소. 900으로 넘치면 n = ceil(A / (900 × K-TR-02 × K-TR-03)) 단 (C-TR-03)", "width_tiers"),
        ("S4", "드롭 트레이: 랙 경로 JB마다 K-TR-18 한 단, 길이 = JB 윗면 ~ 메인 트레이 바닥(수직) + 랙 밖 수평 (C-TR-07)", "drops"),
        ("S5", "raw = Σ 구간 길이 × 단 (구분 · 폭별) + 드롭(수직) 따로 한 줄, margin = raw × K-TR-08 (따로 적음) (C-TR-05)", "CI-TR-LADDER")]),
    "R-UG-TRENCH": ("UG 케이블 트렌치", ["K-RT-12", "K-UG-01", "K-UG-02", "K-UG-03", "K-UG-04", "K-UG-05", "K-RT-03", "K-RT-07", "K-RT-05"], [
        ("S1", "R-TR-LADDER S1의 구간 중 받침 있는 랙 칸이 아닌 간선 구간 (K-RT-03). 중심선 · 끝점은 기초 · 경계석 · 전기 띠 밖 (K-RT-12, C-UG-00)", "segments"),
        ("S2", "폭 = K-UG-01 중 A ≤ 폭 × K-UG-02 × K-UG-03 최소, 1200 넘치면 브래킷 단 추가 (C-UG-01)", "width"),
        ("S3", "번호: 분기 없이 이어지고 폭 · 단이 같으면 한 줄 = UG-nnn, 구간 UG-nnn/k (C-UG-02)", "runs"),
        ("S4", "raw = Σ 길이 (폭별), margin = raw × K-UG-05 따로 (C-UG-03)", "CI-UG-TRENCH")]),
}


def write_json(name, obj):
    (OUT / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    OUT.mkdir(exist_ok=True)
    all_scope = DIRECT_IDS + [n[0] for n in NONDIRECT]

    # 00
    write_json("00_manifest.json", {
        **META, "task_id": "T1", "discipline_id": "CI", "instruction_rev": "R9-G6", "status": "DRAFT_NOT_READY",
        "scope_approval": {"by": "", "date": "", "rev": META["scope_rev"]},
        "engineering_approval": {"by": "", "date": "", "rev": META["rule_rev"], "status": "PENDING"},
        "sources": SOURCES,
        "expected_scope_ids": all_scope,
        "model_required_scope_ids": DIRECT_IDS,
        "required_standard_codes": [], "linked_standard_codes": [],
        "gate_results": [{"gate_id": f"G{i}", "status": "HOLD", "evidence": "", "reviewed_by": ""} for i in range(1, 7)],
        "issues": [{"issue_id": "IS-FG", "status": "OPEN", "scope_ids": ["CI-X-FG"],
                    "reason": "F&G 검지기 · 경보가 P&ID에 없음", "action": "포함 여부 · 개략값 기준 결정", "owner": "계장 공종 책임자"}],
        "correction_policy": "원도 표시값 / AI 판독값 / 엔지니어 수정값을 evidence/CORRECTIONS.csv에 분리 기록",
        "margin_policy": "피팅 · 여유 할증(K-TR-08 · K-UG-05)은 05 margin_value로 raw와 분리",
        "_kit": {"kit_rev": KIT_REV, "note": "계장팀 키트 양식. <...> 칸과 빈칸을 프로젝트 값으로 채움. 승인 칸은 사람만."},
    })

    # 01
    head = "scope_id,scope_kind,item_name,item_type,spec,unit,work_master_code,source_discipline,owner,disposition,rule_id,include_boundary,exclude_boundary,source_id,locator,approval_by,approval_date".split(",")
    with open(OUT / "01_scope.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(head)
        for sid, name, typ, spec, unit, rid, inc, exc, _ in DIRECT:
            w.writerow([sid, "QUANTITY", name, typ, spec, unit, "", "CI", "CI", "DIRECT", rid, inc, exc, "SRC-KIT-C", f"C 파일 8절 {sid}", "", ""])
        for sid, name, typ, disp, why in NONDIRECT:
            owner = "EL" if sid == "CI-X-MCCIRP" else "VENDOR" if sid == "CI-X-VENDOR" else "CI"
            w.writerow([sid, "QUANTITY", name, typ, "", "", "", "CI", owner, disp, "", "", why, "SRC-KIT-C", "C 파일 8절", "", ""])

    # 02
    fields = []
    for k, r in K.items():
        fields.append({"field_id": k, "entity_id": "E-PARAM", "path": f"params.{k}", "data_type": "string", "unit": r["단위"],
                       "required": True, "input_mode": "APPROVED_DEFAULT", "source_id": "SRC-KIT-A", "locator": f"A_팀기준값.csv {k}",
                       "missing_action": "HOLD", "default_value": r["값"], "approved_by": "",
                       "default_application": f"{r['이름']} - {r['설명 (코파일럿이 이렇게 씀)']} (프로젝트에서 바꾸면 input_mode PROJECT + 근거)"})
    proj = [
        ("F-INST-TAG", "E-INSTRUMENT", "instruments[].tag", "string", "-", "계기 태그 (원천 그대로)"),
        ("F-INST-FUNC", "E-INSTRUMENT", "instruments[].function", "string", "-", "기능코드"),
        ("F-INST-UNIT", "E-INSTRUMENT", "instruments[].unit", "string", "-", "유닛(트레인)"),
        ("F-INST-SYS", "E-INSTRUMENT", "instruments[].system", "string", "-", "DCS / ESD / F&G"),
        ("F-INST-PKG", "E-INSTRUMENT", "instruments[].package", "string", "-", "벤더 경계 안이면 패키지 이름"),
        ("F-INST-XYZ", "E-INSTRUMENT", "instruments[].xyz", "array", "m", "3D 좌표 + 위치 근거(확인/추정)"),
        ("F-PKG-MODE", "E-PACKAGE", "packages[].mode", "string", "-", "혼합 / 전부 하드와이어 / 벤더PLC+통신"),
        ("F-RACK-AXIS", "E-RACK", "racks[].axis", "array", "m", "3D 랙 중심선 시작 · 끝"),
        ("F-RACK-W", "E-RACK", "racks[].width", "number", "m", "3D 랙 폭"),
        ("F-RACK-EL", "E-RACK", "racks[].cable_el", "number", "m", "케이블 단 EL (K-TR-09)"),
        ("F-EQ-BOX", "E-EQUIPMENT", "equipment[].box", "array", "m", "3D 장비 상자 최소 · 최대"),
        ("F-ROOM-XYZ", "E-ROOM", "rooms[].xyz", "array", "m", "CCR · IRP 위치"),
        ("F-RACK-COL", "E-RACK", "racks[].columns", "array", "m", "랙 기둥 위치 (JB 자리 · 라이저 금지 위치)"),
        ("F-RACK-RAIL", "E-RACK", "racks[].inner_rail", "array", "m", "랙 안쪽 난간 · 워크웨이 선 (K-TR-16)"),
        ("F-SITE-BLOCK", "E-SITE", "site.blocked[]", "array", "m", "장비 기초 · 도로 경계석 · UG 전기 띠 (경로 · 트렌치 금지)"),
        ("F-3D-REV", "E-SITE", "baseline.revision", "string", "-", "배관 3D Rev · SHA-256 (바뀌면 Q1부터 다시, C-IN-04)"),
    ]
    for fid, ent, path, dt, unit, why in proj:
        mode = "REFERENCE" if ent in ("E-RACK", "E-EQUIPMENT", "E-SITE") else "PROJECT"
        fields.append({"field_id": fid, "entity_id": ent, "path": path, "data_type": dt, "unit": unit, "required": True,
                       "input_mode": mode, "source_id": "SRC-3D" if mode == "REFERENCE" or fid in ("F-INST-XYZ", "F-ROOM-XYZ") else "SRC-PID",
                       "locator": "<S01에서 채움>", "missing_action": "HOLD", "default_value": None, "approved_by": "",
                       "default_application": why})
    write_json("02_input_model_contract.json", {
        **META,
        "coordinate_system": {"id": "CS-3D", "axes": "<S01: 예 X 동 · Y 위(EL) · Z 남>", "origin": "<S01: 배관 3D 원점>", "length_unit": "m",
                              "source_id": "SRC-3D", "locator": "<배관 3D 좌표 정의 위치>"},
        "entities": [
            {"entity_id": "E-PARAM", "id_key": "K-ID", "representation": "TABLE", "source_id": "SRC-KIT-A", "locator": "A_팀기준값.csv"},
            {"entity_id": "E-INSTRUMENT", "id_key": "tag", "representation": "ATTRIBUTE", "source_id": "SRC-PID", "locator": "<S01>"},
            {"entity_id": "E-PACKAGE", "id_key": "package", "representation": "ATTRIBUTE", "source_id": "SRC-PID", "locator": "<S01>"},
            {"entity_id": "E-EQUIPMENT", "id_key": "tag", "representation": "GEOMETRY", "source_id": "SRC-3D", "locator": "<S01>"},
            {"entity_id": "E-RACK", "id_key": "rack_id", "representation": "GEOMETRY", "source_id": "SRC-3D", "locator": "<S01>"},
            {"entity_id": "E-ROOM", "id_key": "room_id", "representation": "GEOMETRY", "source_id": "SRC-3D", "locator": "<S01>"},
            {"entity_id": "E-SITE", "id_key": "block_id", "representation": "GEOMETRY", "source_id": "SRC-3D", "locator": "<S01>"},
            {"entity_id": "E-JB", "id_key": "object_id (JB-nnn)", "representation": "GEOMETRY", "source_id": "SRC-KIT-C", "locator": "C-JB"},
            {"entity_id": "E-CABLE", "id_key": "object_id (C/MC/FO-nnn)", "representation": "GEOMETRY", "source_id": "SRC-KIT-C", "locator": "C-CB · C-RT"},
            {"entity_id": "E-ROUTE_SEGMENT", "id_key": "object_id (TR-nnn · UG-nnn/k)", "representation": "GEOMETRY", "source_id": "SRC-KIT-C", "locator": "C-TR · C-UG"},
            {"entity_id": "E-FITTING", "id_key": "object_id (FT-nnn)", "representation": "GEOMETRY", "source_id": "SRC-KIT-B", "locator": "D-25"},
        ],
        "fields": fields,
        "interfaces": [
            {"interface_id": "IF-PI-3D", "provider": "PI", "consumer": "CI", "field_ids": ["F-RACK-AXIS", "F-RACK-W", "F-RACK-EL", "F-EQ-BOX"],
             "join_key": "rack_id · 장비 tag", "boundary": "배관 3D는 읽기만, 계장이 비킴 (K-GEN-05)", "approved_by": "", "approval_date": "", "status": "PROPOSED"},
            {"interface_id": "IF-EL-LANE", "provider": "CI", "consumer": "EL", "field_ids": ["K-TR-10", "K-TR-12"],
             "join_key": "rack_id · route_segment", "boundary": "랙 폭 계장 차선 K-TR-10, 전기는 반대쪽 절반. 공용 트레이 없음", "approved_by": "", "approval_date": "", "status": "PROPOSED"},
            {"interface_id": "IF-EL-MCC", "provider": "EL", "consumer": "CI", "field_ids": ["K-IO-10", "K-IO-11"],
             "join_key": "모터 tag · IRP", "boundary": "MCC ↔ IRP 전기, IRP → 룸 계장 (CI-CB-IRP)", "approved_by": "", "approval_date": "", "status": "PROPOSED"},
            {"interface_id": "IF-VENDOR", "provider": "VENDOR", "consumer": "CI", "field_ids": ["F-PKG-MODE", "K-IO-08", "K-IO-09"],
             "join_key": "package", "boundary": "패키지 제어반 단자까지 벤더, 그 뒤 계장", "approved_by": "", "approval_date": "", "status": "PROPOSED"},
        ],
        "interface_assessment": "계기 · 케이블 중복 없음: IO 1점 = 분기 1가닥, JB당 멀티 1. 전기와 트레이 공유 없음(차선 분리). 승인 전 PROPOSED.",
    })

    # 03
    rules = []
    for sid, *_rest in DIRECT:
        rid = _rest[4]
        title, inputs, steps = RULES[rid]
        unit = _rest[3]
        rules.append({
            "rule_id": rid, "title": title, "rule_kind": "QUANTITY", "scope_ids": [sid], "input_field_ids": inputs,
            "preconditions": "S02 범위 승인 · S01 계기 목록 확인 · 배관 3D 랙 · 장비 읽기 완료",
            "steps": [{"step_id": a, "operation": b, "result_key": c} for a, b, c in steps],
            "outputs": [{"scope_id": sid, "result_key": sid, "unit": unit}],
            "grouping": "사양 · 크기 · 폭 · 구분별 (01 spec 참고)",
            "deduplication": "IO 1점 = 1가닥, 같은 태그 여러 시트는 하나 (확인 필요 표시), 케이블은 한 구간에 한 번",
            "rounding": "케이블 길이 K-GEN-02 단위 올림, JB · 트레이는 정수 · 표준 규격" if unit != "EA" else "개수(정수)",
            "exceptions": "C 파일 2절 '케이블 없음' 행 · 범위 밖 항목(01 OUT_OF_SCOPE · OTHER_PACKAGE)",
            "missing_policy": "HOLD",
            "evidence": [{"source_id": "SRC-KIT-C", "locator": f"C 파일 {rid}"}, {"source_id": "SRC-KIT-A", "locator": ", ".join(inputs)}],
            "status": "DRAFT", "approved_by": "", "approval_date": "",
        })
    write_json("03_engineering_rules.json", {**META, "rules": rules})

    # 04
    cases = [
        ("TC-NORMAL-01", "NORMAL", "확인된 계기 목록 · 배관 3D 그대로", {}, False),
        ("TC-CHANGED-JB60", "CHANGED", "JB 크기 목록을 60/80으로 (K-JB-01)", {"K-JB-01": "60/80"}, False),
        ("TC-CHANGED-MOVE", "CHANGED", "JB 하나를 다른 랙 기둥 자리로 옮김 (사람 결정)", {"jb_move": "<JB 번호 → 자리>"}, False),
        ("TC-CHANGED-PKG", "CHANGED", "패키지 하나의 연결 방식 혼합 → 벤더PLC+통신", {"package_mode": "<패키지 → 벤더PLC+통신>"}, False),
        ("TC-CHANGED-3D", "CHANGED", "배관 3D 새 Rev (PLOT 변경 반영) → Q1부터 다시, 계장이 따라감 (C-IN-04)", {"baseline": "<새 배관 3D 파일 · Rev>"}, False),
        ("TC-MISSING-RACKEL", "MISSING", "랙 하나의 cable_el 제거 → 그 랙 위 트레이 · 케이블 HOLD", {"remove": "F-RACK-EL <랙 id>"}, False),
        ("TC-MISSING-SYS", "MISSING", "계기 하나의 시스템(DCS/ESD) 제거 → 그 계기 케이블 · JB HOLD", {"remove": "F-INST-SYS <태그>"}, False),
        ("TC-HOLDOUT-01", "HOLDOUT", "독립 실적 (끝난 프로젝트 또는 수기 계산서, 보정에 안 쓴 자료)", {"source": "<실적 자료 · 구역>"}, True),
    ]
    write_json("04_test_inputs.json", {**META, "cases": [
        {"case_id": c, "test_type": t, "rule_ids": [d[5] for d in DIRECT], "scope_ids": DIRECT_IDS,
         "input_data": {"description": d, "changes": ch}, "source_id": "SRC-PID" if not ind else "<실적 source_id>",
         "locator": "<S05에서 채움>", "independent": ind} for c, t, d, ch, ind in cases]})

    # 05 (기대값 없음 - 사람이 S05 전에 따로 잠금)
    head5 = "case_id,scope_id,rule_id,unit,comparator,tolerance,expected_value,actual_value,expected_status,actual_status,expected_source_id,expected_locator,expected_locked_at,executed_at,execution_ref,verdict,verified_by,raw_value,correction_rule_id,margin_value".split(",")
    rid_of = {d[0]: d[5] for d in DIRECT}
    unit_of = {d[0]: d[4] for d in DIRECT}
    with open(OUT / "05_validation.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(head5)
        for c, t, *_ in cases:
            for sid in DIRECT_IDS:
                miss = t == "MISSING"
                w.writerow([c, sid, rid_of[sid], unit_of[sid], "STATUS" if miss else ("EXACT" if unit_of[sid] == "EA" else "PCT"),
                            "" if miss else ("0" if unit_of[sid] == "EA" else "<허용 % - 엔지니어>"), "", "",
                            "HOLD" if miss else "VALUE", "", "", "", "", "", "", "HOLD", "", "", "", ""])   # verdict HOLD = 아직 실행 전

    # 06
    write_json("06_model_handoff.json", {
        **META,
        "baseline": {"source_id": "SRC-3D", "filename": "<배관팀 3D HTML>", "revision": "<Rev>", "sha256": "<S01에서 계산>"},
        "disposition": "PENDING", "model_scope_ids": DIRECT_IDS,
        "rationale": "배관 3D 복제본에 계장 레이어 3개(inst_tray · inst_cable · inst_jb)만 추가. 원본 객체 변경 없음. 분기 케이블은 구조화 데이터에만.",
        "approval": {"by": "", "date": "", "rev": META["model_rev"], "status": "PENDING"},
        "artifacts": [
            {"path": "model/<원본이름>_CI_R01.html", "kind": "SUPPLEMENTED_MODEL", "sha256": "", "size_bytes": None},
            {"path": "model/<원본이름>_CI_R01.json", "kind": "STRUCTURED_MODEL_DATA", "sha256": "", "size_bytes": None},
        ],
        "changes": [],
        "checks": [{"check_id": c, "status": "HOLD", "evidence": "", "reviewed_by": ""} for c in
                   ("BASELINE_INTEGRITY", "GEOMETRY_ATTRIBUTES", "QUANTITY_RECONCILIATION", "REPRODUCIBILITY")],
    })

    # STRUCTURED_MODEL_DATA 양식
    write_json("STRUCTURED_MODEL_DATA_양식.json", {
        **META, "baseline_sha256": "<SHA-256>", "data_mode": "DELTA", "model_units": "m",
        "coordinate_reference": "CS-3D (02 coordinate_system), 변환 없음",
        "composition_notes": "원본 HTML 복제 → 모듈 끝에 계장 레이어 블록 추가. records는 계장 객체 ADD만. draw=false는 그림 생략(물량 포함, draw_note에 사유). 물량 = records 합. 다시 만들기: evidence/ 코드 실행 (Q1~Q10).",
        "records": [
            {"object_id": "JB-001", "entity_id": "E-JB", "operation": "ADD", "scope_ids": ["CI-JB"], "rule_id": "R-JB", "layer": "inst_jb",
             "draw": True, "geometry": {"center": [0, 1.4, 0], "box_mm": [500, 400, 200], "mount": "GROUND_STAND", "door_dir": [1, 0, 0], "parallel_to_rack": "<랙 id>"},
             "attributes": {"size": "40P", "used": 12, "spare": 28, "system": "DCS", "signal": "아날로그", "kind": "필드", "multi": "MC-001", "tags": ["<태그>"], "slot": "<랙 id 기둥 n>"}},
            {"object_id": "C-001", "entity_id": "E-CABLE", "operation": "ADD", "scope_ids": ["CI-CB-FIELD"], "rule_id": "R-CB-FIELD", "layer": "-", "draw": False, "draw_note": "분기 케이블은 그리지 않음 (B D-10)",
             "geometry": {"path": [[0, 1.5, 0], [0, 1.5, 5], [8, 1.2, 5]]},
             "attributes": {"spec": "1P x 1.25SQ OS", "od_mm": 12.5, "length_m": 15, "from": "<태그>", "to": "JB-001", "loc_basis": "확인/추정"}},
            {"object_id": "MC-001", "entity_id": "E-CABLE", "operation": "ADD", "scope_ids": ["CI-CB-MULTI"], "rule_id": "R-CB-MULTI", "layer": "inst_cable", "draw": True,
             "geometry": {"path": "<3D 꺾임점 목록>", "risers": "<수직 마디 목록>"},
             "attributes": {"spec": "40P x 1.25SQ IS-OS", "od_mm": 50, "length_m": 0, "from": "JB-001", "to": "CCR", "trays": ["TR-001", "UG-001/1"]}},
            {"object_id": "TR-001", "entity_id": "E-ROUTE_SEGMENT", "operation": "ADD", "scope_ids": ["CI-TR-LADDER"], "rule_id": "R-TR-LADDER", "layer": "inst_tray", "draw": True,
             "geometry": {"a": [0, 11, 0], "b": [30, 11, 0], "width_m": 0.3, "height_m": 0.15, "tiers": 1, "tier_pitch_m": 0.3, "lane_offset_m": 1.2},
             "attributes": {"kind": "ladder_on_rack", "class": "신호", "rack": "<랙 id (받침 구조물)>", "fill": 0.15, "cables": ["MC-001"],
                            "cable_section": [["MC-001", 1, 0.035, 0.025, 50]]}},
            {"object_id": "DR-JB-001", "entity_id": "E-ROUTE_SEGMENT", "operation": "ADD", "scope_ids": ["CI-TR-LADDER"], "rule_id": "R-TR-LADDER", "layer": "inst_tray", "draw": True,
             "geometry": {"a": [1.5, 1.6, 0], "b": [1.5, 11, 0], "width_m": 0.3, "height_m": 0.15, "tiers": 1},
             "attributes": {"kind": "drop", "jb": "JB-001", "cables": ["MC-001"]}},
            {"object_id": "UG-001/1", "entity_id": "E-ROUTE_SEGMENT", "operation": "ADD", "scope_ids": ["CI-UG-TRENCH"], "rule_id": "R-UG-TRENCH", "layer": "inst_tray", "draw": True,
             "geometry": {"a": [30, -0.8, 0], "b": [30, -0.8, 20], "width_m": 0.3, "tiers": 1},
             "attributes": {"kind": "ug_trench", "run": "UG-001", "entry_end": "b → CCR", "draw_width_m": 0.6, "fill": 0.1, "cables": ["MC-001"], "cable_section": []}},
            {"object_id": "FT-001", "entity_id": "E-FITTING", "operation": "ADD", "scope_ids": ["CI-TR-LADDER"], "rule_id": "R-TR-LADDER", "layer": "inst_tray", "draw": True,
             "geometry": {"type": "ELBOW_90_H", "point": [30, 11, 0], "dirs": [[-1, 0], [0, 1]], "width_m": 0.3, "radius_m": 0.6, "drop_m": 0},
             "attributes": {"joins": ["TR-001", "TR-002"]}},
        ],
    })

    # 물량표 양식 (Q9)
    with open(OUT / "물량표_양식.csv", "w", encoding="utf-8-sig", newline="") as f:   # 엑셀용 BOM
        w = csv.writer(f)
        w.writerow(["scope_id", "구분 (사양 · 크기 · 폭 × 단)", "단위", "raw (records 합)", "할증율", "margin_value", "합계", "가닥 · 개수", "그림 생략 포함 수", "rule_id", "근거 (evidence 파일 · 행)"])
        for sid, name, typ, spec, unit, rid, *_ in DIRECT:
            w.writerow([sid, f"<{name} - 구분별 한 줄>", unit, "", "K-TR-08" if sid == "CI-TR-LADDER" else "K-UG-05" if sid == "CI-UG-TRENCH" else "0", "", "", "", "", rid, ""])

    # checkpoint
    write_json("checkpoint_template.json", {
        "profile_id": PROFILE, "stage": "S00",
        "versions": {"instruction_rev": "R9-G6", "scope_rev": META["scope_rev"], "rule_rev": META["rule_rev"], "model_rev": META["model_rev"]},
        "source_registry": [{"source_id": s["source_id"], "filename": s["filename"], "revision": s["revision"]} for s in SOURCES],
        "confirmed_decisions": [], "pending_issues": [], "draft_files": [], "next_step": "S00", "updated_at": "",
        "_kit": {"kit_rev": KIT_REV},
    })
    print("written:", sorted(p.name for p in OUT.iterdir()))


if __name__ == "__main__":
    main()
