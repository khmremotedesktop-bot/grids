/* pid_io 캡처 · 코멘트 (v13.10) - 앱이 3D HTML을 열 때 붙임. 어떤 Three.js 3D든 같은 방식.
   화면 캡처 → 동그라미 · 화살표 · 펜으로 표시 → 한 줄 코멘트 → 저장 = 프로젝트 코멘트 DB (review/comments/). */
(() => {
  const CFG = window.__PIDIO_CAP__ || {};
  const H = (t, a = {}, kids = []) => { const e = document.createElement(t); Object.assign(e, a); kids.forEach(k => e.append(k)); return e; };
  const css = `
  #pcap-bt{position:fixed;right:16px;bottom:16px;z-index:2147483000;background:#f59e0b;color:#111;border:0;border-radius:22px;padding:10px 16px;font:600 14px system-ui,sans-serif;box-shadow:0 4px 14px rgba(0,0,0,.45);cursor:pointer}
  #pcap-bt span{background:#111;color:#fbbf24;border-radius:10px;padding:1px 7px;margin-left:6px;font-size:12px}
  #pcap{position:fixed;inset:0;z-index:2147483001;background:rgba(5,10,20,.88);display:flex;gap:14px;padding:16px;box-sizing:border-box;font:14px system-ui,sans-serif;color:#e6eefc}
  #pcap *{box-sizing:border-box}
  #pcap div,#pcap label,#pcap b{position:static!important;transform:none!important}
  #pcap .pic{flex:1 1 auto!important;min-width:0;display:flex!important;flex-direction:column;gap:8px;height:100%}
  #pcap .wrap{flex:1 1 auto!important;display:flex!important;align-items:center;justify-content:center;min-height:0;overflow:hidden}
  #pcap canvas{position:static!important;inset:auto!important;display:block!important;width:auto!important;height:auto!important;max-width:100%!important;max-height:100%!important;
    border:1px solid #334155;cursor:crosshair;touch-action:none;z-index:auto!important}
  #pcap .tools button,#pcap .side button{background:#1e293b;color:#e6eefc;border:1px solid #475569;border-radius:8px;padding:6px 10px;margin-right:4px;cursor:pointer;font:inherit}
  #pcap .tools button.on{background:#f59e0b;color:#111;border-color:#f59e0b}
  #pcap .side{width:330px;flex:0 0 330px;overflow:auto;display:flex;flex-direction:column;gap:9px}
  #pcap textarea,#pcap input[type=text]{width:100%;box-sizing:border-box;background:#0f172a;color:#e6eefc;border:1px solid #475569;border-radius:8px;padding:7px;font:inherit}
  #pcap label.opt{display:block;padding:7px 9px;border:1px solid #334155;border-radius:8px;margin-top:4px;cursor:pointer}
  #pcap label.opt small{display:block;opacity:.7;margin-left:22px}
  #pcap .save{background:#f59e0b!important;color:#111!important;border-color:#f59e0b!important;font-weight:700}
  #pcap .msg{font-size:12.5px;opacity:.85}
  @media (max-width:800px){#pcap{flex-direction:column;overflow:auto}#pcap .side{width:auto}}`;
  document.head.append(H("style", { textContent: css }));

  // ---- remember the last clicked object id (popup title or any visible text that looks like an object number)
  let lastId = "";
  const ID_RE = /\b(?:CI-[A-Z]+:)?(?:TR|UG|JB|MC|MU|PK|CM|C|RT|RF|RC|UB|UM|UP|LS|TS|HS|EJ|PT)-[0-9A-Z][0-9A-Za-z/_-]*/;
  document.addEventListener("click", ev => {
    if (ev.target.closest && ev.target.closest("#pcap,#pcap-bt")) return;
    setTimeout(() => {
      const cand = [...document.querySelectorAll(".popup .t, #popup .t, [class*=popup] .t, [id*=popup] .t, [class*=popup], [id*=popup], [class*=info]")]
        .filter(e => e.offsetParent !== null);
      for (const e of cand) { const m = (e.textContent || "").match(ID_RE); if (m) { lastId = m[0]; return; } }
    }, 250);
  }, true);

  let count = CFG.count || 0;
  const bt = H("button", { id: "pcap-bt", type: "button", title: "지금 화면을 캡처하고 코멘트를 남깁니다" });
  const paint = () => { bt.innerHTML = `📷 캡처 · 코멘트${count ? `<span>${count}</span>` : ""}`; };
  paint();
  document.body.append(bt);

  // ---- v13.15 go to where a comment was made: saved camera view, else the object number via '계장 찾기'
  const goTo = x => {
    try { if (x.view && window.__PIDIO_VIEW) { window.__PIDIO_VIEW.go(x.view); return true; } } catch (e) { /* older 3D */ }
    const f = document.getElementById("instFind");
    if (x.target && f) { f.value = x.target; f.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); return true; }
    return false;
  };
  if (CFG.go) setTimeout(() => { if (!goTo(CFG.go)) console.log("[pid_io] 이 코멘트는 위치 기록이 없습니다"); }, 2500);

  // ---- v13.13 지난 판 코멘트: 이번 3D에서 고쳐졌나요? (반영 여부 확인)
  const prev = CFG.prev || [];
  if (prev.length) {
    const pv = H("div", { id: "pcap-prev" });
    Object.assign(pv.style, { position: "fixed", left: "16px", bottom: "16px", zIndex: 2147483000, width: "330px", maxHeight: "60vh", overflow: "auto",
      background: "rgba(15,23,42,.94)", color: "#e6eefc", border: "1px solid #f59e0b", borderRadius: "10px", padding: "10px", font: "13px system-ui,sans-serif" });
    const by = () => { try { return localStorage.getItem("pidio_by") || ""; } catch (e) { return ""; } };
    const draw = () => {
      const left = prev.filter(x => !x.done);
      pv.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center"><b style="color:#fbbf24">지난 판 코멘트 ${left.length}개 - 고쳐졌나요?</b><button type="button" id="pv-min" style="background:none;border:0;color:#e6eefc;cursor:pointer;font-size:16px">–</button></div>` +
        (left.length ? left.map(x => `<div style="border-top:1px solid #334155;margin-top:8px;padding-top:8px">
          ${x.img ? `<img src="${x.img}" data-go="${x.id}" title="눌러서 그 위치로" style="width:100%;border-radius:6px;cursor:pointer">` : ""}
          <div style="margin:4px 0">${x.again ? '<b style="color:#fca5a5">지난번에도 안 고쳐짐 · </b>' : ""}"${(x.text || "").replace(/</g, "&lt;")}"${x.target ? ` <span style="opacity:.7">(${x.target.replace(/</g, "&lt;")})</span>` : ""}</div>
          ${x.view || x.target ? `<button type="button" data-go="${x.id}" style="background:#1e3a8a;color:#fff;border:0;border-radius:6px;padding:5px 10px;cursor:pointer">📍 그 위치로</button> ` : ""}<button type="button" data-ok="${x.id}" style="background:#065f46;color:#fff;border:0;border-radius:6px;padding:5px 10px;cursor:pointer">✓ 고쳐짐</button>
          <button type="button" data-no="${x.id}" style="background:#7f1d1d;color:#fff;border:0;border-radius:6px;padding:5px 10px;cursor:pointer">✗ 안 고쳐짐</button></div>`).join("")
          : `<div style="margin-top:8px">다 확인했습니다. 안 고쳐진 것은 다음 판 프롬프트에서 강조됩니다.</div>`);
      pv.querySelector("#pv-min").onclick = () => { const b = [...pv.children].slice(1); const hid = b[0] && b[0].style.display === "none"; b.forEach(e => e.style.display = hid ? "" : "none"); };
      pv.querySelectorAll("[data-go]").forEach(b => b.onclick = () => { const x = prev.find(y => y.id === b.dataset.go); if (x && !goTo(x) && x.img) window.open(x.img); });
      pv.querySelectorAll("[data-ok],[data-no]").forEach(b => b.onclick = async () => {
        const id = b.dataset.ok || b.dataset.no, ok = !!b.dataset.ok;
        try { const r = await fetch(CFG.api + "/loop/verify", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id, round: CFG.round, ok, by: by() }) });
          if (!r.ok) throw new Error(r.status); prev.find(x => x.id === id).done = true; draw(); } catch (e) { alert("저장 실패: " + e.message); }
      });
    };
    draw();
    document.body.append(pv);
  }

  function grab() {
    const cs = [...document.querySelectorAll("canvas")].filter(c => c.width * c.height > 0);
    if (!cs.length) return null;
    const c = cs.sort((a, b) => b.width * b.height - a.width * a.height)[0];
    try { return c.toDataURL("image/jpeg", 0.9); } catch (e) { return null; }
  }

  let shotView = null;
  bt.onclick = () => requestAnimationFrame(() => {
    try { shotView = window.__PIDIO_VIEW ? window.__PIDIO_VIEW.get() : null; } catch (e) { shotView = null; }
    const url = grab();
    if (!url) { alert("화면을 캡처하지 못했습니다 (3D 화면을 찾지 못함)."); return; }
    const img = new Image(); img.onload = () => open(img); img.src = url;
  });

  function open(img) {
    const W = img.naturalWidth, Hh = img.naturalHeight;
    const cv = H("canvas", { width: W, height: Hh }), g = cv.getContext("2d");
    const marks = []; let mode = "circle", cur = null;
    const draw = () => {
      g.drawImage(img, 0, 0);
      g.lineWidth = Math.max(3, W / 300); g.strokeStyle = "#ff2d2d"; g.fillStyle = "#ff2d2d"; g.lineCap = "round"; g.lineJoin = "round";
      for (const m of cur ? [...marks, cur] : marks) {
        g.beginPath();
        if (m.k === "circle") { const cx = (m.a[0] + m.b[0]) / 2, cy = (m.a[1] + m.b[1]) / 2;
          g.ellipse(cx, cy, Math.abs(m.b[0] - m.a[0]) / 2 + 1, Math.abs(m.b[1] - m.a[1]) / 2 + 1, 0, 0, Math.PI * 2); g.stroke(); }
        else if (m.k === "arrow") { const [x0, y0] = m.a, [x1, y1] = m.b, an = Math.atan2(y1 - y0, x1 - x0), L = g.lineWidth * 5;
          g.moveTo(x0, y0); g.lineTo(x1, y1); g.stroke(); g.beginPath(); g.moveTo(x1, y1);
          g.lineTo(x1 - L * Math.cos(an - 0.45), y1 - L * Math.sin(an - 0.45)); g.lineTo(x1 - L * Math.cos(an + 0.45), y1 - L * Math.sin(an + 0.45)); g.closePath(); g.fill(); }
        else { m.pts.forEach(([x, y], i) => i ? g.lineTo(x, y) : g.moveTo(x, y)); g.stroke(); }
      }
    };
    draw();
    const xy = ev => { const r = cv.getBoundingClientRect(); return [(ev.clientX - r.left) * W / r.width, (ev.clientY - r.top) * Hh / r.height]; };
    cv.onpointerdown = ev => { cv.setPointerCapture(ev.pointerId); const p = xy(ev); cur = mode === "pen" ? { k: "pen", pts: [p] } : { k: mode, a: p, b: p }; };
    cv.onpointermove = ev => { if (!cur) return; const p = xy(ev); if (cur.k === "pen") cur.pts.push(p); else cur.b = p; draw(); };
    cv.onpointerup = () => { if (cur) { marks.push(cur); cur = null; draw(); } };

    const tool = (k, t) => { const b = H("button", { type: "button", textContent: t }); b.onclick = () => { mode = k; tb.querySelectorAll("button[data-k]").forEach(x => x.classList.toggle("on", x.dataset.k === k)); }; b.dataset.k = k; if (k === mode) b.classList.add("on"); return b; };
    const undo = H("button", { type: "button", textContent: "↶ 되돌리기" }); undo.onclick = () => { marks.pop(); draw(); };
    const tb = H("div", { className: "tools" }, [tool("circle", "◯ 동그라미"), tool("arrow", "➜ 화살표"), tool("pen", "✎ 펜"), undo]);

    const by = (() => { try { return localStorage.getItem("pidio_by") || ""; } catch (e) { return ""; } })();
    const side = H("div", { className: "side" });
    side.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center"><b style="font-size:16px">코멘트 남기기 ${CFG.round != null ? `<small style="opacity:.7">· ${CFG.round}판 3D</small>` : ""}</b>
        <button type="button" id="pc-x" title="닫기 (적은 게 있으면 저장)" style="font-size:18px;line-height:1;padding:4px 10px">✕</button></div>
      <div>무엇이 이상한가요? (한 줄이면 충분)</div>
      <textarea id="pc-t" rows="3" placeholder="예: 랙 교차부에서 트레이가 끊겨 보임 / 이 JB는 기둥 쪽으로"></textarea>
      <div>대상 <small style="opacity:.7">(마지막으로 클릭한 객체 번호, 비워도 됨)</small></div>
      <input type="text" id="pc-g" value="${lastId.replace(/"/g, "")}" placeholder="TR-10-005 / JB-10-DA-01 / 위치를 말로">
      <div>무엇을 고칠까요?</div>
      <label class="opt"><input type="radio" name="pc-k" value="PROMPT" checked> 그리는 방법 고치기<small>3D 모양·색·이음새 (다음 판 프롬프트에 규칙으로)</small></label>
      <label class="opt"><input type="radio" name="pc-k" value="BASE"> 배치·물량 고치기<small>JB 위치·경로·트레이 크기 (앱 STEP 6~9에서 고침)</small></label>
      <div>어디까지 적용?</div>
      <label class="opt"><input type="radio" name="pc-s" value="프로젝트" checked> 이번만<small>이 프로젝트에만</small></label>
      <label class="opt"><input type="radio" name="pc-s" value="공통"> 항상<small>다른 프로젝트에도 (공통 규칙 후보)</small></label>
      <div>이름</div><input type="text" id="pc-b" value="${by.replace(/"/g, "")}" placeholder="이름">
      <div style="display:flex;gap:6px;margin-top:4px"><button type="button" class="save" id="pc-ok">저장</button><button type="button" id="pc-no">버리기</button></div>
      <div class="msg" id="pc-m">그림 위를 끌어서 표시하세요. ✕나 Esc로 닫아도 적은 게 있으면 저장됩니다 (안 남기려면 '버리기').<br>저장 위치: 프로젝트 폴더 <b>review\\comments\\C-번호.jpg</b> (그림) + <b>prompt_rules.json</b> (내용) → 앱 STEP 10 '3D 구현 루프 → 코멘트'에 보임.</div>`;
    const ov = H("div", { id: "pcap" }, [H("div", { className: "pic" }, [tb, H("div", { className: "wrap" }, [cv])]), side]);
    ["keydown", "keyup", "keypress", "wheel"].forEach(t => ov.addEventListener(t, ev => { ev.stopPropagation(); if (t === "keydown" && ev.key === "Escape") closeX(); }, false));
    document.body.append(ov);
    const close = () => ov.remove();
    side.querySelector("#pc-no").onclick = () => { if (!side.querySelector("#pc-t").value.trim() && !marks.length || confirm("이 코멘트를 저장하지 않고 버릴까요?")) close(); };
    const closeX = () => side.querySelector("#pc-t").value.trim() ? save() : close();   // ✕ / Esc: save what was written
    side.querySelector("#pc-x").onclick = closeX;
    side.querySelector("#pc-t").focus();
    const save = async () => {
      const text = side.querySelector("#pc-t").value.trim(), m = side.querySelector("#pc-m");
      if (!text) { m.textContent = "무엇이 이상한지 한 줄 적어 주세요."; m.style.color = "#fca5a5"; return; }
      const name = side.querySelector("#pc-b").value.trim();
      try { localStorage.setItem("pidio_by", name); } catch (e) { /* private window */ }
      const body = { text, target: side.querySelector("#pc-g").value.trim(), kind: side.querySelector("input[name=pc-k]:checked").value,
        scope: side.querySelector("input[name=pc-s]:checked").value, by: name, round: CFG.round, file: CFG.file, marks: marks.length, view: shotView,
        image: cv.toDataURL("image/jpeg", 0.85) };
      m.textContent = "저장 중…"; m.style.color = "";
      try {
        const r = await fetch(CFG.api + "/loop/capture", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
        const j = await r.json(); if (!r.ok || j.error) throw new Error(j.error || r.status);
        count = j.count; paint(); close();
        const t = H("div", { textContent: `저장했습니다 · ${j.id}` }); Object.assign(t.style, { position: "fixed", right: "16px", bottom: "64px", zIndex: 2147483000, background: "#065f46", color: "#fff", padding: "8px 12px", borderRadius: "8px", font: "13px system-ui" });
        document.body.append(t); setTimeout(() => t.remove(), 2500);
      } catch (e) { m.textContent = "저장 실패: " + e.message + " (앱이 켜져 있어야 저장됩니다)"; m.style.color = "#fca5a5"; }
    };
    side.querySelector("#pc-ok").onclick = save;
  }
})();
