"""3D 구현 루프 (v13.6) - 회사 AI가 우리 프롬프트 + 자료로 3D를 그리고, 사람이 코멘트하고, 프롬프트/자료를 고쳐 다시 낸다.

    Base (산출근거 + PLOT 마크업)  →  R0: 7종 + 3D_BUILD_PROMPT.md + BASE_SUMMARY.md + PLOT_MARKUP.png  →  회사 AI가 3D 작성
      → 사람이 AI 3D를 보고 코멘트  →  코멘트 = 프롬프트 규칙(PR-nnn, 승인) 또는 Base 수정(STEP 6~9)
      → R1: 다시 뽑기 (프롬프트 규칙 누적, 변경표)  →  …  →  제출 zip (최신 Rn)

Project files: prompt_rules.json (comments + rules), loop_rounds.json (rounds), input/ai3d/R<n>_*.html (AI가 그린 3D).
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
import time
import zipfile
from pathlib import Path

from .handoff import JB_TYPICAL, PROFILE, now_iso, sha

PROMPT_NAME = "3D_BUILD_PROMPT.md"
DRAW_NAME = "3D_DRAW_DATA.json"            # v13.10: what the company AI draws (4 layers only); the full DELTA stays for the 7종
DRAW_LAYERS = [("inst_tray", "계장 · 트레이 / 트렌치"), ("inst_cable", "계장 · 케이블"), ("inst_jb", "계장 · JB"),
               ("inst_support", "계장 · 서포트")]
DRAW_SUP_M = 10.0                          # representative supports: at least this far apart (same type); quantities unchanged
SUP_SKIP = ("RC", "RF")                    # rack clamps and fitting aux supports are not drawn


def thin_points(items: list, getp, gettype, m: float = DRAW_SUP_M, skip=SUP_SKIP) -> list:
    """representative supports for the picture: drop clamp / aux types, keep one per m metres of the same type."""
    kept, out = {}, []
    for x in items:
        t = gettype(x)
        if t in skip:
            continue
        p = getp(x)
        if any((p[0] - q[0]) ** 2 + (p[2] - q[2]) ** 2 < m * m and abs(p[1] - q[1]) < 1.0 for q in kept.get(t, [])):
            continue
        kept.setdefault(t, []).append(p)
        out.append(x)
    return out


def _risers(poly: list) -> list:
    return [[a, b] for a, b in zip(poly, poly[1:])
            if abs(a[1] - b[1]) > 0.05 and abs(a[0] - b[0]) < 0.05 and abs(a[2] - b[2]) < 0.05]


def draw_data(recs: list, project: str, n: int, sup_m: float = DRAW_SUP_M) -> dict:
    """3D_DRAW_DATA.json: only what the 3D shows (trays / trenches / fittings, trunk cables, JB, representative supports).
    Instruments, branch cables, perforated trays, rooms and route centre lines are left out on purpose."""
    out = []
    sup = [r for r in recs if r["entity_id"] == "E-SUPPORT"]
    keep_sup = {id(r) for r in thin_points(sup, lambda r: r["geometry"]["point"], lambda r: r["attributes"].get("type"), sup_m)}
    for r in recs:
        e = r["entity_id"]
        if e in ("E-ROUTE_SEGMENT", "E-FITTING", "E-JB", "E-JOINT"):
            out.append({**r, "layer": "inst_support" if e == "E-JOINT" else "inst_jb" if e == "E-JB" else "inst_tray"})
        elif e == "E-SUPPORT" and id(r) in keep_sup:
            out.append({**r, "layer": "inst_support"})
        elif e == "E-CABLE" and r["attributes"].get("구분") != "분기":
            rs = _risers(r["geometry"].get("polyline") or [])
            if rs:
                out.append({**r, "layer": "inst_cable", "geometry": {"risers": rs, "od_mm": r["geometry"].get("od_mm")}})
    from collections import Counter
    return {"format": "pid_io-3d-draw-1", "project": project, "round": n, "made": now_iso(),
            "layers": [{"id": k, "label": t} for k, t in DRAW_LAYERS],
            "note": ("그림용 데이터. 이 파일에 있는 것만 그린다. 물량 기준은 01_scope.csv · 05_validation.csv (계기·분기 케이블·Perforated·"
                     f"룸은 물량에만 있고 그리지 않음). 서포트는 대표만 ({sup_m:g} m 간격, 랙 클램프·피팅 보조 제외)."),
            "counts": dict(Counter(r["layer"] for r in out)),
            "support_total": len(sup), "support_drawn": len(keep_sup),
            "records": out}


# ------------------------------------------------------------------ comments → prompt rules
def load_rules(pdir: Path) -> dict:
    f = Path(pdir) / "prompt_rules.json"
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except Exception:                                      # noqa: BLE001
        d = {}
    d.setdefault("comments", [])
    return d


def save_rules(pdir: Path, d: dict):
    (Path(pdir) / "prompt_rules.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def rounds(pdir: Path) -> list:
    try:
        return json.loads((Path(pdir) / "loop_rounds.json").read_text(encoding="utf-8"))
    except Exception:                                      # noqa: BLE001
        return []


def save_rounds(pdir: Path, r: list):
    (Path(pdir) / "loop_rounds.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")


def comment_update(pdir: Path, b: dict) -> dict:
    """add a comment / turn it into a prompt rule (text, scope) / approve / hold / mark a base fix done / delete."""
    d = load_rules(pdir)
    rs = rounds(pdir)
    cur = len(rs) - 1
    if b.get("add"):
        a = b["add"]
        if not (a.get("text") or "").strip():
            raise ValueError("코멘트 내용이 비어 있습니다")
        n = 1 + max([int(c["id"][2:]) for c in d["comments"]] or [0])
        c = {"id": f"C-{n:03d}", "at": now_iso(), "round": max(cur, 0) if a.get("round") is None else int(a["round"]), "text": a["text"].strip(),
             "target": (a.get("target") or "").strip(), "kind": a.get("kind") or "PROMPT",
             "rule_text": (a.get("rule_text") or a["text"]).strip(), "scope": a.get("scope") or "프로젝트",
             "status": "OPEN", "rule_id": None, "by": (a.get("by") or "").strip()}
        for k in ("src", "image", "file", "view"):                       # v13.10 capture comments: picture in review/comments/
            if a.get(k):
                c[k] = a[k]
        d["comments"].append(c)
    else:
        c = next((x for x in d["comments"] if x["id"] == b.get("id")), None)
        if not c:
            raise ValueError("코멘트를 찾지 못했습니다")
        if b.get("delete"):
            if c["status"] == "APPLIED" and c.get("rule_id"):
                raise ValueError("이미 프롬프트에 들어간 규칙은 지우지 않고 '폐기'로 남깁니다")
            d["comments"].remove(c)
        for k in ("rule_text", "computer_text", "kind", "scope", "target"):
            if k in b:
                c[k] = b[k]
        if b.get("approve"):                                  # becomes a prompt rule from the next round on
            if c["kind"] != "PROMPT":
                raise ValueError("Base 수정 코멘트는 STEP 6~9에서 고친 뒤 '반영 완료'를 누르세요")
            n = 1 + max([int(x["rule_id"][3:]) for x in d["comments"] if x.get("rule_id")] or [0])
            c.update(status="APPLIED", rule_id=c.get("rule_id") or f"PR-{n:03d}", approved_at=now_iso(),
                     approved_by=(b.get("by") or "").strip(), round_applied=cur + 1)
            c["computer_text"] = (c.get("computer_text") or "").strip() or c["rule_text"]
            c["maintenance_text"] = (f"코멘트 {c['id']} (R{c['round']}{', 대상 ' + c['target'] if c.get('target') else ''}) → "
                                     f"{c['rule_id']}, R{c['round_applied']}부터, 승인 {c.get('approved_by') or '(이름 없음)'} {c['approved_at'][:16]}. "
                                     "바꾸려면 코멘트 '폐기' 후 새 코멘트")
            c["needs_review"] = c["computer_text"] == c["rule_text"]     # same sentence for both views: a person checks
        if b.get("done"):                                     # base fix done in STEP 6~9
            c.update(status="APPLIED", approved_at=now_iso(), approved_by=(b.get("by") or "").strip(), round_applied=cur + 1)
        if b.get("hold"):
            c["status"] = "HOLD"
        if b.get("retire"):
            c["status"] = "RETIRED"
            c["retired_round"] = cur + 1
    save_rules(pdir, d)
    return d


# ------------------------------------------------------------------ v13.13 반영 여부 확인 · 검토 기록 · 완성
def to_verify(comments: list, n: int) -> list:
    """rules the 3D of round n should show: newly applied in n, or not kept last time. Not yet checked for n."""
    out = []
    for c in comments:
        if c.get("status") != "APPLIED" or not c.get("rule_id") or (c.get("round_applied") or 99) > n:
            continue
        ck = c.get("checks") or {}
        if str(n) in ck:
            continue
        last = ck[max(ck, key=int)] if ck else None
        if c.get("round_applied") == n or last is False:
            out.append(c)
    return out


def set_check(pdir: Path, cid: str, n: int, ok: bool, by: str = "") -> dict:
    d = load_rules(pdir)
    c = next((x for x in d["comments"] if x["id"] == cid), None)
    if not c:
        raise ValueError("코멘트를 찾지 못했습니다")
    c.setdefault("checks", {})[str(n)] = bool(ok)
    c.setdefault("check_log", []).append({"round": n, "ok": bool(ok), "at": now_iso(), "by": by})
    save_rules(pdir, d)
    return c


def project_rules(comments: list, project: str) -> tuple[str, dict]:
    """v13.19 제출용 PROJECT_RULES: '이번만' (이 프로젝트) 규칙 - 내용 · 몇 판부터 · 판별로 지켜졌나. ('항상'은 COMMON_PROTOCOL)"""
    rows = [c for c in comments if c.get("rule_id") and c.get("scope") != "공통"]
    js = {"format": "pid_io-project-rules-1", "project": project, "made_at": now_iso(),
          "how": "3D 코멘트 중 '이번만'으로 승인된 규칙. 이 프로젝트의 다음 판 코파일럿 zip(시작하세요.md)에만 들어감. '항상' 규칙은 COMMON_PROTOCOL.",
          "rules": [{"rule_id": c["rule_id"], "text": c.get("rule_text") or c.get("text"), "for_copilot": c.get("computer_text") or "",
                     "kind": c.get("kind"), "target": c.get("target") or "", "status": c.get("status"), "from_round": c.get("round_applied"),
                     "kept_by_round": c.get("checks") or {}, "approved_by": c.get("approved_by") or "", "comment_id": c.get("id")} for c in rows]}
    L = [f"# 이 프로젝트 규칙 (이번만) — {project}", "", js["how"], "",
         "| 규칙 | 내용 | 대상 | 몇 판부터 | 지켜졌나 (판: ✓/✗) | 상태 |", "|---|---|---|---|---|---|"]
    for r in js["rules"]:
        kept = " ".join(f"{k}:{'✓' if v else '✗'}" for k, v in sorted(r["kept_by_round"].items(), key=lambda x: int(x[0]))) or "-"
        L.append(f"| {r['rule_id']} | {str(r['text']).replace('|', '/')} | {r['target']} | {r['from_round'] or '-'} | {kept} | {r['status']} |")
    if not js["rules"]:
        L.append("| - | 없음 | | | | |")
    return "\n".join(L) + "\n", js


def not_kept(c: dict) -> int | None:
    ck = c.get("checks") or {}
    if ck and ck[max(ck, key=int)] is False:
        return int(max(ck, key=int))
    return None


def review_log_html(project: str, rounds: list, comments: list, pdir: Path, final_round: int | None = None) -> str:
    """3D 검토 기록: rounds, captures (embedded), decisions, rules, kept / not kept. One self-contained HTML."""
    import base64
    import html as H
    e = lambda x: H.escape(str(x if x is not None else ""))
    def img(c):
        f = Path(pdir) / c["image"] if c.get("image") else None
        if f and f.exists():
            return f'<img src="data:image/jpeg;base64,{base64.b64encode(f.read_bytes()).decode()}">'
        return ""
    ST = {"OPEN": "검토 전", "APPLIED": "반영", "HOLD": "나중에", "RETIRED": "버림"}
    tot = len(comments)
    applied = [c for c in comments if c.get("status") == "APPLIED"]
    open_nk = [c for c in applied if not_kept(c) is not None]
    rows = []
    for r in rounds:
        n = r["round"]
        cs = [c for c in comments if c.get("round") == n]
        rows.append(f'<h2>{n}판 <small>{e(r.get("at"))} · 들어간 규칙 {len(r.get("rules") or [])}개 · 회사 AI 3D {"있음" if r.get("ai3d") else "없음"}'
                    f'{" · <b>최종</b>" if final_round == n else ""}</small></h2>')
        if not cs:
            rows.append('<p class="mute">코멘트 없음</p>')
        for c in cs:
            ck = c.get("checks") or {}
            chk = " ".join(f'<span class="chip {"g" if v else "r"}">{k}판 {"고쳐짐" if v else "안 고쳐짐"}</span>' for k, v in sorted(ck.items(), key=lambda x: int(x[0])))
            rows.append(f'<div class="c"><div>{img(c)}</div><div><b>{e(c["id"])}</b> <span class="chip">{ST.get(c.get("status"), "")}</span> '
                        f'<span class="chip">{"그리는 방법" if c.get("kind") == "PROMPT" else "배치·물량"}</span> <span class="chip">{"항상" if c.get("scope") == "공통" else "이번만"}</span>'
                        f'<p>"{e(c.get("text"))}"</p>' + (f'<p class="mute">대상 {e(c.get("target"))}</p>' if c.get("target") else "") +
                        (f'<p>→ <b>규칙 {int(c["rule_id"][3:])}</b> ({c.get("round_applied")}판부터){" · 공통 " + e(c["common_id"]) if c.get("common_id") else ""}: {e(c.get("rule_text"))}</p>' if c.get("rule_id") else "") +
                        (f'<p>반영 확인: {chk}</p>' if chk else "") + f'<p class="mute">{e(c.get("by"))} {e((c.get("at") or "")[:16].replace("T", " "))}</p></div></div>')
    css = ("body{font:14px system-ui,'Malgun Gothic',sans-serif;max-width:1000px;margin:24px auto;padding:0 16px;color:#1f2937}h1{margin:0 0 4px}"
           "h2{border-top:2px solid #e5e7eb;padding-top:14px;margin-top:22px}h2 small{font-size:13px;font-weight:400;color:#6b7280}"
           ".c{display:flex;gap:14px;border:1px solid #e5e7eb;border-radius:8px;padding:10px;margin:8px 0}.c img{width:320px;border-radius:6px}"
           ".chip{display:inline-block;border:1px solid #d1d5db;border-radius:10px;padding:0 7px;font-size:12px;margin-right:3px}.g{background:#dcfce7}.r{background:#fee2e2}"
           ".mute{color:#6b7280;font-size:12.5px}.k{display:flex;gap:12px;margin:12px 0}.k div{border:1px solid #e5e7eb;border-radius:8px;padding:8px 14px}.k b{font-size:20px;display:block}"
           "@media(max-width:700px){.c{flex-direction:column}.c img{width:100%}}")
    return (f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>3D 검토 기록 - {e(project)}</title><style>{css}</style></head><body>'
            f'<h1>3D 검토 기록</h1><p class="mute">{e(project)} · 만든 시각 {now_iso()[:16].replace("T", " ")} · pid_io</p>'
            f'<div class="k"><div>검토한 판<b>{len(rounds)}</b></div><div>코멘트<b>{tot}</b></div><div>규칙이 됨<b>{sum(1 for c in applied if c.get("rule_id"))}</b></div>'
            f'<div>안 고쳐진 채 남음<b>{len(open_nk)}</b></div><div>검토 전<b>{sum(1 for c in comments if c.get("status") == "OPEN")}</b></div></div>'
            + "".join(rows) + "</body></html>")


FINAL_FILES = ("00_manifest.json", "01_scope.csv", "02_input_model_contract.json", "03_engineering_rules.json", "04_test_inputs.json",
               "05_validation.csv", "06_model_handoff.json", "BASE_SUMMARY.md")


def next_comment_id(pdir: Path) -> str:
    d = load_rules(pdir)
    return f"C-{1 + max([int(c['id'][2:]) for c in d['comments']] or [0]):03d}"


CAPTURE_JS = Path(__file__).resolve().parent / "app" / "static" / "capture3d.js"
HEAD_PATCH = ("<script>/* pid_io: keep the WebGL picture so the capture button can read it */(()=>{const g=HTMLCanvasElement.prototype.getContext;"
              "HTMLCanvasElement.prototype.getContext=function(t,o){if(/webgl/.test(t))o=Object.assign({},o||{},{preserveDrawingBuffer:true});"
              "return g.call(this,t,o);};})();</script>")


# v13.18 camera of ANY Three.js 3D (no names needed): Scene / WebGLRenderer come through the devtools hook, render() tells the
# camera, and camera.lookAt(v) - which OrbitControls calls every frame with its own target - tells the controls' target.
CAM_PATCH = r"""<script>/* pid_io: find the 3D camera so '📍 그 위치로' can fly there */(function(){
const DT=window.__THREE_DEVTOOLS__||(window.__THREE_DEVTOOLS__=new EventTarget());const C={cam:null,tgt:null,sc:null,r0:null,last:null};
DT.addEventListener('observe',ev=>{const o=ev.detail;if(!o||!o.isWebGLRenderer||C.r)return;C.r=o;const r0=o.render.bind(o);C.r0=r0;
o.render=function(sc,cam){if(sc&&sc.isScene)C.sc=sc;if(cam&&cam.isCamera&&cam!==C.cam){C.cam=cam;const l0=cam.lookAt.bind(cam);
cam.lookAt=function(x,y,z){if(x&&x.isVector3)C.tgt=x;return l0(x,y,z);};}return r0(sc,cam);};});
const L=(a,b,e)=>a.map((v,i)=>v+(b[i]-v)*e);
window.__PIDIO_CAM={get:()=>C.cam?{p:C.cam.position.toArray().map(n=>+n.toFixed(2)),t:(C.tgt?C.tgt.toArray():(C.last||[0,0,0])).map(n=>+(+n).toFixed(2))}:null,
go:(p,t)=>{if(!C.cam)return false;const g=window.__PIDIO_CAM.get(),s0=performance.now();
(function step(){const k=Math.min(1,(performance.now()-s0)/700),e=k*k*(3-2*k),P=L(g.p,p,e),T=L(g.t,t,e);
C.cam.position.set(P[0],P[1],P[2]);if(C.tgt&&C.tgt.set)C.tgt.set(T[0],T[1],T[2]);C.cam.lookAt(T[0],T[1],T[2]);C.last=T;
if(C.sc&&C.r0)C.r0(C.sc,C.cam);if(k<1)requestAnimationFrame(step);})();return true;}};})();</script>"""


def obj_points(pkg: Path) -> dict:
    """object id -> [x, y, z] in the 3D frame, from the round's model data (tray = midpoint). Both 'CI-JB:JB-001' and 'JB-001'."""
    out = {}
    for mj in sorted((Path(pkg) / "model").glob("*.json")):
        try:
            recs = json.loads(mj.read_text(encoding="utf-8")).get("records") or []
        except Exception:                                  # noqa: BLE001
            continue
        for r in recs:
            g = r.get("geometry") or {}
            p = g.get("point") or ([(a + b) / 2 for a, b in zip(g["a"], g["b"])] if g.get("a") and g.get("b") else None)
            if not p and g.get("polyline"):
                p = g["polyline"][len(g["polyline"]) // 2]
            if p:
                oid = r.get("object_id", "")
                out[oid] = [round(float(v), 2) for v in p]
                if ":" in oid:
                    out.setdefault(oid.split(":", 1)[1], out[oid])
    return out


def target_point(points: dict, target: str):
    for t in re.split(r"[,\s]+", target or ""):
        t = t.strip()
        if t and t in points:
            return points[t]
    return None


def with_capture(html: str, cfg: dict) -> str:
    """the 3D HTML as the app opens it: + the capture / comment button (the file itself is not changed)."""
    i = html.lower().find("<head>")
    html = html[:i + 6] + HEAD_PATCH + CAM_PATCH + html[i + 6:] if i >= 0 else HEAD_PATCH + CAM_PATCH + html
    tail = (f"<script>window.__PIDIO_CAP__={json.dumps(cfg, ensure_ascii=False)};</script>"
            f"<script>{CAPTURE_JS.read_text(encoding='utf-8')}</script>")
    j = html.lower().rfind("</body>")
    return html[:j] + tail + html[j:] if j >= 0 else html + tail


# ------------------------------------------------------------------ 3D 구현 프롬프트
def build_prompt(project: str, n: int, v: dict, base: dict, meta: dict, recs: list, tf: dict, rules: list, model_json: str,
                 common: dict | None = None, draw: dict | None = None) -> str:
    from collections import Counter
    cnt = Counter(r["entity_id"] for r in recs)
    fit = Counter(r["geometry"]["type"] for r in recs if r["entity_id"] == "E-FITTING")
    mount = Counter(r["geometry"]["mount"] for r in recs if r["entity_id"] == "E-JB")
    sp = Counter(r["attributes"].get("type") for r in recs if r["entity_id"] == "E-SUPPORT")
    jbt = " · ".join(f"≤{lim}P {w}×{h}×{d}" for lim, (w, h, d) in JB_TYPICAL[:-1]) + f" · 그 이상 {JB_TYPICAL[-1][1][0]}×{JB_TYPICAL[-1][1][1]}×{JB_TYPICAL[-1][1][2]}"
    g = lambda k, d="": v.get(k, d)
    active = [r for r in rules if r["status"] == "APPLIED" and r["kind"] == "PROMPT"]
    L = []
    a = L.append
    a(f"# 3D 구현 프롬프트 — 계장 (T1-CI) · {project} · R{n}")
    a("")
    a(f"버전: R{n} · scope {meta['scope_rev']} · rule {meta['rule_rev']} · model {meta['model_rev']} · 작성 {now_iso()} · 생성 pid_io")
    a("")
    a("## 0. 역할과 결과물")
    a("당신은 계장 3D 개념설계 모델러입니다. 아래 **기준 Seed(배관 3D)** 복제본에 **계장 레이어**를 추가한 HTML 한 개를 만듭니다.")
    a(f"- 결과 파일명: `{PROFILE}_Seed03_R{n}_AI.html` (원본 Seed는 수정·덮어쓰기 금지, 복제본에 추가만)")
    a(f"- 기준 Seed: `{base['file']}` SHA-256 `{base['sha256']}` · Three.js {base.get('three', '0.164.1')} (importmap · OrbitControls 그대로, 버전 변경·새 외부 라이브러리 금지)")
    a("- 배관·장비·랙 등 Seed 객체는 **읽기만** (삭제·이동·색 변경 금지). 계장 객체는 별도 그룹 `inst_*` 레이어에.")
    a(f"- 모든 계장 객체의 위치·치수는 **데이터 파일 `{model_json}`(STRUCTURED_MODEL_DATA, DELTA)의 records**를 그대로 씁니다. 좌표를 임의로 옮기거나 객체를 추가·생략하지 마세요. 문제를 발견하면 고치지 말고 끝의 '보고'에 object_id로 적습니다.")
    a("- 물량의 기준은 `01_scope.csv`·`05_validation.csv`입니다. 3D는 물량을 바꾸지 않습니다.")
    a("")
    a("## 1. 좌표")
    a("- Seed 좌표계: X 동쪽, Y 위(EL), Z 남쪽, 단위 m, 원점 = Seed 원점 (Rack A × E-W 랙 교점).")
    a(f"- records의 좌표는 이미 Seed 좌표계입니다 (PLOT 변환 {tf['formula']}, 장비 기준 잔차 중앙값 {tf['median_m']} m · 최대 {tf['max_m']} m - 다시 변환하지 마세요).")
    a("")
    a("## 2. 그릴 것 — 레이어는 딱 4개")
    a(f"그릴 때는 **`{DRAW_NAME}`만** 읽습니다 (그림용으로 추린 데이터). `{model_json}`(전체 DELTA)은 물량·근거용이라 그리지 않습니다.")
    a("레이어(체크박스)는 아래 4개만 만듭니다. **다른 레이어(계기, 추정 위치 계기, CCR/IRP 위치, 케이블 중심선 등)는 만들지 마세요.**")
    a("")
    a("| 레이어 id | 체크박스 이름 | 들어가는 것 |")
    a("|---|---|---|")
    a("| `inst_tray` | 계장 · 트레이 / 트렌치 | 사다리 트레이, UG 트렌치, 꺾임 피팅 |")
    a("| `inst_cable` | 계장 · 케이블 | 트레이 안 간선 케이블(cable_section), JB↔트레이 수직 라이저 |")
    a("| `inst_jb` | 계장 · JB | JB 상자 + JB 스탠드/브래킷 |")
    a("| `inst_support` | 계장 · 서포트 | 대표 서포트, 익스펜션 조인트 |")
    a("")
    a("records마다 `layer` 칸이 있으니 그대로 그 레이어에 넣습니다. 객체 수 = 그 레이어 records 수.")
    a("**개념설계 그림입니다. 실물 치수보다 '멀리서도 잘 보이는 것'이 우선입니다.** 얇은 부재(수 mm)는 화면에서 사라지니 아래 최소 두께를 지키세요.")
    a("")
    a(f"### 2-1. 사다리 트레이 (E-ROUTE_SEGMENT, kind = ladder_on_rack / ladder_on_supports) — {sum(1 for r in recs if r['entity_id'] == 'E-ROUTE_SEGMENT' and r['attributes'].get('kind') != 'ug_trench')}개 · **반드시 보여야 함**")
    a(f"- geometry: a→b = 1단 바닥 중심선, width_m = 폭, height_m = 옆벽 높이({g('tray_height')} mm), tiers = 단 수, tier_pitch_m = 단 간격({g('sp_tier_gap')} mm).")
    a("- 형상 (단순하게): 단마다 **바닥판**(폭 width_m × 두께 30 mm) + **양쪽 옆벽**(두께 50 mm × 높이 height_m). 불투명 단색 박스 3개면 됩니다. 가로대(러그)·C형 레일 디테일은 그리지 않습니다.")
    a("- 색: 랙 위 하늘색(#38bdf8), AG 서포트 위 파랑(#3b82f6). 케이블(보라)과 확실히 구분되게. 단이 여럿이면 tier_pitch_m씩 위로 같은 형상.")
    a("- 확인: 전체 화면(카메라를 멀리)에서 트레이 줄이 보여야 합니다. 케이블만 떠 있고 트레이가 안 보이면 실패입니다.")
    a("")
    a(f"### 2-2. UG 트렌치 (kind = ug_trench) — {sum(1 for r in recs if r['attributes'].get('kind') == 'ug_trench')}개")
    a("- a→b = 트렌치 바닥 중심선(EL 음수), width_m = 안쪽 폭. 형상: 콘크리트 U형(바닥 100 mm, 벽 두께 100 mm, 벽은 지면 EL 0까지, 회색) + 반투명 덮개(두께 50 mm, 지면). 단 선반은 그리지 않아도 됩니다.")
    a("")
    a(f"### 2-3. 트레이 꺾임 피팅 (E-FITTING) — {cnt.get('E-FITTING', 0)}개: " + ", ".join(f"{k} {v_}" for k, v_ in fit.items()))
    a(f"- geometry.type: ELBOW_90_H(수평 90° 엘보), TEE_H(티), CROSS_H(크로스), REDUCER(폭 변경). point = 교점, dirs = 이어지는 방향(XZ), width_m = 가장 넓은 폭, radius_m = 엘보 반경({g('sp_fit_r')} mm).")
    a("- 형상: 트레이와 같은 바닥판 + 옆벽. 엘보는 1/4 원호를 짧은 직선 4~6조각으로 이어도 됩니다. 트레이 끝과 빈틈 없이 붙게.")
    a("- **extend**: 트레이 끝이 피팅까지 닿지 않는 곳 → 그 tray를 from → to까지 연장. **drop_m** ≠ 0: 두 랙의 케이블 단 높이 차 → 피팅 위치에서 수직으로 내려가는 짧은 트레이로 높이를 맞춤.")
    a("- 데이터에 없는 꺾임을 새로 만들지 마세요.")
    a("")
    a("### 2-4. 케이블 (inst_cable)")
    a("- 트레이·트렌치 안: 트레이 records의 **cable_section 배열대로** 원통: [cable, tier, x_m(a→b를 볼 때 왼쪽 벽에서), y_m(단 바닥에서), od_mm]. 사다리는 바닥판 윗면(+30 mm)에 얹힘. 지름 = od_mm (실제 크기 그대로).")
    a("- 트레이 밖: E-CABLE records의 `risers`(수직 마디)만 원통으로. 수평 경로는 트레이 안에 이미 있으니 다시 그리지 않습니다.")
    a("- 색: 멀티·패키지 보라(#c084fc), 통신(광) 분홍(#f472b6). 많은 원통은 InstancedMesh로.")
    a("- 수직 단면 보기(Section view): X/Z 위치 슬라이더 + '트레이 클릭 → 그 트레이 직각 단면'. 기존 Seed의 Y 단면과 같이 동작.")
    a("")
    a(f"### 2-5. JB (E-JB) — {cnt.get('E-JB', 0)}개 (" + ", ".join(f"{k} {v_}" for k, v_ in mount.items()) + ")")
    a(f"- 상자: geometry.box_mm = 폭 × 높이 × 깊이 (일반값: {jbt} mm), 주황(#f59e0b) 또는 SUS 회색. point = JB **하단 중앙**, bottom_el_m = 하단 EL. 앞면은 통로 쪽.")
    a("- mount = RACK_COLUMN_BRACKET: 가장 가까운 Seed 랙 기둥 옆에 수평 채널 2개 + JB. mount = PIPE_STAND: 바닥에서 JB 위까지 파이프(지름 60 mm 이상으로 보이게) + 바닥 패드. 디테일(볼트·글랜드)은 생략.")
    a("")
    sp_d = Counter(r["attributes"].get("type") for r in (draw or {}).get("records", []) if r["entity_id"] == "E-SUPPORT")
    a(f"### 2-6. 서포트 (inst_support) — 대표만 그림: " + (", ".join(f"{k} {v_}" for k, v_ in sp_d.items()) if draw else "") +
      (f" (전체 {draw['support_total']}개 중 {draw['support_drawn']}개, {DRAW_SUP_M:g} m 간격)" if draw else "") + f", 익스펜션 조인트 {cnt.get('E-JOINT', 0)}")
    a("- 물량은 전체 개수 그대로입니다 (01·05). 그림은 위치만 알 수 있게 단순 박스·막대(최소 100 mm 굵기)로.")
    a("- RT 랙 위 T: 랙 빔 위 포스트 + 양팔. L/T/문형(H): 바닥 포스트 + 팔(빔). UB 트렌치 브래킷: 트렌치 벽의 짧은 가로 막대. 조인트: 트레이 위 빨간 작은 상자.")
    a("")
    a("## 3. 그리지 않을 것")
    a(f"- `{DRAW_NAME}`에 없는 것은 전부: 계기·계기 스탠드, 분기 케이블, Perforated 트레이, CCR/IRP(룸) 위치, 케이블 경로 중심선, 랙 클램프·피팅 보조 서포트. (물량은 7종에 그대로)")
    a("- 데이터에 없는 객체 (임의의 트레이·케이블·장비).")
    a("")
    a("## 4. 공간 설계 기준 (설계 가이드 = 현재 체크리스트·설정 값)")
    rows = [
        ("랙 위 트레이 EL", "Seed 랙의 케이블 단 EL (RK.cable)" if str(g("rack_el_src")).startswith("3D") else f"{g('rack_el')} m"),
        ("계장 차선 (랙 폭 방향)", g("tw_lane")), ("랙 가장자리 여유", f"{g('tw_margin')} m"), ("다른 공종과 이격", f"{g('tw_gap')} m"),
        ("충돌 시", f"{g('tw_yield')} · 위로 비키면 {g('tw_step')} m씩 최대 {g('tw_max_up')}단"),
        ("랙 밖 간선", f"{g('trunk_off')} (AG EL {g('sup_el')} m / UG 깊이 {g('ug_depth')} m)"),
        ("JB 하단 EL", f"{g('jb_el')} m"), ("JB 자리", f"랙 기둥에서 {g('rack_off')} m · 장비에서 {g('eq_off')} m · 3D 장비 상자 안 금지 ({g('slot_3d_eq')})"),
        ("룸 인입 EL", f"{g('room_el')} m"),
        ("트레이 폭 / 높이 / Fill", f"{g('tray_widths')} mm / {g('tray_height')} mm / {g('tray_fill')}"),
        ("통신 · IS 별도 트레이", f"{g('sep_comm')} · {g('sep_is')} (같은 구간이면 나란히 100 mm 띄움)"),
        ("적층 단 간격", f"{g('sp_tier_gap')} mm"), ("트렌치 폭 / 단 높이", f"{g('ug_widths')} mm / {g('ug_height')} mm"),
        ("서포트 간격 상한 / 랙 빔 간격", f"{g('sp_span')} m / {g('sp_bay')} m"),
        ("피팅 서포트", f"피팅 끝에서 {g('sp_fit_d')} mm 안 (NEMA VE 2), 엘보 반경 {g('sp_fit_r')} mm"),
        ("익스펜션", f"ΔT {g('sp_dt')} °C · 이동량 {g('sp_gap')} mm/조인트"),
    ]
    a("| 기준 | 값 |")
    a("|---|---|")
    for k, x in rows:
        a(f"| {k} | {x} |")
    a("")
    a("## 5. 표현 · 속성")
    a("- 객체 클릭 → 팝업에 records의 attributes 전부 + object_id + 좌표. 트레이 팝업에는 단면 그림(케이블 번호·외경)과 '이 트레이 단면 보기' 버튼.")
    a("- 레이어 패널에 '계장 찾기' 입력칸: object_id 또는 JB·트레이·케이블 번호 → 그 객체로 카메라 이동 + 팝업.")
    a("- 팝업 제목(class `t`)에는 object_id를 그대로 씁니다 (pid_io 캡처·코멘트 기능이 이 글자로 '대상'을 채웁니다).")
    a("- 렌더러는 `new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true })`로 (화면 캡처가 되게).")
    a("- object_id 없는 객체를 만들지 않습니다. 계장 객체의 userData에 object_id·scope_ids·rule_id를 넣습니다.")
    a("")
    a("## 6. 코멘트 반영 규칙 (사람 승인, 이전 Rev에서 누적)")
    if active:
        for r in active:
            nk = not_kept(r)
            a(f"- **{r['rule_id']}** (R{r.get('round_applied', '?')}, {r.get('scope', '프로젝트')}){' 대상 ' + r['target'] if r.get('target') else ''}: "
              f"{r.get('computer_text') or r['rule_text']}"
              + (f" — ⚠ **R{nk} 3D에서 지켜지지 않았습니다. 반드시 지키세요.**" if nk is not None else "")
              + (f" — (번역 확인 전, 기준인 엔지니어 원문: {r['rule_text']})" if r.get("needs_review") and r.get("computer_text") != r["rule_text"] else ""))
    else:
        a("- (아직 없음 - R0)")
    retired = [r for r in rules if r["status"] == "RETIRED" and r.get("rule_id")]
    if retired:
        a("- 폐기된 규칙(적용하지 말 것): " + ", ".join(r["rule_id"] for r in retired))
    a("")
    if common:
        from .common_rules import render, state, master_text
        a(f"## 6-1. 공통 프로토콜 v{common.get('version')} — 컴퓨터 관점 (번역본)")
        a("- 기준은 엔지니어 관점(마스터)입니다 (COMMON_PROTOCOL.md). 아래 번역본이 마스터와 다르게 읽히면 **마스터를 따르세요**.")
        for r in common.get("rules", []):
            if not r.get("master"):
                a(f"- **{r['id']}**: {r.get('text', '')}")
                continue
            st = state(r, "computer")
            tr = render(((r.get("translations") or {}).get("computer") or {}).get("text"), r.get("params") or {})
            if st in ("다시 번역 필요", "질문 있음"):
                a(f"- **{r['id']} {r.get('title', '')}** (번역 {st} - 마스터 원문을 따름): {master_text(r)}")
            else:
                a(f"- **{r['id']} {r.get('title', '')}**{'' if st == '확정' else ' (번역 확인 전)'}: {tr}")
        a("")
    a("## 7. 끝나면 확인하고 보고")
    a("1. 레이어 체크박스가 계장 4개(트레이/트렌치 · 케이블 · JB · 서포트)뿐인지.")
    a("2. 카메라를 멀리 빼서 전체를 볼 때 **트레이 줄이 보이는지** (케이블만 떠 있으면 실패).")
    a("3. 레이어별 객체 수 = " + DRAW_NAME + "의 counts.")
    a("4. 트레이 1개를 골라 단면 보기 → cable_section 개수만큼 원이 보이는지.")
    a("5. Seed 객체 수·위치가 원본과 같은지 (배관·장비·랙 변경 0).")
    a("6. 보고: 그리면서 이상했던 곳을 object_id로. 고치지 말고 적기만.")
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------ PLOT 마크업 그림
def markup_png(plot_png: Path, plot_size, res, tr, layout, v, dec: dict, out: Path):
    from PIL import Image, ImageDraw, ImageFont
    im = Image.open(plot_png).convert("RGB")
    k = im.width / float(plot_size[0])
    S = lambda p: (p[0] * k, p[1] * k)
    over = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", max(9, int(im.width / 160)))
    except Exception:                                      # noqa: BLE001
        font = ImageFont.load_default()
    for r in (layout.rack_rects(float(v["rack_width"])) if layout else []):
        d.rectangle([*S(r[:2]), *S(r[2:4])], fill=(44, 127, 192, 45), outline=(44, 127, 192, 160))
    for poly in (dec.get("racks_add") or []):
        d.line([S(p) for p in poly], fill=(220, 0, 120, 200), width=max(3, int(6 * k)))
    edited = set((dec.get("routes_edit") or {}).keys())
    col = {"jb": (240, 138, 36, 200), "pkg": (209, 51, 93, 200), "irp": (126, 102, 203, 200), "comm": (79, 161, 224, 200)}
    for r in ((res.get("geo") or {}).get("routes") or []):
        d.line([S(p) for p in r["poly"]], fill=(224, 0, 42, 255) if r["rid"] in edited else col.get(r["kind"], (120, 120, 120, 200)),
                width=max(2, int((4 if r["rid"] in edited else 2) * k)))
    kind_over = set((dec.get("tray_kind") or {}).keys()) | set((dec.get("tray_size") or {}).keys())
    for sg in tr.get("segments") or []:
        a, b = sg["poly"]
        if sg["id"] in kind_over:
            d.line([S(a), S(b)], fill=(220, 0, 120, 255), width=max(4, int(7 * k)))
        elif sg["kind"] == "UG":
            d.line([S(a), S(b)], fill=(138, 109, 0, 230), width=max(2, int(3 * k)))
        else:
            w = max((t["width"] for t in sg["trays"]), default=300)
            d.line([S(a), S(b)], fill=(11, 61, 145, 230) if w >= 900 else (44, 127, 192, 230) if w >= 600 else (95, 180, 234, 230),
                   width=max(2, int((2 + w / 300) * k)))
    moved = set((dec.get("jb_moves") or {}).keys())
    for j in ((res.get("geo") or {}).get("jbs") or []):
        x, y = S((j[1], j[2]))
        r_ = max(3, 5 * k)
        d.rectangle([x - r_, y - r_, x + r_, y + r_], fill=(240, 138, 36, 255), outline=(224, 0, 42, 255) if j[0] in moved else (255, 255, 255, 255),
                    width=3 if j[0] in moved else 1)
        d.text((x + r_ + 2, y - r_), j[0].replace("JB-", ""), fill=(60, 40, 0, 255), font=font)
    im = Image.alpha_composite(im.convert("RGBA"), over)
    lg = Image.new("RGBA", (int(im.width * 0.36), int(im.width * 0.15)), (255, 255, 255, 235))
    dl = ImageDraw.Draw(lg)
    items = [((44, 127, 192), "랙 (인식/3D)"), ((95, 180, 234), "사다리 300"), ((44, 127, 192), "사다리 600"), ((11, 61, 145), "사다리 900"),
             ((138, 109, 0), "UG 트렌치"), ((240, 138, 36), "JB"), ((224, 0, 42), "사람이 고친 경로·옮긴 JB"), ((220, 0, 120), "사람이 그린 랙·바꾼 트레이")]
    kf = font
    cands = [Path("C:/Windows/Fonts/malgun.ttf"), Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
             *sorted(Path("/usr/share/fonts").glob("**/*CJK*Regular*.tt*")),
             *sorted(Path("/usr/share/fonts").glob("**/*Nanum*.ttf"))]
    for fp in cands:
        try:
            kf = ImageFont.truetype(str(fp), max(10, int(im.width / 110)))
            break
        except Exception:                                  # noqa: BLE001
            continue
    h_ = lg.height / (len(items) / 2 + 0.5)
    for i, (c, t) in enumerate(items):
        x0, y0 = (i % 2) * lg.width / 2 + 8, (i // 2) * h_ + 6
        dl.rectangle([x0, y0 + h_ * .25, x0 + h_ * .8, y0 + h_ * .65], fill=c)
        dl.text((x0 + h_, y0 + h_ * .15), t, fill=(0, 0, 0), font=kf)
    im.alpha_composite(lg, (im.width - lg.width - 10, 10))
    im.convert("RGB").save(out, optimize=True)


# ------------------------------------------------------------------ Base 요약
def base_summary(project: str, n: int, meta: dict, items: list, v: dict, defaults: dict, names: dict, corr: list, sources: list,
                 prev: dict | None, rules: list, zip_list: list, p11: list | None = None) -> str:
    L = []
    a = L.append
    a(f"# Base 요약 — 계장 (T1-CI) · {project} · R{n}")
    a("")
    a(f"scope {meta['scope_rev']} · rule {meta['rule_rev']} · model {meta['model_rev']} · {now_iso()} · 상태 DRAFT_NOT_READY (공종 승인 전)")
    a("")
    a("Base = 산출근거(pid_io 계산: 체크리스트 + STEP 6~9 설정 + 사람 결정) + PLOT 마크업(`PLOT_MARKUP.png`). 원본 큰 파일은 제출하지 않고 아래 '원본 목록'으로 참조합니다.")
    a("")
    a("## 1. 물량 요약 (01_scope.csv와 같음)")
    a("| scope_id | 항목 | 규격 | 단위 | 물량 | 여유(margin) | Rule |" + (" R" + str(prev["round"]) + " 대비 |" if prev else ""))
    a("|---|---|---|---|---|---|---|" + ("---|" if prev else ""))
    pq = (prev or {}).get("qty") or {}
    for x in items:
        if x["disposition"] != "DIRECT":
            continue
        diff = ""
        if prev:
            o = pq.get(x["scope_id"])
            diff = " | 신규" if o is None else (f" | {x['value'] - o:+g}" if x["value"] != o else " | -")
        a(f"| {x['scope_id']} | {x['item_name']} | {x['spec']} | {x['unit']} | {x['value']:g} | {'' if x['margin'] is None else format(x['margin'], 'g')} | {x['rule_id']}{diff} |")
    for k in pq:
        if prev and k not in {x["scope_id"] for x in items}:
            a(f"| {k} | (없어짐) | | | 0 | | | {-pq[k]:+g} |")
    a("")
    a("범위 밖: " + "; ".join(f"{x['scope_id']} {x['item_name']} = {x['disposition']} ({x['exclude']})" for x in items if x["disposition"] != "DIRECT"))
    a("")
    a("## 2. 기본값과 다른 설계 가정 (현재 값)")
    ch = [(k, names.get(k, k), v.get(k), d_) for k, d_ in defaults.items() if v.get(k) != d_]
    if ch:
        a("| 설정 | 현재 | 기본값 |")
        a("|---|---|---|")
        for k, nm, cur, d_ in ch:
            a(f"| {nm} (`{k}`) | {cur} | {d_} |")
    else:
        a("(없음)")
    a("")
    a("## 3. 사람 결정 (원도 보정 · 배치 수정) — 자세히 evidence/correction_log.csv")
    from collections import Counter
    for kind, c in Counter(x["kind"] for x in corr).items():
        a(f"- {kind}: {c}건")
    a("")
    a(f"## 4. 이번 Rev(R{n})에 반영한 코멘트")
    now_ = [r for r in rules if r.get("round_applied") == n]
    if now_:
        for r in now_:
            a(f"- {r['id']} → {r.get('rule_id') or 'Base 수정'}: \"{r['text']}\"" + (f" (대상 {r['target']})" if r.get("target") else ""))
    else:
        a("- 없음" + (" (R0 기준선)" if n == 0 else ""))
    a("")
    a("## 5. 3D와 PLOT이 다른 곳 (프로토콜 P11) — 자세히 evidence/plot_vs_3d.csv")
    p11 = p11 or []
    if p11:
        a("| 구분 | 항목 | 3D | 물량 영향 | 판정 | 조치 |")
        a("|---|---|---|---|---|---|")
        big = lambda x: x[5] == "HOLD" or "큰 차이" in x[5]
        a("그림은 3D를 따르고 물량은 Base 그대로입니다 (P11). 아래는 차이 기록이며 질문이 아닙니다.")
        a("")
        for r in [x for x in p11 if big(x)] + [x for x in p11 if not big(x) and x[0] != "높이"][:12]:
            a(f"| {r[0]} | {r[1]} | {r[3]} | {r[4]} | {r[5]} | {r[6]} |")
    else:
        a("- 없음 (3D 모델 없음)")
    a("")
    a("## 6. 원본 목록 (제출하지 않음 · 요청 시 제공)")
    a("| source_id | 파일 | Rev | authority | SHA-256 |")
    a("|---|---|---|---|---|")
    for s in sources:
        a(f"| {s['source_id']} | {s['filename']} | {s['revision']} | {s['authority']} | {(s.get('checksum') or '')[7:23]}… |")
    a("")
    a("## 7. 이 제출 묶음")
    for z in zip_list:
        a(f"- {z}")
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------ 제출 zip
SUBMIT_EVIDENCE = ("correction_log.csv", "model_checks.json", "pid_io_audit.csv", "plot_vs_3d.csv", "COMMON_PROTOCOL.md", "COMMON_PROTOCOL.json")


def make_zip(pkg: Path, n: int, seven_only: bool = False) -> Path:
    z = pkg / f"{PROFILE}_R{n}_제출{'_7종' if seven_only else ''}.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(pkg.iterdir()):
            if f.is_file() and f.suffix != ".zip" and (not seven_only or re.match(r"^0\d_", f.name)):
                zf.write(f, f.name)
        if not seven_only:
            for f in sorted((pkg / "model").iterdir()):
                zf.write(f, f"model/{f.name}")
            for f in sorted((pkg / "evidence").iterdir()):
                if f.name in SUBMIT_EVIDENCE or f.name.startswith("run_"):
                    zf.write(f, f"evidence/{f.name}")
    return z


def zip_list(seven_only=False) -> list:
    l = ["00_manifest.json ~ 06_model_handoff.json (표준 7종)"]
    if not seven_only:
        l += ["model/ 보강 모델 HTML + STRUCTURED_MODEL_DATA (DELTA)", PROMPT_NAME + " (회사 AI용 3D 구현 프롬프트)",
              "BASE_SUMMARY.md + PLOT_MARKUP.png", "checkpoint_*.json (회사 Copilot RESUME)",
              "evidence/ COMMON_PROTOCOL.md (공통 프로토콜, 엔지니어 · 컴퓨터 · 유지보수 관점) · plot_vs_3d.csv (3D와 PLOT 차이, P11) · run_*.json · correction_log.csv · model_checks.json · pid_io_audit.csv (큰 근거 파일은 참조)"]
    return l


# ------------------------------------------------------------------ AI가 그린 3D를 패키지에 붙이기
def attach_ai_model(pkg: Path, n: int, src: Path) -> dict:
    """the company AI's model becomes the SUPPLEMENTED_MODEL of this round; our program's drawing stays as a reference."""
    dst = pkg / "model" / f"{PROFILE}_Seed03_R{n}_AI.html"
    shutil.copy2(src, dst)
    h6p = pkg / "06_model_handoff.json"
    h6 = json.loads(h6p.read_text(encoding="utf-8"))
    ref = [x for x in h6["artifacts"] if x["kind"] == "SUPPLEMENTED_MODEL" and not x["path"].endswith("_AI.html")]
    for x in ref:
        x["kind"] = "SUPPORTING_FILE"
        x["note"] = "pid_io 참고 그림 (회사 AI 작성본이 SUPPLEMENTED_MODEL)"
    h6["artifacts"] = [x for x in h6["artifacts"] if not x["path"].endswith("_AI.html")]
    h6["artifacts"].insert(0, {"path": f"model/{dst.name}", "kind": "SUPPLEMENTED_MODEL", "sha256": sha(dst), "size_bytes": dst.stat().st_size,
                               "note": f"회사 AI가 {PROMPT_NAME} R{n}로 작성"})
    for c in h6["checks"]:
        if c["check_id"] in ("BASELINE_INTEGRITY", "GEOMETRY_ATTRIBUTES", "REPRODUCIBILITY"):
            c["status"] = "HOLD"
            c["evidence"] = ("AI 작성본: 사람이 원본 Seed와 열어 비교 필요 (자동 바이트 대조는 pid_io 참고 그림에만). " + c["evidence"])[:600]
    h6p.write_text(json.dumps(h6, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"file": dst.name, "sha256": sha(dst)}


# ------------------------------------------------------------------ v13.9 코파일럿 대화 (프로토콜 P12)
GUIDE_NAME = "COPILOT_GUIDE.md"
ANSWERS_NAME = "COPILOT_ANSWERS.json"
ANSWERS_FORMAT = "pid_io-copilot-answers-1"
ANSWER_FIELDS = ("id", "about", "picture", "question", "recommendation", "answer", "what", "reason", "scope", "kind", "by")


def _rule_text(common: dict, rid: str, view: str = "computer") -> str:
    from .common_rules import master_text, render, state
    r = next((x for x in (common or {}).get("rules", []) if x["id"] == rid), None)
    if not r:
        return ""
    if state(r, view) in ("다시 번역 필요", "질문 있음"):
        return master_text(r)
    return render(((r.get("translations") or {}).get(view) or {}).get("text"), r.get("params") or {})


def answers_template(project: str, n: int) -> dict:
    return {"format": ANSWERS_FORMAT, "project": project, "round": f"R{n}",
            "how": "코파일럿이 사람과 대화한 뒤 items에 한 건씩 적는다. reason(왜)과 scope(이번만 / 항상)가 빠진 항목은 pid_io가 읽지 않고 되돌린다.",
            "items": []}


def copilot_guide(project: str, n: int, common: dict, p11: list, rules: list, picks: list | None = None) -> str:
    """the conversation guide for VS Code Copilot (Korean). The rule itself is P12 of the common protocol - this file
    only puts it next to this round's material."""
    from .common_rules import master_text
    p12 = next((x for x in (common or {}).get("rules", []) if x["id"] == "P12"), None)
    mq = ((p12 or {}).get("params") or {}).get("max_q", 5)
    L = []
    a = L.append
    a(f"# 코파일럿 대화 안내 — {project} · R{n}")
    a("")
    a("> 이 파일은 VS Code 코파일럿이 읽고 사람과 **한국어로** 대화하기 위한 안내입니다. 규칙의 원본은 공통 프로토콜 "
      "P12 · P11의 엔지니어 관점(마스터)이고, 여기 글과 다르면 마스터(COMMON_PROTOCOL.md)를 따릅니다.")
    a("")
    a("## 1. 너의 역할")
    a("- 사람이 3D 결과(AI가 그린 3D)를 보고 한 코멘트를 **규칙으로 바꾸는 것**이 일이다. 질문은 드물게 한다.")
    a("- 길이 · 위치 · 물량을 재거나 계산하지 않는다. 숫자는 이 폴더의 pid_io 파일(BASE_SUMMARY.md, evidence/plot_vs_3d.csv)에 있는 값만 쓴다.")
    a("- 어느 도면(PLOT / 3D)이 맞는지는 묻지 않는다. 차이는 P11대로 처리되어 있다: **그림은 3D, 물량은 Base**.")
    a("")
    a("## 2. 대화 규칙 (P12)")
    a(_rule_text(common, "P12") or (master_text(p12) if p12 else "(P12 없음 - 공통 프로토콜을 확인하세요)"))
    a("")
    a("## 3. 대화 순서")
    a("1. 시작 인사 한 줄 + \"3D 보시고 코멘트 있으면 말씀해 주세요. 제가 먼저 물어볼 것은 N건이에요.\"")
    a(f"2. 아래 4번 '물어볼 후보'가 있으면 한 건씩 (최대 {mq}건): 그림 파일 이름 → 상황 한 줄 → **추천안** → 다른 선택과 결과 → \"이대로 할까요? (응 / 다르게)\"")
    a("3. 사람이 코멘트하거나 '다르게'라고 하면: \"왜요?\" 한 번. 이유를 짧게 받아 적는다.")
    a("4. \"이번만이에요, 항상이에요?\" — 이번만 = 이 프로젝트 3D 프롬프트, 항상 = 공통 프로토콜 개정안(엔지니어 승인 후).")
    a("5. 'PLOT이 옛 도면'처럼 Base 입력이 틀린 얘기면 kind = BASE 로 적고 \"새 PLOT을 넣고 pid_io를 다시 돌려야 해요\"라고 알린다.")
    a("6. 다 끝나면 6번 형식으로 답 파일을 쓰고, 사람에게 \"pid_io 앱 STEP 10 → 3D 루프 → '코파일럿 답 읽기'를 눌러 주세요\"라고 안내한다.")
    a("")
    a("예시")
    a("```")
    a("AI: Q3_OB3.png 를 열어 주세요. 3D에는 OB3 다리가 있고 PLOT에는 없어요.")
    a("    추천: 그림은 3D대로 다리를 두고, 케이블은 Base대로 다리 위로 보내지 않을게요. (케이블 변화 0 m)")
    a("    다른 길: 케이블을 다리로 보내면 +3,175 m (BASE_SUMMARY 5번 표). 이대로 할까요? (응 / 다르게)")
    a("사람: 다르게. 다리는 PLOT의 X 표시 자리에 그려.")
    a("AI: 왜요?")
    a("사람: 도로 횡단은 PLOT이 정한 자리라서.")
    a("AI: 이번만이에요, 항상이에요?")
    a("사람: 항상.")
    a("```")
    a("")
    a("## 4. 물어볼 후보 (pid_io가 찾은 것)")
    if picks:
        for i, q in enumerate(picks[:mq], 1):
            a(f"{i}. **{q.get('about', '')}** — {q.get('question', '')} 추천: {q.get('recommendation', '')}"
              + (f" (그림 {q['picture']})" if q.get("picture") else ""))
    else:
        a("- 없음. 사람의 코멘트를 기다린다. (PLOT에도 3D에도 없는 배치, 3D를 따라 그렸더니 이상한 곳이 생기면 pid_io가 여기에 올린다)")
    a("")
    a("## 5. 묻지 말 것 — 이미 P11로 처리된 차이 (참고)")
    big = [r for r in (p11 or []) if r[5] == "HOLD" or "큰 차이" in r[5]]
    for r in (big + [r for r in (p11 or []) if r not in big and r[0] != "높이"])[:10]:
        a(f"- {r[0]} · {r[1]}: {r[3]} {r[4]} → {r[6]}")
    if not p11:
        a("- (3D 모델 없음)")
    a("")
    a("## 6. 답 파일 쓰는 법")
    a(f"이 폴더의 `{ANSWERS_NAME}` 의 items 에 한 건씩 추가한다. 한 코멘트 = 한 항목.")
    a("")
    a("| 칸 | 내용 |")
    a("|---|---|")
    for k, t in (("id", "A1, A2 … (이 파일 안에서 겹치지 않게)"), ("about", "대상 (예: OB3 오버브리지, 10-TK-801 주변 트레이)"),
                 ("picture", "보여 준 그림 파일 이름 (없으면 빈칸)"), ("question", "AI가 물은 말 (사람이 먼저 코멘트했으면 빈칸)"),
                 ("recommendation", "AI 추천안 (없으면 빈칸)"), ("answer", "응 / 다르게 / 코멘트"),
                 ("what", "3D에 무엇을 어떻게 그릴지 한 문장 (숫자는 pid_io 값만)"), ("reason", "왜 — 사람이 말한 이유 (필수)"),
                 ("scope", "이번만 / 항상 (필수)"), ("kind", "3D (그리는 법) / BASE (PLOT · 산출근거 입력이 틀림)"), ("by", "답한 사람 이름")):
        a(f"| {k} | {t} |")
    a("")
    a("```json")
    a(json.dumps({"id": "A1", "about": "OB3 오버브리지", "picture": "Q3_OB3.png", "question": "그림은 3D대로 둘까요?",
                  "recommendation": "다리는 3D대로, 케이블은 Base대로", "answer": "다르게", "what": "OB3 다리를 PLOT의 X 표시 자리에 그린다",
                  "reason": "도로 횡단 위치는 PLOT이 정한다", "scope": "항상", "kind": "3D", "by": "홍길동"}, ensure_ascii=False))
    a("```")
    a("")
    a("## 7. 지금 프롬프트에 들어 있는 규칙 (중복 코멘트 피하기)")
    on = [c for c in rules if c.get("status") == "APPLIED" and c.get("rule_id")]
    for c in on:
        a(f"- {c['rule_id']}: {c.get('computer_text') or c.get('rule_text')}")
    if not on:
        a("- 없음")
    a("")
    return "\n".join(L)


def import_answers(pdir: Path, data: dict) -> dict:
    """COPILOT_ANSWERS.json -> comments (OPEN, a person approves in STEP 10). scope 이번만 -> 프로젝트, 항상 -> 공통.
    kind BASE -> a Base-fix comment. Missing reason / scope -> HOLD (sent back, not imported). Same item twice -> skipped."""
    if (data or {}).get("format") != ANSWERS_FORMAT:
        raise ValueError(f"답 파일 형식이 다릅니다 (format = {ANSWERS_FORMAT} 이어야 함)")
    d = load_rules(pdir)
    have = {c.get("answer_key") for c in d["comments"] if c.get("answer_key")}
    added, hold, skipped = [], [], []
    for it in data.get("items") or []:
        it = {k: str(it.get(k) or "").strip() for k in ANSWER_FIELDS}
        key = hashlib.sha256(json.dumps([data.get("round"), it], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
        if key in have:
            skipped.append(it["id"])
            continue
        why = [w for w, bad in (("이유(reason) 없음", not it["reason"]), ("범위(scope: 이번만 / 항상) 없음", it["scope"] not in ("이번만", "항상")),
                                ("무엇을(what) 없음", not it["what"])) if bad]
        if why:
            hold.append({"id": it["id"], "why": ", ".join(why)})
            continue
        base = it["kind"].upper() == "BASE"
        comment_update(pdir, {"add": {"text": f"{it['what']} (이유: {it['reason']})", "target": it["about"],
                                      "kind": "BASE" if base else "PROMPT", "rule_text": f"{it['what']} — 이유: {it['reason']}",
                                      "scope": "공통" if it["scope"] == "항상" else "프로젝트", "by": it["by"]}})
        d = load_rules(pdir)
        c = d["comments"][-1]
        c.update(answer_key=key, src="copilot", answer=it)
        save_rules(pdir, d)
        have.add(key)
        added.append(c["id"])
    return {"added": added, "hold": hold, "skipped": skipped}


# ------------------------------------------------------------------ v13.14 코파일럿 작업 키트 (A안: 우리 그리기 코드 + 붙이고 고치기만)
KIT_DIR = "copilot"
WORK_NAME = "작업본.html"            # Seed 원본 + 계장 연결 (배관 부분은 그대로)
LAYER_NAME = "inst_layer.js"         # 계장 그리기 코드 - 코파일럿이 고치는 곳은 여기뿐
DATA_NAME = "inst_data.js"           # 그릴 데이터 (window.PIDIO_INST) - 고치지 않음
START_NAME = "시작하세요.md"
KIT_START = "<!--pidio:start-->"
KIT_END = "<!--pidio:end-->"
HOOK = ("/*pidio-hook*/ try { if (window.PIDIO_LAYER) window.PIDIO_LAYER({ THREE, scene, G, layerBox, mat, clickables, renderer, state, clipPlane, camera, controls, "
        "popup, esc, focusOn, tween, hidePopup, requestShadow, getShowPopup: () => showPopup, setShowPopup: f => { showPopup = f; }, "
        "getApplyAppearance: () => applyAppearance, setApplyAppearance: f => { applyAppearance = f; } }); } "
        "catch (e) { console.log('[pid_io] 정밀 연결 안 됨 (' + e.message + ') → 기본 연결'); }")
# v13.18 기본 연결: any Three.js 3D. Three.js reports every Scene / WebGLRenderer it creates to window.__THREE_DEVTOOLS__
# (the hook its devtools use); we catch them, wrap render() to learn the camera, and run the same drawing code
# with small stand-ins for the Seed's panel / popup / material helpers.
GENERIC_JS = r"""
/* ---- pid_io 기본 연결 (배관 3D 구조가 달라도: Three.js 장면 · 카메라를 직접 찾아 붙임) ---- */
(function () {
  const DT = window.__THREE_DEVTOOLS__ || (window.__THREE_DEVTOOLS__ = new EventTarget());
  const seen = { scenes: [], renderer: null, scene: null, camera: null };
  DT.addEventListener('observe', ev => { const o = ev.detail; if (!o) return;
    if (o.isScene) seen.scenes.push(o);
    if (o.isWebGLRenderer && !seen.renderer) { seen.renderer = o; const r0 = o.render.bind(o);
      o.render = function (sc, cam) { if (sc && sc.isScene && cam && cam.isCamera) { seen.scene = sc; seen.camera = cam; } return r0(sc, cam); }; } });
  window.__PIDIO_SEEN = seen;
  async function go() {
    if (window.__pidioHooked || !window.PIDIO_LAYER || !window.PIDIO_INST) return;
    if (!seen.scene || !seen.camera) { console.log('[pid_io] 3D 장면을 찾지 못함 - 기본 연결 불가'); return; }
    let THREE = window.THREE;
    if (!THREE || !THREE.Group) { try { THREE = await import('three'); } catch (e) { THREE = null; } }
    if (!THREE || !THREE.Group) { console.log('[pid_io] three 모듈을 찾지 못함 - 기본 연결 불가'); return; }
    const scene = seen.scene, camera = seen.camera, renderer = seen.renderer;
    const css = document.createElement('style');
    css.textContent = '#pidio-box{position:fixed;top:12px;right:12px;z-index:2147482000;background:rgba(15,23,42,.92);color:#e6eefc;border:1px solid #fbbf24;border-radius:10px;padding:8px 10px;font:13px system-ui,sans-serif;max-width:300px;max-height:70vh;overflow:auto}'
      + '#pidio-box .row{display:flex;gap:6px;align-items:center;margin:3px 0}#pidio-box .btn{background:#1e293b;color:#e6eefc;border:1px solid #475569;border-radius:6px;padding:2px 6px;cursor:pointer;font:inherit}'
      + '#pidio-pop{position:fixed;left:12px;top:12px;z-index:2147482001;background:rgba(15,23,42,.95);color:#e6eefc;border:1px solid #38bdf8;border-radius:10px;padding:10px;font:12.5px system-ui,sans-serif;max-width:380px;max-height:80vh;overflow:auto;display:none}'
      + '#pidio-pop.show{display:block}#pidio-pop table{border-collapse:collapse}#pidio-pop td{padding:2px 6px;border-top:1px solid #334155;vertical-align:top}'
      + '#pidio-pop .ph{display:flex;justify-content:space-between;gap:8px}#pidio-pop .k{opacity:.7;font-size:11px}#pidio-pop .t{font-weight:700}#pidio-pop .close{background:none;border:0;color:#e6eefc;cursor:pointer}';
    document.head.appendChild(css);
    const layerBox = document.createElement('div'); layerBox.id = 'pidio-box'; document.body.appendChild(layerBox);
    const popup = document.createElement('div'); popup.id = 'pidio-pop'; document.body.appendChild(popup);
    const esc = t => String(t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
    const mat = (color, o = {}) => new THREE.MeshStandardMaterial({ color, metalness: o.metal ?? 0.3, roughness: o.rough ?? 0.6,
      emissive: o.emissive ?? 0x000000, transparent: !!o.transparent, opacity: o.opacity ?? 1, side: o.side ?? THREE.FrontSide, depthWrite: o.depthWrite ?? true });
    let tw = null;
    const tween = (pos, tgt) => { tw = { p0: camera.position.clone(), t0: (window.__pidioTarget || tgt).clone(), p1: pos.clone(), t1: tgt.clone(), k: 0 }; };
    (function tick() { if (tw) { tw.k = Math.min(1, tw.k + 0.06); const e = tw.k * tw.k * (3 - 2 * tw.k);
        camera.position.lerpVectors(tw.p0, tw.p1, e); const t = tw.t0.clone().lerp(tw.t1, e); camera.lookAt(t); window.__pidioTarget = t; if (tw.k >= 1) tw = null; }
      requestAnimationFrame(tick); })();
    const focusOn = (v, d = 30) => tween(v.clone().add(new THREE.Vector3(d * 0.6, d * 0.7, d * 0.6)), v);
    const hidePopup = () => popup.classList.remove('show');
    let showPopup = () => {};
    const clickables = [];
    const ray = new THREE.Raycaster(), ndc = new THREE.Vector2(); let down = null;
    const cv = renderer.domElement;
    cv.addEventListener('pointerdown', e => { down = [e.clientX, e.clientY]; });
    cv.addEventListener('pointerup', e => { if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 4) return;
      const r = cv.getBoundingClientRect(); ndc.set((e.clientX - r.left) / r.width * 2 - 1, -(e.clientY - r.top) / r.height * 2 + 1);
      ray.setFromCamera(ndc, camera); const h = ray.intersectObjects(clickables.filter(o => { let p = o; while (p) { if (!p.visible) return false; p = p.parent; } return true; }), false)
        .filter(x => !window.__pidClip || window.__pidClip(x.point))[0];
      if (h && h.object.userData.pick) showPopup('inst', h.object.userData.pick.ref); });
    const G = {};
    window.__PIDIO_MODE = '기본';
    window.PIDIO_LAYER({ THREE, scene, G, layerBox, mat, clickables, renderer, state: { section: false }, clipPlane: new THREE.Plane(),
      camera, controls: null, popup, esc, focusOn, tween, hidePopup, requestShadow: null,
      getShowPopup: () => showPopup, setShowPopup: f => { showPopup = f; }, getApplyAppearance: () => () => {}, setApplyAppearance: () => {} });
    console.log('[pid_io] 기본 연결로 붙였습니다');
  }
  window.addEventListener('load', () => setTimeout(go, 2500));
})();
"""
LAYER_IDS = ("inst_tray", "inst_cable", "inst_jb", "inst_support")


def layer_js() -> str:
    """the INST block of our preview (twin.INJECT), as a classic script the Seed calls through one hook line."""
    from .twin import INJECT
    s = INJECT.strip("\n")
    s = s.replace("{\n  const INST = __INST__;",
                  "window.PIDIO_LAYER = function (S) {\n"
                  "  const { THREE, scene, G, layerBox, mat, clickables, renderer, state, clipPlane, camera, controls, popup, esc, focusOn, tween, hidePopup, requestShadow } = S;\n"
                  "  const INST = window.PIDIO_INST;", 1)
    s = s.replace("const _aa = applyAppearance; applyAppearance = function () { _aa(); syncClip(); };",
                  "const _aa = S.getApplyAppearance(); S.setApplyAppearance(function () { _aa(); syncClip(); });", 1)
    s = s.replace("focusOn(V(h.p), 28); showPopup('inst',", "focusOn(V(h.p), 28); S.getShowPopup()('inst',", 1)
    s = s.replace("const _showPopup = showPopup;\n  showPopup = function (kind, d) {", "const _showPopup = S.getShowPopup();\n  S.setShowPopup(function (kind, d) {", 1)
    s = s.replace("popup.querySelector('.close').addEventListener('click', hidePopup);\n  };\n  // v13.15 view",
                  "popup.querySelector('.close').addEventListener('click', hidePopup);\n  });\n  // v13.15 view", 1)
    for must in ("S.setShowPopup(function", "});\n  // v13.15 view", "S.setApplyAppearance(", "S.getShowPopup()('inst'", "window.PIDIO_INST"):
        if must not in s:
            raise RuntimeError(f"inst_layer.js 변환 실패: {must!r} (twin.INJECT가 바뀜)")
    assert s.rstrip().endswith("}"), "INJECT end"
    s = s.rstrip()[:-1] + "};\n"
    s = s.replace("window.PIDIO_LAYER = function (S) {\n", "window.PIDIO_LAYER = function (S) {\n  window.__pidioHooked = true; window.__PIDIO_MODE = window.__PIDIO_MODE || '정밀';\n", 1)
    head = ("/* pid_io 계장 그리기 코드 (inst_layer.js) - 작업본.html이 마지막 한 줄(pidio-hook)로 이 함수를 부릅니다.\n"
            "   코파일럿: 규칙은 이 파일만 고쳐서 반영합니다. 데이터는 window.PIDIO_INST (inst_data.js, 고치지 않음).\n"
            "   레이어는 4개만: inst_tray (트레이/트렌치) · inst_cable (케이블) · inst_jb (JB) · inst_support (서포트). */\n")
    return head + s + GENERIC_JS


def inst_slim(inst: dict) -> dict:
    """only what the picture uses (4 layers, representative supports)."""
    sup = thin_points(inst.get("supports") or [], lambda x: x["p"], lambda x: x.get("type"))
    cab = [c for c in inst.get("cables") or [] if c.get("kind") != "분기"]
    out = {k: inst.get(k) for k in ("version", "project", "transform") if k in inst}
    out.update(trays=inst.get("trays") or [], cables=cab, jbs=inst.get("jbs") or [], supports=sup, joints=inst.get("joints") or [])
    out["counts"] = {"trays": len(out["trays"]), "cables": len(cab), "jbs": len(out["jbs"]), "supports": len(sup), "joints": len(out["joints"])}
    return out


def data_js(inst: dict) -> str:
    return ("/* pid_io 그릴 데이터 - 고치지 마세요 (앱이 만든 값 그대로) */\nwindow.PIDIO_INST = "
            + json.dumps(inst_slim(inst), ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/") + ";\n")


def work_html(seed: str) -> str:
    s = seed.replace("(!state.section || h.point.y <= state.sectionH)",
                     "(!state.section || h.point.y <= state.sectionH) && (!window.__pidClip || window.__pidClip(h.point))", 1)
    tag = f'{KIT_START}<script src="{DATA_NAME}"></script><script src="{LAYER_NAME}"></script>{KIT_END}\n'
    i = s.find('<script type="module">')
    if i >= 0 and attach_mode(seed) == "정밀":
        j = s.find("</script>", i)
        s = s[:j] + "\n" + HOOK + "\n" + s[j:]
    h = s.lower().find("<head>")                    # our scripts first: the devtools hook must exist before three loads
    k = h + 6 if h >= 0 else 0
    return s[:k] + tag + s[k:]


HOOK_NAMES = ("scene", "G", "layerBox", "clickables", "renderer", "state", "clipPlane", "camera", "controls", "popup", "esc")
HOOK_FUNCS = ("mat", "focusOn", "tween", "hidePopup", "showPopup", "applyAppearance")


def attach_mode(seed: str) -> str:
    """정밀 = the Seed declares every name the hook uses (layer panel, popup, section view join in);
    기본 = Three.js but other names (our own panel); 불가 = no Three.js."""
    has_three = bool(re.search(r"""["']three["']\s*:|three(@[\d.]+)?/build/three|three\.module|THREE\.WebGLRenderer""", seed))
    if not has_three:
        return "불가"
    mod = seed[seed.find('<script type="module">'):] if '<script type="module">' in seed else ""
    ok = mod and all(re.search(r"\b(const|let|var)\s+" + n + r"\b", mod) for n in HOOK_NAMES) and \
        all(re.search(r"\bfunction\s+" + n + r"\b", mod) for n in HOOK_FUNCS)
    return "정밀" if ok else "기본"


def common_off(pdir: Path) -> list:
    """v13.19: common rules switched off for this project only (common_off.json) - they stay in the company protocol."""
    try:
        return list(json.loads((Path(pdir) / "common_off.json").read_text(encoding="utf-8")))
    except Exception:                                    # noqa: BLE001
        return []


def common_drawing_rules(common: dict | None, rules: list, off: list | None = None) -> list:
    """v13.19: '항상' rules learned from 3D comments (any project) = common protocol rules with src comment / lesson.
    The ones that came from this project's own comments are already in the project list - not twice."""
    own = {r.get("common_id") for r in rules if r.get("common_id")}
    return [(r["id"], r.get("title") or "", _rule_text(common, r["id"]) or "") for r in (common or {}).get("rules", [])
            if r.get("src") in ("comment", "lesson") and r["id"] not in own and r.get("status") != "RETIRED" and r["id"] not in (off or [])]


def start_md(project: str, n: int, rules: list, counts: dict, mode: str = "정밀", layer_from: int | None = None,
             common: dict | None = None, off: list | None = None) -> str:
    act = [r for r in rules if r.get("status") == "APPLIED" and r.get("kind") == "PROMPT" and r.get("rule_id")]
    com = common_drawing_rules(common, rules, off)
    L = [f"# 시작하세요 — 계장 3D · {project} · {n}판", ""]
    if layer_from is not None:
        L += [f"> **이번 `{LAYER_NAME}`은 {layer_from}판에서 받아 들인 코드(지난 답안)입니다.** 이미 반영된 규칙은 그대로 두고, "
              "아래에서 **(새)** 표시된 규칙과 ⚠ 표시(지난 판에 안 지켜짐)만 고치세요. 새로 짜지 마세요.", ""]
    L += [
         "이 폴더의 파일 4개:",
         f"- `{WORK_NAME}` — 배관 3D 원본 + 계장 연결 두 군데. **고치지 마세요.**",
         f"- `{LAYER_NAME}` — 계장 그리기 코드. **고칠 곳은 이 파일뿐입니다.**",
         f"- `{DATA_NAME}` — 그릴 데이터. 열어서 읽거나 옮겨 적지 말고, 고치지 마세요 (코드가 읽습니다).",
         f"- `{START_NAME}` — 이 안내.", "",
         f"이번 배관 3D 연결: **{mode}**" + (" (레이어 목록 · 클릭 팝업 · 단면 보기까지 배관 3D에 같이 붙음)" if mode == "정밀" else
                                          " (배관 3D 구조가 달라 오른쪽 위 pid_io 패널에 계장 레이어가 따로 뜸 - 정상)"), "",
         "## 할 일 (대화도 이 순서로 3번)",
         f"1. `{WORK_NAME}`을 브라우저로 엽니다. 왼쪽 레이어 목록에 **계장 4개**(트레이 / 트렌치 · 케이블 · JB · 서포트)가 있고, "
         "카메라를 멀리 빼도 **트레이 줄이 보이는지** 확인합니다. 안 보이거나 오류가 있으면 `" + LAYER_NAME + "`만 고쳐서 보이게 합니다.",
         "2. 아래 **이번 판 규칙**과 **공통 규칙**을 `" + LAYER_NAME + "`에 반영합니다." + ("" if (act or com) else " (이번 판은 규칙 없음 - 1과 3만)"),
         "3. 보고: 규칙 번호별로 고친 곳, 브라우저 콘솔의 `[pid_io] INST layer` 개수, 이상했던 곳.", "",
         "## 지킬 것",
         f"- 레이어는 `inst_tray` · `inst_cable` · `inst_jb` · `inst_support` 4개만. 계기·CCR·중심선 같은 레이어를 만들지 않습니다.",
         f"- `{WORK_NAME}`(배관·장비·랙)과 `{DATA_NAME}`은 바꾸지 않습니다. 새 라이브러리·버전 변경 금지.",
         f"- 그릴 개수(데이터 기준): 트레이 {counts.get('trays')} · 케이블 {counts.get('cables')} · JB {counts.get('jbs')} · 서포트 {counts.get('supports')} · 조인트 {counts.get('joints')}.", "",
         "## 이번 판 규칙"]
    if act:
        for r in act:
            nk = not_kept(r)
            new = " **(새)**" if (layer_from is not None and (r.get("round_applied") or 0) > layer_from) else ""
            L.append(f"- **규칙 {int(r['rule_id'][3:])}**{new}{' (대상 ' + r['target'] + ')' if r.get('target') else ''}: {r.get('computer_text') or r['rule_text']}"
                     + (f" — ⚠ {nk}판에서 안 지켜졌습니다. 반드시 지키세요." if nk is not None else ""))
    elif not com:
        L.append("- 없음")
    if com:                                              # v13.19: 다른 프로젝트에서 쌓인 '항상' 규칙도 0판부터
        L += ["", f"## 공통 규칙 (회사 공통 프로토콜 v{(common or {}).get('version')} · 다른 프로젝트 3D 코멘트에서 쌓인 '항상' 규칙)",
              "이 프로젝트에서도 똑같이 지킵니다. 태그 · 번호 대신 일반 표현이라 이 프로젝트 객체에 맞춰 적용하세요."]
        for rid, title, txt in com:
            L.append(f"- **공통 {rid}** {title}: {txt}")
    L += ["", "## 끝나면 (사람이 함)", f"`{WORK_NAME}`과 `{LAYER_NAME}` 두 파일을 pid_io 앱 2단계 점선 상자에 **같이** 끌어다 놓습니다. 앱이 하나의 HTML로 합치고 점검합니다."]
    return "\n".join(L) + "\n"


ACCEPTED_LAYER = "accepted_" + LAYER_NAME      # v13.19: the inst_layer.js the person dropped back for this 판 (그 판의 답안)


def make_kit(pkg: Path, n: int, seed_path: Path, inst: dict, rules: list, project: str,
             layer_code: str | None = None, layer_from: int | None = None, common: dict | None = None, off: list | None = None) -> Path:
    """layer_code = the previous 판's accepted inst_layer.js (지난 답안) - the new 판 starts from it, not from a blank page."""
    kd = Path(pkg) / KIT_DIR
    kd.mkdir(exist_ok=True)
    seed_txt = Path(seed_path).read_text(encoding="utf-8")
    (kd / WORK_NAME).write_text(work_html(seed_txt), encoding="utf-8")
    (kd / LAYER_NAME).write_text(layer_code or layer_js(), encoding="utf-8")
    (kd / DATA_NAME).write_text(data_js(inst), encoding="utf-8")
    (kd / START_NAME).write_text(start_md(project, n, rules, inst_slim(inst)["counts"], attach_mode(seed_txt),
                                          layer_from if layer_code else None, common, off), encoding="utf-8")
    z = Path(pkg) / f"{PROFILE}_R{n}_코파일럿.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in (START_NAME, WORK_NAME, LAYER_NAME, DATA_NAME):
            zf.write(kd / f, f)
    return z


def assemble_upload(files: dict, kit: Path) -> tuple[str, list]:
    """files = {name: text} dropped by the person. Returns one self-contained HTML + check list [{ok, what, fix}]."""
    html_name = next((k for k, v in files.items() if k.lower().endswith((".html", ".htm")) and "<script" in v), None)
    if not html_name:
        raise ValueError("HTML 파일이 없습니다 (작업본.html)")
    html = files[html_name]
    layer = next((v for k, v in files.items() if k.lower().endswith(".js") and "PIDIO_LAYER" in v), None)
    data = next((v for k, v in files.items() if k.lower().endswith(".js") and "PIDIO_INST =" in v), None)
    ours_data = (Path(kit) / DATA_NAME).read_text(encoding="utf-8") if (Path(kit) / DATA_NAME).exists() else None
    ours_work = (Path(kit) / WORK_NAME).read_text(encoding="utf-8") if (Path(kit) / WORK_NAME).exists() else None
    refs = f'src="{LAYER_NAME}"' in html
    if refs and not layer:
        raise ValueError(f"{html_name}이 {LAYER_NAME}을 씁니다 - {LAYER_NAME}도 같이 끌어다 놓으세요")
    checks = []
    if refs:
        checks.append({"ok": html == ours_work, "what": "작업본.html (배관 3D) 그대로" if html == ours_work else "작업본.html이 바뀌었습니다 - 배관 부분을 건드리지 않았는지 확인",
                       "fix": f"{WORK_NAME}은 고치지 말고, 바꾼 내용은 {LAYER_NAME}에서 하세요. {WORK_NAME}은 받은 그대로 되돌리세요."})
        d_ok = data is None or data == ours_data
        checks.append({"ok": d_ok, "what": "그릴 데이터 그대로" if d_ok else "inst_data.js가 바뀌었습니다 - 앱의 원래 데이터로 넣었습니다",
                       "fix": f"{DATA_NAME}은 고치지 마세요."})
        data = ours_data if (data is None or not d_ok) else data
        if data is None:
            raise ValueError(f"{DATA_NAME}을 찾지 못했습니다 - 같이 끌어다 놓으세요")
        html = html.replace(f'<script src="{DATA_NAME}"></script>', f"<script>{data}</script>", 1)
        html = html.replace(f'<script src="{LAYER_NAME}"></script>', f"<script>{layer}</script>", 1)
    code = layer or html
    hooked = "PIDIO_LAYER(" in html and "window.PIDIO_LAYER =" in code
    checks.append({"ok": hooked, "what": "계장 그리기 코드 연결됨" if hooked else "pid_io 그리기 코드가 연결돼 있지 않습니다 (코파일럿이 따로 그린 것으로 보임)",
                   "fix": f"받은 {WORK_NAME}과 {LAYER_NAME}을 그대로 쓰고, 고칠 것은 {LAYER_NAME}에서만 고치세요."})
    if layer:
        ids = set(re.findall(r"\['(inst_\w+)'", layer))
        extra, miss = sorted(ids - set(LAYER_IDS)), sorted(set(LAYER_IDS) - ids)
        checks.append({"ok": not extra and not miss, "what": "계장 레이어 4개" if not extra and not miss else
                       f"계장 레이어가 다릅니다 (더 있음 {', '.join(extra) or '-'} / 빠짐 {', '.join(miss) or '-'})",
                       "fix": "레이어는 inst_tray · inst_cable · inst_jb · inst_support 4개만 남기세요."})
    return html, checks
