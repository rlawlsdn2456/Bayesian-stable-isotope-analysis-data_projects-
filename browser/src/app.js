/* Browser app: workbook -> checks -> plan -> MCMC in Web Workers -> results/report. */
(function () {
  "use strict";
  const D = window.DietMix, CH = window.DietCharts, DATA = window.DIETMIX_DATA;
  const esc = CH.esc;
  const $ = (s) => document.querySelector(s);
  const f = (v, n = 3) => (typeof v === "number" ? (Number.isFinite(v) ? v.toFixed(n) : "–") : esc(v ?? ""));
  const curves = { intcal20: D.parseCurve(DATA.curves.intcal20), marine20: D.parseCurve(DATA.curves.marine20) };
  const state = { wb: null, fileName: "", isExample: false, results: [], comparisons: [], polygon: null, running: false, cancel: false, runInfo: null };

  // ------------------------------------------------------------ helpers
  function table(rows, opts = {}) {
    if (!rows || !rows.length) return `<p class="muted">표시할 값이 없습니다.</p>`;
    const cols = opts.cols || Object.keys(rows[0]);
    const nd = opts.nd ?? 3;
    return `<div class="tw"><table><thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>${rows.map((r) =>
      `<tr>${cols.map((c) => { const v = r[c]; const isN = typeof v === "number"; return `<td class="${isN ? "num" : ""}">${isN ? (Number.isInteger(v) ? String(v) : f(v, nd)) : esc(v ?? "")}</td>`; }).join("")}</tr>`).join("")}</tbody></table></div>`;
  }
  function figure(svg, caption) { return svg ? `<figure><div class="plate">${svg}</div>${caption ? `<figcaption>${esc(caption)}</figcaption>` : ""}</figure>` : ""; }
  const consumers = (wb) => wb.samples.filter((r) => r._role === "consumer" && r._use);
  function toast(msg, kind = "") { const t = $("#toast"); t.textContent = msg; t.className = "toast show " + kind; clearTimeout(toast._t); toast._t = setTimeout(() => (t.className = "toast"), 4200); }

  async function saveFile(filename, data, mime) {
    try {
      if (window.claude && typeof window.claude.use === "function") {
        const dl = await window.claude.use("downloads");
        if (dl) {
          try { await dl.save({ filename, data }); toast(`${filename} 저장을 요청했습니다.`); return; }
          catch (e) { if (e && e.code === "declined") { toast("저장을 취소했습니다."); return; } }
        }
      }
    } catch (e) { /* fall through to a normal browser download */ }
    const blob = data instanceof Blob ? data : new Blob([data], { type: mime || "application/octet-stream" });
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = filename;
    document.body.appendChild(a); a.click(); setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 2000);
  }

  // --------------------------------------------------------- loading
  function parseCsv(text) {
    const rows = []; let row = [], cell = "", q = false;
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      if (q) { if (ch === '"') { if (text[i + 1] === '"') { cell += '"'; i++; } else q = false; } else cell += ch; }
      else if (ch === '"') q = true; else if (ch === "," || ch === "\t") { row.push(cell); cell = ""; }
      else if (ch === "\n" || ch === "\r") { if (ch === "\r" && text[i + 1] === "\n") i++; row.push(cell); rows.push(row); row = []; cell = ""; }
      else cell += ch;
    }
    if (cell || row.length) { row.push(cell); rows.push(row); }
    const head = rows.shift() || [];
    return rows.filter((r) => r.some((v) => v.trim())).map((r) => Object.fromEntries(head.map((h, i) => [h, r[i] ?? ""])));
  }
  async function readFile(file) {
    const name = file.name;
    if (/\.(csv|tsv|txt)$/i.test(name)) return { "시료": parseCsv(await file.text()) };
    if (!window.XLSX) throw new Error("엑셀을 읽는 SheetJS를 불러오지 못했습니다(인터넷 연결 필요). CSV로 저장해 올리거나 연결 후 다시 시도하세요.");
    const wbx = window.XLSX.read(await file.arrayBuffer(), { type: "array" });
    const out = {}; for (const n of wbx.SheetNames) out[n] = window.XLSX.utils.sheet_to_json(wbx.Sheets[n], { defval: "", raw: true });
    return out;
  }
  function loadSheets(sheets, fileName, isExample, keep) {
    try {
      const wb = D.loadWorkbook(JSON.parse(JSON.stringify(sheets)), curves, fileName);
      if (keep) { // re-applied after source edits: keep the user's plan choices
        for (const p of (state.customPlans || []).slice().reverse()) if (!wb.plans.some((q) => q.name === p.name)) wb.plans.unshift(p);
        for (const p of wb.plans) if ((state.offPlans || new Set()).has(p.name)) p._off = true;
      } else { state.customPlans = []; state.offPlans = new Set(); }
      Object.assign(state, { wb, sheets, fileName, isExample, results: [], comparisons: [] });
      state.polygon = D.mixingPolygon(wb);
      state.mapExt = null; state.mapLayer = null; renderCheck(); renderPlan(); renderResults(); renderMap();
      $("#source-name").innerHTML = isExample ? `<span class="chip warn">예제(모의자료)</span> ${esc(fileName)}` : `<span class="chip">내 자료</span> ${esc(fileName)}`;
      if (!isExample && !keep) toast(`${fileName}: 소비자 ${consumers(wb).length}명, 식이원 ${Object.keys(wb.sources).length}개를 읽었습니다.`);
      return true;
    } catch (e) { toast(e.message, "err"); if (!keep) $("#check-body").innerHTML = `<div class="note err">${esc(e.message)}</div>`; return false; }
  }

  // --------------------------------------------------------- source editor
  const SHEET_NAMES = { groups: ["식이원분류", "식이원묶기", "sourcegroups", "sourcemap", "sourcegrouping"], summary: ["식이원요약", "sources", "sourcesummary", "식이원"], tdf: ["tdf", "분별값", "영양단계분별", "discrimination"] };
  const nrm = (h) => String(h).trim().toLowerCase().replace(/δ/g, "d").replace(/‰/g, "").replace(/[\s_\-()[\]]/g, "");
  function sheetKey(sheets, names, create) {
    const want = names.map(nrm); const k = Object.keys(sheets).find((n) => want.includes(nrm(n)));
    if (k) return k; if (create) { sheets[create] = []; return create; } return null;
  }
  const SUMMARY_KEYS = (t) => { const iso = t.slice(1).toLowerCase(); return [`meand${iso}`, `d${iso}mean`, `평균d${iso}`, `d${iso}평균`, `sdd${iso}`, `d${iso}sd`, `표준편차d${iso}`, `d${iso}표준편차`]; };
  function summaryRow(orig, s, tracers) {
    const row = {};
    const drop = new Set(["식이원", "source", "sources", "name", "이름", "n", "시료수", "개수", "유형", "kind", "식이원유형", "type"].concat(...tracers.map(SUMMARY_KEYS)));
    row["식이원"] = s.name; row["유형"] = s.kind === "plant" ? "식물" : "동물"; row.n = s.n;
    for (const t of tracers) { row[`Mean_${t}`] = s.mean[t]; row[`SD_${t}`] = s.sd[t]; }
    for (const [k, v] of Object.entries(orig || {})) if (!drop.has(nrm(k)) && !(k in row)) row[k] = v;
    return row;
  }
  function renderSourceEditor() {
    const wb = state.wb; const tr = wb.tracers; const el = $("#src-editor"); if (!el) return;
    const memberOf = {}; for (const [g, m] of Object.entries(wb.sourceMembers)) for (const x of m) memberOf[x] = g;
    const rows = Object.values(wb.rawSources).map((s, i) => {
      const summary = s.origin === "요약값"; const used = s.name in memberOf;
      const val = (t, k) => summary ? `<input class="sx" data-i="${i}" data-f="${k}_${t}" type="number" step="any" value="${s[k][t]}" aria-label="${esc(s.name)} ${k} ${t}">` : f(s[k][t], 2);
      return `<tr data-name="${esc(s.name)}" data-summary="${summary ? 1 : 0}">
        <td><input type="checkbox" class="s-use" ${used ? "checked" : ""} aria-label="${esc(s.name)} 사용"></td>
        <td><b>${esc(s.name)}</b></td><td class="small">${esc(s.origin)}</td>
        <td>${summary ? `<input class="sx" data-i="${i}" data-f="n" type="number" min="2" step="1" value="${s.n}" style="width:64px">` : s.n}</td>
        ${tr.map((t) => `<td>${val(t, "mean")}</td><td>${val(t, "sd")}</td>`).join("")}
        <td><input class="s-grp" value="${esc(memberOf[s.name] || s.name)}" style="width:120px" aria-label="${esc(s.name)} 분류"></td>
        <td><select class="s-kind" aria-label="${esc(s.name)} 유형"><option value="">자동(${s.kind === "plant" ? "식물" : "동물"})</option><option value="식물">식물</option><option value="동물">동물</option></select></td>
        <td>${summary ? `<button class="btn tiny s-del" type="button">삭제</button>` : ""}</td></tr>`;
    }).join("");
    const tdfRows = Object.values(wb.sources).map((s) => `<tr data-name="${esc(s.name)}"><td><b>${esc(s.name)}</b></td><td class="small">${esc((wb.sourceMembers[s.name] || [s.name]).join(" + "))}</td>
      ${tr.map((t) => `<td><input class="t-in" data-t="${t}" data-k="0" type="number" step="any" value="${+wb.tdf[s.name][t][0].toFixed(3)}" data-orig="${+wb.tdf[s.name][t][0].toFixed(3)}" style="width:72px"></td><td><input class="t-in" data-t="${t}" data-k="1" type="number" step="any" min="0" value="${+wb.tdf[s.name][t][1].toFixed(3)}" data-orig="${+wb.tdf[s.name][t][1].toFixed(3)}" style="width:72px"></td>`).join("")}
      <td class="small">${esc(wb.tdfOrigin[s.name])}</td></tr>`).join("");
    el.innerHTML = `<details class="model" id="src-edit-box" ${state.editorOpen ? "open" : ""}><summary><span class="mname">식이원 편집</span> <span class="chip acc">추가 · 제외 · 묶기 · TDF</span></summary>
      <p class="small">체크를 풀면 분석에서 빠집니다. <b>분류</b>에 같은 이름을 적은 식이원은 하나로 묶여 평균·SD가 합친 표본 기준으로 다시 계산됩니다(예: 잉어·붕어 → 담수어). 문헌값 식이원은 아래에서 추가하고 값을 고칠 수 있습니다. 바꾼 내용은 <b>적용</b>을 눌러야 반영되며, 적용하면 기존 분석 결과는 지워집니다.</p>
      <div class="tw"><table><thead><tr><th>사용</th><th>식이원</th><th>출처</th><th>n</th>${tr.map((t) => `<th>${t} 평균</th><th>${t} SD</th>`).join("")}<th>분류(묶을 이름)</th><th>유형</th><th></th></tr></thead><tbody id="s-rows">${rows}</tbody></table></div>
      <h4>문헌값 식이원 추가</h4>
      <form id="s-add" class="form">
        <label>이름<input id="sa-name" required placeholder="예: 담수어, 해양포유류"></label>
        <label>유형<select id="sa-kind"><option value="동물">동물</option><option value="식물">식물</option></select></label>
        <label>n<input id="sa-n" type="number" min="2" step="1" required value="5"></label>
        ${tr.map((t) => `<label>${t} 평균<input id="sa-m-${t}" type="number" step="any" required></label><label>${t} SD<input id="sa-s-${t}" type="number" step="any" min="0" required></label>`).join("")}
        <label class="wide">출처 <span class="muted">(선택)</span><input id="sa-ref" placeholder="예: 저자 연도, 유적명"></label>
        <button class="btn" type="submit">식이원 추가</button>
      </form>
      <h4>TDF (분석에 쓰이는 식이원별)</h4>
      <div class="tw"><table><thead><tr><th>식이원</th><th>구성</th>${tr.map((t) => `<th>Δ${t}</th><th>SD</th>`).join("")}<th>현재 출처</th></tr></thead><tbody id="t-rows">${tdfRows}</tbody></table></div>
      <div class="runbar"><button class="btn primary" id="s-apply" type="button">적용</button><button class="btn" id="s-save" type="button">편집한 입력 엑셀 저장 (.xlsx)</button>
      <span class="small muted">저장한 엑셀은 Python 명령과 Claude 스킬에서도 같은 식이원 설정으로 읽힙니다.</span></div></details>`;
    const box = $("#src-edit-box"); box.addEventListener("toggle", () => { state.editorOpen = box.open; });
    el.querySelectorAll(".s-del").forEach((b) => b.addEventListener("click", () => { const tr_ = b.closest("tr"); tr_.dataset.deleted = "1"; tr_.style.opacity = 0.4; b.disabled = true; toast(`'${tr_.dataset.name}'을(를) 삭제 대기 중입니다. 적용을 누르면 반영됩니다.`); }));
    $("#s-add").addEventListener("submit", (e) => {
      e.preventDefault();
      const name = $("#sa-name").value.trim(); if (!name) return;
      if (wb.rawSources[name]) { toast(`'${name}'은(는) 이미 있는 식이원입니다. 표에서 값을 고치세요.`, "err"); return; }
      const sheets = JSON.parse(JSON.stringify(state.sheets));
      const k = sheetKey(sheets, SHEET_NAMES.summary, "식이원요약");
      const row = { "식이원": name, "유형": $("#sa-kind").value, n: +$("#sa-n").value };
      for (const t of tr) { row[`Mean_${t}`] = +$(`#sa-m-${t}`).value; row[`SD_${t}`] = +$(`#sa-s-${t}`).value; }
      if ($("#sa-ref").value.trim()) row["출처"] = $("#sa-ref").value.trim();
      sheets[k] = (sheets[k] || []).map((r) => summaryRow(r, parseSummaryRow(r, tr), tr)).concat([summaryRow(row, parseSummaryRow(row, tr), tr)]);
      state.editorOpen = true;
      if (applySheets(sheets)) toast(`식이원 '${name}'을(를) 추가했습니다.`);
    });
    $("#s-apply").addEventListener("click", () => { const sh = collectEdits(); if (sh && applySheets(sh)) toast("식이원 설정을 적용했습니다."); });
    $("#s-save").addEventListener("click", async () => { try { const sh = collectEdits() || state.sheets; await saveFile(`${base()}_edited.xlsx`, sheetsToXlsx(sh)); } catch (e) { toast(e.message, "err"); } });
  }
  function parseSummaryRow(r, tracers) { // one 식이원요약 row -> {name, kind, n, mean, sd}
    const get = (keys) => { for (const [k, v] of Object.entries(r)) if (keys.includes(nrm(k))) return v; return ""; };
    const s = { name: String(get(["식이원", "source", "sources", "name", "이름"]) || Object.values(r)[0] || "").trim(), n: Number(get(["n", "시료수", "개수"])), mean: {}, sd: {} };
    const kind = String(get(["유형", "kind", "식이원유형", "type"])).toLowerCase();
    s.kind = ["식물", "plant", "곡물", "c3", "c4"].some((w) => kind.includes(w)) ? "plant" : "animal";
    for (const t of tracers) { const ks = SUMMARY_KEYS(t); s.mean[t] = Number(get(ks.slice(0, 4))); s.sd[t] = Number(get(ks.slice(4))); }
    return s;
  }
  function collectEdits() {
    const wb = state.wb; const tr = wb.tracers; const sheets = JSON.parse(JSON.stringify(state.sheets));
    // 식이원분류
    const grows = [];
    let bad = null;
    $("#s-rows").querySelectorAll("tr").forEach((row) => {
      if (row.dataset.deleted) return;
      const g = row.querySelector(".s-grp").value.trim() || row.dataset.name;
      if (!g) bad = row.dataset.name;
      grows.push({ "식이원": row.dataset.name, "분류": g, "사용": row.querySelector(".s-use").checked ? "예" : "아니오", "유형": row.querySelector(".s-kind").value });
    });
    if (bad) { toast("분류 이름이 비어 있습니다.", "err"); return null; }
    const gk = sheetKey(sheets, SHEET_NAMES.groups, "식이원분류"); sheets[gk] = grows;
    // 식이원요약: edited values and deletions
    const sk = sheetKey(sheets, SHEET_NAMES.summary, null);
    if (sk) {
      const deleted = new Set([...$("#s-rows").querySelectorAll("tr[data-deleted]")].map((r) => r.dataset.name));
      const edits = {};
      $("#s-rows").querySelectorAll("tr[data-summary='1']").forEach((row) => {
        const e = {}; row.querySelectorAll(".sx").forEach((inp) => { e[inp.dataset.f] = Number(inp.value); }); edits[row.dataset.name] = e;
      });
      sheets[sk] = sheets[sk].filter((r) => !deleted.has(parseSummaryRow(r, tr).name)).map((r) => {
        const s = parseSummaryRow(r, tr); const e = edits[s.name];
        if (e) { if (Number.isFinite(e.n)) s.n = e.n; for (const t of tr) { if (Number.isFinite(e[`mean_${t}`])) s.mean[t] = e[`mean_${t}`]; if (Number.isFinite(e[`sd_${t}`])) s.sd[t] = e[`sd_${t}`]; } }
        return summaryRow(r, s, tr);
      });
      sheets[gk] = sheets[gk].filter((g) => !deleted.has(g["식이원"]));
    }
    // TDF: write rows only for sources whose values were changed
    const changed = [];
    $("#t-rows").querySelectorAll("tr").forEach((row) => {
      const ins = [...row.querySelectorAll(".t-in")];
      if (ins.some((i) => Number(i.value) !== Number(i.dataset.orig))) changed.push({ name: row.dataset.name, vals: ins });
    });
    if (changed.length) {
      const tk = sheetKey(sheets, SHEET_NAMES.tdf, "TDF");
      const names = new Set(changed.map((c) => c.name));
      const keep = (sheets[tk] || []).filter((r) => !names.has(String(Object.values(r)[0] ?? "").trim()));
      const add = changed.map((c) => { const r = { "식이원": c.name }; for (const t of tr) { const m = c.vals.find((i) => i.dataset.t === t && i.dataset.k === "0"), s_ = c.vals.find((i) => i.dataset.t === t && i.dataset.k === "1"); r[`Mean_${t}`] = Number(m.value); r[`SD_${t}`] = Number(s_.value); } r["근거"] = "브라우저에서 수정"; return r; });
      // Put the canonical columns first so every row is read with the same headers.
      sheets[tk] = add.concat(keep.map((r) => { const o = { "식이원": String(Object.values(r)[0] ?? "").trim() }; for (const t of tr) { const iso = t.slice(1).toLowerCase(); for (const [k, v] of Object.entries(r)) { if ([`meand${iso}`, `d${iso}mean`, `평균d${iso}`, `δd${iso}`, `deltad${iso}`, `d${iso}`].includes(nrm(k))) o[`Mean_${t}`] = v; if ([`sdd${iso}`, `d${iso}sd`, `표준편차d${iso}`].includes(nrm(k))) o[`SD_${t}`] = v; } } const first = Object.keys(r)[0]; for (const [k, v] of Object.entries(r)) if (k !== first && !(k in o) && !tr.some((t) => { const iso = t.slice(1).toLowerCase(); return [`meand${iso}`, `d${iso}mean`, `평균d${iso}`, `δd${iso}`, `deltad${iso}`, `d${iso}`, `sdd${iso}`, `d${iso}sd`, `표준편차d${iso}`].includes(nrm(k)); })) o[k] = v; return o; }));
    }
    return sheets;
  }
  function applySheets(sheets) {
    state.offPlans = new Set(state.wb.plans.filter((p) => p._off).map((p) => p.name));
    return loadSheets(sheets, state.fileName, state.isExample, true);
  }
  function sheetsToXlsx(sheets) {
    const X = window.XLSX; if (!X) throw new Error("엑셀 저장에는 SheetJS가 필요합니다(인터넷 연결).");
    const out = X.utils.book_new();
    for (const [n, rows] of Object.entries(sheets)) {
      const ws = rows.length ? X.utils.json_to_sheet(rows) : X.utils.aoa_to_sheet((DATA.template[n] || [[]]).slice(0, 1));
      X.utils.book_append_sheet(out, ws, n.slice(0, 31));
    }
    return new Blob([X.write(out, { type: "array", bookType: "xlsx", compression: true })]);
  }

  // --------------------------------------------------------- step 2: check
  function renderCheck() {
    const wb = state.wb; const cons = consumers(wb);
    const errs = wb.issues.filter((i) => i.level === "error"), warns = wb.issues.filter((i) => i.level === "warning"), infos = wb.issues.filter((i) => i.level === "info");
    const outside = state.polygon ? state.polygon.filter((r) => r["판정"] === "밖(재검토)").length : 0;
    let h = `<div class="tiles">
      <div class="tile"><div class="v">${cons.length}</div><div class="l">분석 소비자<br><span>품질관리 통과</span></div></div>
      <div class="tile"><div class="v">${Object.keys(wb.sources).length}</div><div class="l">식이원<br><span>${wb.tracers.map(CH.isoLabel).join(" · ")}</span></div></div>
      <div class="tile"><div class="v">${Object.keys(wb.cal).length}</div><div class="l">보정한 ¹⁴C 연대<br><span>IntCal20</span></div></div>
      <div class="tile ${errs.length ? "bad" : warns.length ? "warn" : "good"}"><div class="v">${errs.length + warns.length}</div><div class="l">확인할 항목<br><span>오류 ${errs.length} · 경고 ${warns.length}</span></div></div>
    </div>`;
    h += errs.map((i) => `<div class="note err"><b>오류</b> ${esc(i.sample_id ? i.sample_id + ": " : "")}${esc(i.message)}</div>`).join("");
    h += warns.map((i) => `<div class="note"><b>경고</b> ${esc(i.sample_id ? i.sample_id + ": " : "")}${esc(i.message)}</div>`).join("");
    if (infos.length) h += `<details><summary>참고 메시지 ${infos.length}건</summary><ul class="small">${infos.map((i) => `<li>${esc(i.sample_id ? i.sample_id + ": " : "")}${esc(i.message)}</li>`).join("")}</ul></details>`;
    const colorBy = ["region", "sample_type", "period", "date_bin", "sex"].find((k) => cons.some((r) => r[k]));
    h += `<div class="grid2"><div>${figure(CH.isospace(wb, cons, colorBy), "사각형: 식이원 평균 + TDF, 막대: ±1 SD(식이원·TDF 합성). 소비자가 식이원 다각형 안에 있어야 혼합모형이 성립합니다.")}
      ${state.polygon ? `<p class="small">혼합다각형 모의실험 1,500회(Smith et al. 2013): 다각형 안에 든 비율이 5% 미만인 소비자 <b>${outside}명</b>${outside ? " — 식이원 누락이나 TDF를 다시 검토하세요." : "."}</p>` : ""}</div>
      <div><h4>식이원과 TDF</h4>${table(Object.values(wb.sources).map((s) => {
        const r = { "식이원": s.name, "유형": s.kind === "plant" ? "식물" : "동물", n: s.n };
        for (const t of wb.tracers) { r[`${t} 평균±SD`] = `${s.mean[t].toFixed(2)} ± ${s.sd[t].toFixed(2)}`; r[`TDF ${t}`] = `${wb.tdf[s.name][t][0] >= 0 ? "+" : ""}${wb.tdf[s.name][t][0].toFixed(2)} ± ${wb.tdf[s.name][t][1].toFixed(2)}`; }
        r["TDF 출처"] = wb.tdfOrigin[s.name];
        if (Object.entries(wb.sourceMembers).some(([k, m]) => m.length !== 1 || m[0] !== k)) r["구성"] = (wb.sourceMembers[s.name] || [s.name]).join(" + ");
        return r; }), { nd: 0 })}
</div></div><div id="src-editor"></div><details><summary>소비자 동위원소 기술통계</summary>${table(descriptives(wb), { nd: 2 })}</details>`;
    if (Object.keys(wb.cal).length) {
      h += `<details><summary>방사성탄소연대 보정 결과 ${Object.keys(wb.cal).length}건</summary>${figure(CH.dateRidges(wb.cal), "")}${table(dateRows(wb), { nd: 2 })}</details>`;
    }
    if (state.polygon) h += `<details><summary>소비자별 혼합다각형 결과</summary>${table(state.polygon)}</details>`;
    $("#check-body").innerHTML = h;
    renderSourceEditor();
  }
  function descriptives(wb) {
    const cons = consumers(wb); const rows = [];
    for (const k of ["sample_type", "region", "sex", "age_class", "pathology", "period", "date_bin", "taxon", "burial"]) {
      if (!cons.some((r) => r[k])) continue;
      const g = {}; for (const r of cons) (g[r[k] || "(미기재)"] = g[r[k] || "(미기재)"] || []).push(r);
      for (const lev of Object.keys(g).sort(D.cmpStr)) {
        const row = { "구분": D.label(k), "수준": lev, n: g[lev].length };
        for (const t of wb.tracers) { const v = g[lev].map((r) => r[t]); row[`${t} 평균`] = D.mean(v); row[`${t} SD`] = v.length > 1 ? D.sd(v) : NaN; }
        rows.push(row);
      }
    }
    return rows;
  }
  function dateRows(wb) {
    return Object.values(wb.cal).sort((a, b) => b.median - a.median).map((c) => {
      const r = wb.samples.find((x) => x.sample_id === c.sample_id) || {};
      return { "시료ID": c.sample_id, "측정번호": r.lab_code || "", "14C BP": `${c.age} ± ${c.error}`, "보정 중앙값": D.bpToCal(c.median), "95.4% 범위": D.formatRanges(c.hpd95),
        "68.3% 범위": D.formatRanges(c.hpd68), "연대구간": r.date_bin || "", "구간 확률": Number.isFinite(r.date_bin_prob) ? r.date_bin_prob : "", "비고": c.note };
    });
  }

  // --------------------------------------------------------- step 3: plan
  const colKeys = () => {
    const wb = state.wb; const cons = consumers(wb);
    const cat = ["region", "sex", "age_class", "pathology", "period", "date_bin", "taxon", "burial", "site", "context"].concat(wb.extra.filter((c) => !/^__EMPTY/.test(c)))
      .filter((k, i, a) => a.indexOf(k) === i && cons.some((r) => String(r[k] ?? "").trim() && !Number.isFinite(Number(r[k]))));
    const cont = ["cal_bp", "date_ce", "age_years", "stature"].filter((k) => cons.filter((r) => Number.isFinite(r[k])).length >= 3);
    return { cat, cont };
  };
  function planDesc(p) {
    const parts = p.factors.map(([k, r]) => `${D.label(k)}(${r ? "무작위" : "고정"})`); if (p.continuous) parts.push(`연속: ${D.label(p.continuous)}`);
    return parts.join(" + ") || "요인 없음";
  }
  function renderPlan() {
    const wb = state.wb; const { cat, cont } = colKeys();
    const groups = [...new Set(consumers(wb).map((r) => r.sample_type || ""))];
    const rows = wb.plans.map((p, i) => `<tr><td><input type="checkbox" id="plan-${i}" data-i="${i}" ${p._off ? "" : "checked"}></td>
      <td><label for="plan-${i}"><b>${esc(p.name)}</b></label>${p.auto ? ' <span class="chip">자동</span>' : ' <span class="chip acc">분석설정</span>'}</td>
      <td>${esc(Object.entries(p.filter || {}).map(([k, v]) => `${D.label(k)}=${v.join("|")}`).join("; ") || "전체 소비자")}</td>
      <td>${esc(planDesc(p))}</td><td>${esc(p.combine ? Object.entries(p.combine).map(([k, v]) => `${k}=${v.join("+")}`).join("; ") : "")}</td></tr>`).join("");
    const opt = (list, lab = D.label) => `<option value="">(없음)</option>` + list.map((k) => `<option value="${esc(k)}">${esc(lab(k))}</option>`).join("");
    $("#plan-body").innerHTML = `
      <div class="tw"><table class="plans"><thead><tr><th></th><th>분석</th><th>대상 소비자</th><th>모형 구조</th><th>식이원 결합</th></tr></thead><tbody>${rows}</tbody></table></div>
      <details class="add"><summary>분석 직접 추가</summary>
        <form id="add-form" class="form">
          <label>분석명<input id="a-name" required placeholder="예: 인골 성별×병리"></label>
          <label>대상 소비자<select id="a-group">${groups.map((g) => `<option value="${esc(g)}">${esc(g || "전체")}</option>`).join("")}</select></label>
          <label>추가 조건 <span class="muted">(선택)</span><input id="a-filter" placeholder="예: 지역=만주; 성별=남|여"></label>
          <label>요인 1<select id="a-f1">${opt(cat)}</select></label>
          <label>요인 1 유형<select id="a-f1t"><option value="0">고정효과</option><option value="1">무작위효과</option></select></label>
          <label>요인 2<select id="a-f2">${opt(cat)}</select></label>
          <label>요인 2 유형<select id="a-f2t"><option value="0">고정효과</option><option value="1">무작위효과</option></select></label>
          <label>연속변수<select id="a-cont">${opt(cont)}</select></label>
          <label class="chk"><span><input type="checkbox" id="a-ind"> 개체별 식단 추정</span><span class="muted small">개체 무작위효과(Jia et al. 2026 방식). 요인 2 자리를 씁니다.</span></label>
          <label class="wide">식이원 결합 <span class="muted">(선택)</span><input id="a-comb" placeholder="예: 식물성=C3식물+C4식물; 동물성=육상동물+어패류"></label>
          <button type="submit" class="btn">목록에 추가</button>
        </form></details>
      <div class="runbar">
        <label>실행길이<select id="run-len">${["test", "very short", "short", "normal", "long"].map((k) => `<option value="${k}" ${k === (D.RUN_PRESETS[wb.settings.run] ? wb.settings.run : "short") ? "selected" : ""}>${k} (${D.RUN_PRESETS[k][0].toLocaleString()}회)</option>`).join("")}</select></label>
        <label>seed<input id="run-seed" type="number" value="${wb.settings.seed}" min="1" step="1"></label>
        <button id="run-btn" class="btn primary">선택한 분석 실행</button>
        <button id="stop-btn" class="btn" hidden>중지</button>
        <span class="muted small">MixSIAR 실행길이와 같은 반복 수. 탐색은 very short, 논문용은 normal 이상을 권장합니다.</span>
      </div>
      <div id="progress" hidden><div class="bar"><i id="bar-fill"></i></div><div id="prog-text" class="small"></div></div>`;
    $("#plan-body").querySelectorAll("input[type=checkbox]").forEach((c) => c.addEventListener("change", () => { wb.plans[+c.dataset.i]._off = !c.checked; }));
    $("#add-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const factors = []; if ($("#a-f1").value) factors.push([$("#a-f1").value, $("#a-f1t").value === "1"]); if ($("#a-f2").value && $("#a-f2").value !== $("#a-f1").value) factors.push([$("#a-f2").value, $("#a-f2t").value === "1"]);
      let combine = null; const ct = $("#a-comb").value.trim();
      if (ct) { combine = {}; for (const part of ct.split(";")) if (part.includes("=")) { const i = part.indexOf("="); combine[part.slice(0, i).trim()] = part.slice(i + 1).split(/[+,|]/).map((x) => x.trim()).filter(Boolean); } }
      if ($("#a-ind").checked) { factors.splice(1); factors.push(["sample_id", true]); }
      const g = $("#a-group").value;
      let filter; try { filter = Object.assign(g ? { sample_type: [g] } : {}, D.parseFilter($("#a-filter").value)); D.selectConsumers(state.wb, filter); } catch (err) { toast(err.message, "err"); return; }
      const np = { name: $("#a-name").value.trim(), filter, sources: null, tracers: null, factors, nested: false, continuous: $("#a-cont").value || null, error: null, alpha: null, combine, auto: false };
      wb.plans.unshift(np); (state.customPlans = state.customPlans || []).push(np);
      renderPlan(); toast("분석을 목록 맨 위에 추가했습니다.");
    });
    $("#run-btn").addEventListener("click", runSelected);
    $("#stop-btn").addEventListener("click", () => { state.cancel = true; });
  }

  const MAX_CONTRAST_LEVELS = 12, MAX_LEVEL_DRAWS = 30; // pairwise contrasts / kept level draws only for this many levels
  const INFO_KEYS = ["region", "site", "sample_type", "taxon", "period", "sex", "age_class", "date_ce", "cal_bp"];
  function samplerDesc(r) {
    if (r.sampler !== "nuts") return `MCMC ${r.run.chains}×${r.run.chainLength.toLocaleString()} (번인 ${r.run.burn.toLocaleString()}, 솎음 ${r.run.thin})`;
    const ns = D.nutsSettings(r.run.chainLength, r.run.burn, r.run.thin);
    return `NUTS ${r.run.chains}체인 × (적응 ${ns.warm.toLocaleString()} + 표본 ${ns.keep.toLocaleString()}) · 발산 ${r.divergent}회 · 평균 트리 깊이 ${r.treedepth.toFixed(1)}/${ns.depth}`;
  }
  const fmtCE = (v) => (v < 0 ? `BCE ${Math.round(-v)}` : `CE ${Math.round(v)}`);

  // --------------------------------------------------------- running
  let workerURL = null;
  function getWorkerURL() {
    if (workerURL) return workerURL;
    const src = document.getElementById("engine-src").textContent;
    const glue = "\nself.onmessage=function(e){var d=e.data;var r=self.DietMix.runChain(d.spec,d.run,d.seed,function(p){self.postMessage({type:'progress',p:p});});self.postMessage({type:'done',r:r},[r.draws.buffer]);};";
    workerURL = URL.createObjectURL(new Blob([src, glue], { type: "text/javascript" }));
    return workerURL;
  }
  function runChains(spec, run, seed, onProg) {
    const C = run.chains; const prog = new Array(C).fill(0);
    let useWorkers = typeof Worker !== "undefined";
    const one = (c) => new Promise((resolve, reject) => {
      if (useWorkers) {
        try {
          const w = new Worker(getWorkerURL());
          const iv = setInterval(() => { if (state.cancel) { w.terminate(); clearInterval(iv); reject(new Error("중지했습니다.")); } }, 200);
          w.onmessage = (e) => { if (e.data.type === "progress") { prog[c] = e.data.p; onProg(prog.reduce((a, b) => a + b, 0) / C); } else { clearInterval(iv); w.terminate(); resolve(e.data.r); } };
          w.onerror = (e) => { clearInterval(iv); w.terminate(); reject(new Error(e.message || "worker error")); };
          w.postMessage({ spec, run, seed: seed * 1000 + c + 1 });
          return;
        } catch (e) { useWorkers = false; }
      }
      setTimeout(() => { try { resolve(D.runChain(spec, run, seed * 1000 + c + 1)); } catch (e) { reject(e); } }, 10);
    });
    return Promise.all(Array.from({ length: C }, (_, c) => one(c)));
  }
  const subsetKey = (spec) => spec.ids.slice().sort().join("|") + "#" + spec.tracers.join(",") + "#" + spec.sources.join(",");

  async function analyse(plan, run, seed, onProg) {
    const res = { plan, error: "", tables: {}, charts: {}, notes: [] };
    const t0 = performance.now();
    let built; try { built = D.buildSpec(state.wb, plan); } catch (e) { res.error = e.message; return res; }
    const spec = built.spec; res.spec = spec; res.excluded = built.excluded; res.ids = spec.ids; res.subset = subsetKey(spec);
    const chains = await runChains(spec, run, seed, onProg);
    const P = D.posterior(spec, chains); const src = spec.sources; const C = P.C, S = P.S;
    const g = P.global();
    const glabel = !spec.factors.length && !spec.continuous ? "전체" : spec.continuous && !spec.factors.length ? `${spec.continuous.name} 평균값에서` : spec.factors.some((x) => !x.random) ? "기준수준" : "전체(무작위효과 평균)";
    res.global = g; res.glabel = glabel;
    res.tables.global = D.summaryRows({ [glabel]: g }, src, "수준");
    const diag = {}; src.forEach((s, k) => { diag[`p.global[${s}]`] = D.col(g, k); });
    res.levels = []; res.levelMed = [];
    spec.factors.forEach((fac, fi) => {
      const L = fac.labels.length;
      if (fac.key === "sample_id") { res.levels.push(null); res.levelMed.push(null); } // the individual table below holds these
      else if (L <= MAX_LEVEL_DRAWS) {
        const lv = P.level(fi); res.levels.push(lv);
        res.levelMed.push(Object.fromEntries(Object.entries(lv).map(([lab, d]) => [lab, src.map((_, k) => D.quantile(D.col(d, k).sort(), 0.5))])));
        res.tables["levels" + fi] = D.summaryRows(lv, src, fac.name);
        if (L <= MAX_CONTRAST_LEVELS) {
          res.tables["contrasts" + fi] = D.contrasts(lv, src);
          for (const [lab, d] of Object.entries(lv)) src.forEach((s, k) => { diag[`p.${fac.name}[${lab}, ${s}]`] = D.col(d, k); });
        }
      } else {
        const q = P.levelSummary(fi); res.levels.push(null);
        res.levelMed.push(Object.fromEntries(Object.entries(q).map(([lab, v]) => [lab, v.map((x) => x[1])])));
        res.tables["levels" + fi] = Object.entries(q).flatMap(([lab, v]) => src.map((s, k) => ({ [fac.name]: lab, "식이원": s, "2.5%": v[k][0], "50%": v[k][1], "97.5%": v[k][2] })));
      }
      if (fac.random) for (let j = 0; j < spec.sources.length - 1; j++) { const v = P.param("sig" + fi, j); diag[`${fac.name}.sig[ilr${j + 1}]`] = v.map((u) => 20 / (1 + Math.exp(-u))); }
      const cnt = {}; fac.index.forEach((i) => { cnt[fac.labels[i]] = (cnt[fac.labels[i]] || 0) + 1; });
      res.tables["counts" + fi] = Object.entries(cnt).map(([k, n]) => ({ [fac.name]: k, n }));
    });
    const combos = P.combos(); if (combos) { res.combos = combos; res.tables.combos = D.summaryRows(combos, src, "조합"); }
    if (spec.continuous) {
      const v = spec.continuous.values; const lo = Math.min(...v), hi = Math.max(...v); const med = D.quantile(Float64Array.from(v).sort(), 0.5);
      const isBp = plan.continuous === "cal_bp", isCE = plan.continuous === "date_ce"; res.isCE = isCE;
      const pts = isBp ? { "이른 시기": hi, "중간": med, "늦은 시기": lo } : isCE ? { "이른 시기": lo, "중간": med, "늦은 시기": hi } : { "최솟값": lo, "중앙값": med, "최댓값": hi };
      const at = {}; for (const [k, x] of Object.entries(pts)) at[`${k} (${Math.round(x)})`] = P.atX(x);
      res.at = at; res.curve = P.curve(); res.isBp = isBp;
      res.tables.cont_at = D.summaryRows(at, src, spec.continuous.name);
      const keys = Object.keys(at); const chLabel = isBp || isCE ? "변화(늦은−이른 시기)" : "변화(최댓값−최솟값)"; const upLabel = isBp || isCE ? "P(증가: 시간이 지나며)" : "P(증가)";
      res.tables.cont_change = src.map((s, k) => {
        const d = Float64Array.from(at[keys[2]], (p, t) => p[k] - at[keys[0]][t][k]); const m = D.summarize(d);
        return { "식이원": s, [chLabel + " 중앙값"]: m.q50, "95% 하한": m.q2_5, "95% 상한": m.q97_5, [upLabel]: d.filter((x) => x > 0).length / d.length };
      });
      for (let j = 0; j < src.length - 1; j++) diag[`ilr.cont[${j + 1}]`] = P.param("b", j);
    }
    if (spec.error === "resid*process") {
      res.tables.epsilon = spec.tracers.map((t, j) => { const e = P.param("eps", j).map((u) => 20 / (1 + Math.exp(-u))); diag[`epsilon[${t}]`] = e; const m = D.summarize(e); return { "동위원소": t, "평균": m.mean, "SD": m.sd, "2.5%": m.q2_5, "50%": m.q50, "97.5%": m.q97_5 }; });
    }
    const ind = P.individual(); res.ind = ind;
    const byId = new Map(state.wb.samples.map((x) => [x.sample_id, x]));
    res.tables.individual = spec.ids.map((id, i) => {
      const x = byId.get(id) || {}; const r = { "시료ID": id };
      for (const k of INFO_KEYS) if (state.wb.samples.some((y) => y[k] !== undefined && y[k] !== "")) r[D.label(k)] = x[k] ?? "";
      spec.tracers.forEach((t, j) => { r[t] = spec.X[i][j]; });
      src.forEach((s, k) => { r[`${s} 중앙값`] = ind[i][k][1]; r[`${s} 2.5%`] = ind[i][k][0]; r[`${s} 97.5%`] = ind[i][k][2]; });
      return r;
    });
    res.isIndividual = spec.factors.some((x) => x.key === "sample_id");
    if (plan.combine) {
      const groups = {}; for (const [k, v] of Object.entries(plan.combine)) { const vv = [...new Set(v.map((x) => D.resolveSource(state.wb, x)).filter((x) => x !== null && src.includes(x)))].sort(D.cmpStr); if (vv.length) groups[k] = vv; }
      const covered = new Set(Object.values(groups).flat()); for (const s of src) if (!covered.has(s)) groups[s] = [s];
      const cn = Object.keys(groups); const comb = { [glabel]: D.combineDraws(g, src, groups).draws };
      spec.factors.forEach((fac, fi) => { if (res.levels[fi] && fac.labels.length <= MAX_CONTRAST_LEVELS) for (const [lab, d] of Object.entries(res.levels[fi])) comb[`${fac.name}: ${lab}`] = D.combineDraws(d, src, groups).draws; });
      res.combined = { names: cn, draws: comb };
      res.tables.combined = D.summaryRows(comb, cn, "수준");
      res.tables.combined.forEach((row) => { const d = comb[row["수준"]]; const k = cn.indexOf(row["식이원"]); const col = D.col(d, k); row["R̂"] = D.splitRhat(Array.from({ length: C }, (_, c) => col.slice(c * S, (c + 1) * S))); });
      res.tables.combined_prior = cn.map((c) => ({ "결합 식이원": c, "구성": groups[c].join(" + "), "사후 결합 시 유효 사전 α": groups[c].reduce((a, s) => a + spec.alpha[src.indexOf(s)], 0) }));
      res.notes.push("사후(a posteriori) 식이원 결합은 사전분포의 가중치를 바꿉니다: 결합한 식이원 수가 다르면 '무정보' 사전분포가 정보적 사전분포가 됩니다(MixSIAR combine_sources).");
    }
    res.tables.diagnostics = D.diagnose(diag, C, S);
    res.loo = D.psisLoo(P.pointwiseLoglik());
    res.run = run; res.C = C; res.S = S; res.acceptance = chains.map((c) => c.acceptance);
    res.sampler = D.samplerFor(spec); res.divergent = chains.reduce((a, c) => a + (c.divergent || 0), 0); res.treedepth = chains.reduce((a, c) => a + (c.treedepth || 0), 0) / C;
    const nr = res.tables.diagnostics.filter((d) => d.rhat > 1.1).length, ne = res.tables.diagnostics.filter((d) => d.ess < 400).length;
    if (nr) {
      const groups = { "전체/기준": g }; spec.factors.forEach((fac, fi) => { if (res.levels[fi] && fac.labels.length <= MAX_CONTRAST_LEVELS) for (const [lab, d] of Object.entries(res.levels[fi])) groups[`${fac.name}: ${lab}`] = d; });
      let spread = 0; const worst = {};
      res.tables.chains = Object.entries(groups).flatMap(([lab, d]) => src.map((s, k) => {
        const row = { "수준": lab, "식이원": s }; const meds = [];
        for (let c = 0; c < C; c++) { const v = Float64Array.from(d.slice(c * S, (c + 1) * S), (p) => p[k]).sort(); meds.push(D.quantile(v, 0.5)); row[`체인 ${c + 1}`] = meds[c]; }
        const dd = Math.max(...meds) - Math.min(...meds); row["체인 간 차이"] = dd; spread = Math.max(spread, dd); worst[s] = Math.max(worst[s] || 0, dd); return row;
      }));
      if (spread > 0.1) res.notes.push(`R-hat > 1.1인 모수 ${nr}개: 체인마다 다른 해에 머물렀습니다(다봉 사후분포; 체인별 중앙값 차이 최대 ${spread.toFixed(2)}). 가장 크게 갈린 식이원: ${Object.entries(worst).sort((a, b) => b[1] - a[1]).slice(0, 3).map((x) => x[0]).join(", ")}. 이 식이원들은 이 자료의 동위원소로 서로 구별되지 않으므로, 실행길이를 늘리기보다 식이원분류에서 묶거나 결합 식이원으로 해석하고, 가능하면 δ34S 같은 동위원소를 추가하세요.`);
      else res.notes.push(`R-hat > 1.1인 모수 ${nr}개: 수렴하지 않았습니다. 더 긴 실행길이(예: normal/long)로 다시 실행하세요.`);
    }
    if (ne) res.notes.push(`유효표본크기(ESS) < 400인 모수 ${ne}개: 사후 요약의 몬테카를로 오차가 큽니다.`);
    if (res.loo.n_k_gt_0_7) res.notes.push(`PSIS-LOO Pareto k > 0.7 관측 ${res.loo.n_k_gt_0_7}개: LOO 값이 불안정할 수 있습니다.`);
    spec.factors.forEach((fac) => { if (fac.random && fac.labels.length < 5) res.notes.push(`'${fac.name}' 무작위효과 수준이 ${fac.labels.length}개뿐이라 분산(sigma) 추정이 불안정합니다. 관심 있는 비교라면 고정효과가 더 적절할 수 있습니다.`); });
    res.seconds = (performance.now() - t0) / 1000;
    return res;
  }

  async function runSelected() {
    if (state.running) return;
    const wb = state.wb; const plans = wb.plans.filter((p) => !p._off);
    if (!plans.length) { toast("실행할 분석을 하나 이상 선택하세요.", "err"); return; }
    const run = D.resolveRun($("#run-len").value); const seed = Math.max(1, parseInt($("#run-seed").value, 10) || 1);
    state.running = true; state.cancel = false; state.results = []; state.comparisons = [];
    $("#run-btn").disabled = true; $("#stop-btn").hidden = false; $("#progress").hidden = false;
    const t0 = performance.now();
    const queue = plans.map((p) => p);
    let done = 0;
    try {
      for (let i = 0; i < queue.length; i++) {
        const p = queue[i];
        const upd = (x) => { $("#bar-fill").style.width = `${(100 * (done + x) / queue.length).toFixed(1)}%`; $("#prog-text").textContent = `[${i + 1}/${queue.length}] ${p.name} — ${(x * 100).toFixed(0)}%`; };
        upd(0);
        const r = await analyse(p, run, seed + i, upd);
        state.results.push(r); done++;
        if (r.error) wb.issues.push({ level: "error", message: `분석 '${p.name}' 실행 불가: ${r.error}`, sample_id: "" });
        if (i === queue.length - 1) { // same-sample baselines for comparison
          for (const q of state.results) {
            if (q.error || !(q.plan.factors.length || q.plan.continuous)) continue;
            const has = state.results.some((o) => !o.error && o.subset === q.subset && !o.plan.factors.length && !o.plan.continuous) || queue.some((o) => o.baselineFor === q.subset);
            if (!has) queue.push({ name: `기본모형 [${q.plan.name}과 같은 표본]`, filter: q.plan.filter, sources: q.plan.sources, tracers: q.plan.tracers, factors: [], nested: false, continuous: null, error: q.plan.error, alpha: q.plan.alpha, combine: null, auto: true, baselineFor: q.subset, ids: q.ids.slice() });
          }
        }
      }
    } catch (e) { toast(e.message, e.message.includes("중지") ? "" : "err"); }
    state.comparisons = compare(state.results);
    state.runInfo = { run, seed, seconds: (performance.now() - t0) / 1000, when: new Date().toLocaleString("ko-KR") };
    state.running = false; $("#run-btn").disabled = false; $("#stop-btn").hidden = true;
    $("#bar-fill").style.width = "100%"; $("#prog-text").textContent = `완료: ${state.results.filter((r) => !r.error).length}개 모형, ${state.runInfo.seconds.toFixed(0)}초`;
    state.mapLayer = null; state.mapExt = null; renderResults(); renderMap(); document.getElementById("step-results").scrollIntoView({ behavior: "smooth" });
  }
  function compare(results) {
    const groups = {}; for (const r of results) if (!r.error) (groups[r.subset] = groups[r.subset] || []).push(r);
    let n = 0;
    return Object.values(groups).filter((g) => g.length > 1).map((g) => ({ label: `표본 ${String.fromCharCode(65 + n++)}`, n: g[0].ids.length, table: D.compareModels(Object.fromEntries(g.map((r) => [r.plan.name, r.loo]))) }));
  }

  // --------------------------------------------------------- findings / text
  function findings() {
    const out = [];
    for (const r of state.results) {
      if (r.error || r.plan.baselineFor) continue; const spec = r.spec;
      const maxR = Math.max(...r.tables.diagnostics.map((x) => x.rhat));
      if (maxR > 1.1) { out.push(`<b>${esc(r.plan.name)}</b> (n=${r.ids.length}): 체인이 수렴하지 않아(R̂ 최대 ${maxR.toFixed(2)}) 해석을 보류합니다. 분석 결과의 체인별 중앙값 표와 결합 식이원 결과(R̂ 열)를 확인하세요.`); continue; }
      if (!spec.factors.length && !spec.continuous) {
        const top = r.tables.global.slice().sort((a, b) => b["50%"] - a["50%"]).slice(0, 2);
        out.push(`<b>${esc(r.plan.name)}</b> (n=${r.ids.length}): 기여도 중앙값이 큰 식이원은 ${top.map((t) => `${esc(t["식이원"])} ${t["50%"].toFixed(2)} (95% ${t["2.5%"].toFixed(2)}–${t["97.5%"].toFixed(2)})`).join(", ")}.`);
        continue;
      }
      const strong = [];
      spec.factors.forEach((fac, fi) => { for (const row of r.tables["contrasts" + fi] || []) { const p = row["P(A>B)"]; if (p >= 0.95 || p <= 0.05) { const [hi, lo] = p >= 0.5 ? [row["수준 A"], row["수준 B"]] : [row["수준 B"], row["수준 A"]]; strong.push(`${row["식이원"]}: ${hi} > ${lo} (차이 중앙값 ${Math.abs(row["차이(A−B) 중앙값"]).toFixed(2)}, 사후확률 ${Math.max(p, 1 - p).toFixed(2)})`); } } });
      if (spec.continuous) for (const row of r.tables.cont_change) { const pk = Object.keys(row).find((k) => k.startsWith("P(")); const dk = Object.keys(row).find((k) => k.endsWith("중앙값")); if (row[pk] >= 0.95 || row[pk] <= 0.05) strong.push(`${row["식이원"]} ${row[pk] >= 0.95 ? "증가" : "감소"} (${dk.replace(" 중앙값", "")} ${row[dk] >= 0 ? "+" : ""}${row[dk].toFixed(2)}, 사후확률 ${Math.max(row[pk], 1 - row[pk]).toFixed(2)})`); }
      let loo = "";
      const comp = state.comparisons.find((c) => c.table.some((t) => t["모형"] === r.plan.name));
      if (comp) {
        const me = comp.table.find((t) => t["모형"] === r.plan.name), base = comp.table.find((t) => t["모형"].includes("기본모형"));
        if (me && base) { const d = me.LOOic - base.LOOic, se = Math.max(me["SE(Δ)"], base["SE(Δ)"]);
          loo = d < 0 && Math.abs(d) > 2 * se ? ` LOOic가 기본모형보다 ${Math.abs(d).toFixed(1)} 낮아(SE ${se.toFixed(1)}) 예측 성능이 분명히 좋습니다.` : d < 0 ? ` LOOic 차이 ${d.toFixed(1)} (SE ${se.toFixed(1)})로 기본모형 대비 예측 개선은 불확실합니다.` : ` LOOic가 기본모형보다 ${d.toFixed(1)} 높아(SE ${se.toFixed(1)}) 기본모형 대비 예측 개선 근거가 없습니다.`; }
      }
      out.push(`<b>${esc(r.plan.name)}</b> (n=${r.ids.length}): ${strong.length ? "사후확률 0.95 이상으로 지지되는 차이 — " + strong.slice(0, 6).map(esc).join("; ") + "." : "사후확률 0.95 이상으로 지지되는 식이원 기여도 차이는 없습니다."}${esc(loo)}`);
    }
    return out;
  }
  function samplerMethod(run) {
    if (!run.chainLength) return "MCMC";
    const ns = D.nutsSettings(run.chainLength, run.burn, run.thin);
    return `기울기 기반 No-U-Turn 표본추출(NUTS; Hoffman & Gelman 2014; 체인 ${run.chains}개, 체인마다 적응 ${ns.warm.toLocaleString()}회 뒤 표본 ${ns.keep.toLocaleString()}개, 최대 트리 깊이 ${ns.depth}, 대각/밀집 질량행렬 적응)`;
  }
  function methodsText() {
    const wb = state.wb; const r0 = state.results.find((r) => !r.error); const run = r0 ? r0.run : {};
    const s = wb.settings; const tr = wb.tracers.map((t) => CH.isoLabel(t).split(" ")[0]).join(", ");
    const tdf = Object.entries(wb.tdf).map(([k, v]) => `${k}: ` + Object.entries(v).map(([t, [m, sd]]) => `${CH.isoLabel(t).split(" ")[0]} ${m >= 0 ? "+" : ""}${m.toFixed(1)}±${sd.toFixed(1)}‰`).join(", ")).join("; ");
    const a = r0 ? (r0.spec.alpha.every((x) => x === r0.spec.alpha[0]) ? String(r0.spec.alpha[0]) : r0.spec.sources.map((x, i) => `${x}=${r0.spec.alpha[i]}`).join(", ")) : "1";
    const err = { "resid*process": "잔차×과정 오차(multiplicative residual × process error; Stock & Semmens 2016)", process: "과정 오차만 사용하는 MixSIR형 오차", resid: "잔차 오차만(동위원소 간 공분산을 포함한 다변량정규 오차, 정밀도행렬 ~ Wishart(I, 동위원소 수+1))" }[s.error];
    let t = `소비자 시료의 ${tr} 값을 이용해 베이지안 동위원소 혼합모형으로 식이원(${Object.keys(wb.sources).join(", ")})의 식단 기여도를 추정하였다. 모형 구조는 MixSIAR(Stock et al. 2018)를 따랐다: 전체 식단비율에 Dirichlet 사전분포(α=${a})를 두고, 집단 요인(고정효과는 첫 수준을 기준으로 한 N(0,1) 편차, 무작위효과는 N(0,σ²), σ~U(0,20))과 연속 공변량(표준화한 값에 대한 기울기, N(0, 분산 1000))의 효과를 등거리 로그비(ILR) 공간에서 더하였다. 식이원 평균과 분산은 식이원 자료(평균·SD·n)를 사전정보로 함께 추정하였고, 영양단계 분별값(TDF)은 ${tdf}을 적용하였다. 오차 구조는 ${err}이다. 사후분포는 ${samplerMethod(run)}으로 얻었으며, 수렴은 분할 Gelman–Rubin R̂(<1.1), 유효표본크기(ESS) 및 Geweke 진단으로 확인하였다. 집단 간 차이는 사후 표본별 기여도 차이의 중앙값과 95% 신용구간, 사후확률 P(A>B)로 요약하였다. 모형 간 예측 성능은 같은 개체를 대상으로 한 PSIS-LOO 정보기준(LOOic; Vehtari et al. 2017)으로 비교하였다. 콜라겐 품질은 C:N ${s.qc_cn_min}–${s.qc_cn_max}, 수율 ${s.qc_yield_min}% 이상을 기준으로 하였다${s.qc_action === "exclude" ? "(기준 밖 시료 제외)" : "(기준 밖 시료는 표시 후 포함)"}. `;
    if (Object.keys(wb.cal).length) t += "방사성탄소연대는 IntCal20(Reimer et al. 2020)으로 보정하였고, 보정연대 분포의 중앙값을 연속 공변량으로 사용하였다(연대 불확실성은 모형에 전파하지 않음). ";
    if (Object.keys(wb.sources).length > wb.tracers.length + 1) t += `식이원 수(${Object.keys(wb.sources).length})가 동위원소 수+1(${wb.tracers.length + 1})보다 많아 해가 유일하지 않으므로, 개별 식이원 추정치보다 결합 식이원과 집단 간 상대적 차이를 중심으로 해석하였다. `;
    return t + `분석에는 dietmix ${D.VERSION} 브라우저판(MixSIAR 모형 구조의 JavaScript 재구현)을 사용하였다.`;
  }
  const CAVEATS = [
    "혼합모형의 결과는 식이원 선정과 TDF에 강하게 의존합니다. 식이원 값·TDF의 근거를 보고하고 필요하면 TDF를 바꿔 다시 실행해 민감도를 확인하세요.",
    "뼈 콜라겐의 δ13C·δ15N은 주로 단백질을 반영합니다(식단 경로 routing). 단백질 함량이 낮은 식물의 기여는 과소추정될 수 있으며, 농도 의존(식이원요약의 Conc 열)이나 FRUITS 같은 거대영양소 모형을 함께 검토하세요.",
    "식이원 수가 동위원소 수+1보다 많으면 해가 유일하지 않습니다. 결과는 가능한 조합의 범위이며 개별 식이원 값보다 결합 식이원과 상대 비교가 안정적입니다.",
    "고정효과 수준별 결과는 다른 요인을 기준수준(또는 무작위효과 평균)에 둔 값입니다. 2요인 모형의 조합표로 교차 결과를 확인하세요.",
    "사후확률 P(A>B)는 빈도주의 p값이 아닙니다. 0.95 이상은 '주어진 모형과 사전분포 아래 A가 클 확률이 95% 이상'이라는 뜻입니다.",
    "연속 공변량(보정연대 등)은 보정 중앙값을 사용하므로 연대 불확실성이 기울기에 반영되지 않습니다. 보정 범위가 넓은 시료가 많으면 연대구간(범주) 모형과 비교하세요.",
    "해양·담수 자원 비중이 큰 개체의 방사성탄소연대에는 저장고 효과가 있을 수 있습니다. 해양식이비율·ΔR 열로 혼합곡선 보정을 적용하거나 해석 시 명시하세요.",
    "성별·연령·병리와 식단의 연관은 인과관계를 의미하지 않습니다. 표본 수, 매장 맥락, 보존 편향을 함께 고려하세요.",
  ];
  const REFS = [
    "Stock BC, Jackson AL, Ward EJ, Parnell AC, Phillips DL, Semmens BX (2018) Analyzing mixing systems using a new generation of Bayesian tracer mixing models. PeerJ 6:e5096.",
    "Stock BC, Semmens BX (2016) Unifying error structures in commonly used biotracer mixing models. Ecology 97:2562–2569.",
    "Phillips DL, Inger R, Bearhop S, et al. (2014) Best practices for use of stable isotope mixing models in food-web studies. Can J Zool 92:823–835.",
    "Smith JA, Mazumder D, Suthers IM, Taylor MD (2013) To fit or not to fit: evaluating stable isotope mixing models using simulated mixing polygons. Methods Ecol Evol 4:612–618.",
    "Hoffman MD, Gelman A (2014) The No-U-Turn sampler: adaptively setting path lengths in Hamiltonian Monte Carlo. J Mach Learn Res 15:1593–1623.",
    "Vehtari A, Gelman A, Gabry J (2017) Practical Bayesian model evaluation using leave-one-out cross-validation and WAIC. Stat Comput 27:1413–1432.",
    "Reimer PJ, Austin WEN, Bard E, et al. (2020) The IntCal20 Northern Hemisphere radiocarbon age calibration curve (0–55 cal kBP). Radiocarbon 62:725–757.",
    "Heaton TJ, Köhler P, Butzin M, et al. (2020) Marine20 — the marine radiocarbon age calibration curve (0–55,000 cal BP). Radiocarbon 62:779–820.",
    "DeNiro MJ (1985) Postmortem preservation and alteration of in vivo bone collagen isotope ratios in relation to palaeodietary reconstruction. Nature 317:806–809.",
    "van Klinken GJ (1999) Bone collagen quality indicators for palaeodietary and radiocarbon measurements. J Archaeol Sci 26:687–695.",
    "Bocherens H, Drucker D (2003) Trophic level isotopic enrichment of carbon and nitrogen in bone collagen. Int J Osteoarchaeol 13:46–53.",
    "Fernandes R, Millard AR, Brabec M, Nadeau M-J, Grootes P (2014) Food Reconstruction Using Isotopic Transferred Signals (FRUITS). PLoS ONE 9:e87436.",
    "Fraser RA, Bogaard A, Charles M, et al. (2013) Assessing natural variation and the effects of charring, burial and pre-treatment on the stable carbon and nitrogen isotope values of archaeobotanical cereals and pulses. J Archaeol Sci 40:4754–4766.",
  ];

  // --------------------------------------------------------- step 4: results
  function analysisHtml(r, open) {
    let h = `<details class="model" ${open ? "open" : ""}><summary><span class="mname">${esc(r.plan.name)}</span>`;
    if (r.error) return h + ` <span class="chip bad">실행 불가</span></summary><div class="note err">${esc(r.error)}</div></details>`;
    const spec = r.spec; const d = r.tables.diagnostics; const maxR = Math.max(...d.map((x) => x.rhat)), minE = Math.min(...d.map((x) => x.ess));
    const okc = maxR < 1.1 && minE >= 400;
    h += ` <span class="chip">n=${r.ids.length}</span> <span class="chip">${esc(planDesc(r.plan))}</span> <span class="chip ${okc ? "good" : "warn"}">R̂ ${maxR.toFixed(3)} · ESS ${Math.round(minE)}</span> <span class="chip">LOOic ${r.loo.looic.toFixed(1)}</span></summary>`;
    const src = spec.sources;
    h += `<p class="small muted">식이원 ${esc(src.join(", "))} · 오차 ${esc(spec.error)} · 사전분포 α=${spec.alpha.every((a) => a === 1) ? "1(무정보)" : spec.alpha.join(", ")} · ${esc(samplerDesc(r))} · ${r.seconds.toFixed(0)}초${r.plan.baselineFor ? " · 같은 개체로 LOO를 비교하려고 자동 적합한 기본모형" : ""}</p>`;
    if (r.excluded.length) h += `<details><summary>이 분석에서 제외된 소비자 ${r.excluded.length}명</summary>${table(r.excluded.map(([a, b]) => ({ "시료ID": a, "제외 사유": b })))}</details>`;
    const gw = d.reduce((a, x) => a + x.geweke_fail_chains, 0) / Math.max(1, d.length * r.C);
    h += `<div class="note ${okc ? "ok" : ""}">수렴 진단: R̂ 최댓값 ${maxR.toFixed(3)} (기준 &lt;1.1) · ESS 최솟값 ${Math.round(minE)} · Geweke |z|>1.96 비율 ${(gw * 100).toFixed(0)}% (우연히 약 5%) · LOOic ${r.loo.looic.toFixed(1)} (SE ${r.loo.se_looic.toFixed(1)})</div>`;
    h += r.notes.map((n) => `<div class="note">${esc(n)}</div>`).join("");
    if (!spec.factors.length) h += figure(CH.intervals({ [r.glabel]: r.global }, src, `${r.plan.name}: 식단 기여도 (${r.glabel})`), "");
    h += `<h4>사전분포와 사후분포 (${esc(r.glabel)})</h4>` + figure(CH.priorPost({ [r.glabel]: r.global }, src, spec.alpha, `${r.plan.name}: 사전·사후분포 (${r.glabel})`), "회색 점선은 Dirichlet 사전분포의 주변분포 Beta(α_k, Σα−α_k), 색 선은 사후분포(세로 점선: 중앙값), y축은 확률밀도입니다. 밀도 값 자체는 결과 엑셀의 '사전사후_밀도' 시트에 있습니다. 사후분포가 사전분포와 비슷하면 자료가 그 식이원에 대해 정보를 거의 주지 못한 것입니다.");
    if (!r.plan.baselineFor) h += `<details><summary>사후 식단비율 쌍 그림(pairs plot)</summary>${figure(CH.pairs(r.global, src, `${r.plan.name}: 사후 식단비율 쌍 그림`), "강한 음의 상관은 동위원소로 구별이 어려운 식이원 쌍을 뜻합니다(MixSIAR plot_post_pairs). 이런 쌍은 결합해 해석하세요.")}</details>`;
    h += `<h4>식단 기여도 (${esc(r.glabel)})</h4>` + table(r.tables.global);
    spec.factors.forEach((fac, fi) => {
      if (fac.key === "sample_id") return;
      const L = fac.labels.length;
      h += `<h4>${esc(fac.name)}별 식단 기여도 (${L}개 수준)</h4>`;
      if (r.levels[fi]) h += figure(CH.intervals(r.levels[fi], src, `${r.plan.name}: ${fac.name}별`), spec.factors.length > 1 ? "다른 요인은 기준수준/평균에서의 값" : "");
      if (["region", "site"].includes(fac.key) && r.levelMed[fi]) {
        const pts = levelPoints(fac.key, r.levelMed[fi], r.ids, fac);
        if (pts.length) h += figure(CH.map({ base: DATA.basemap, points: pts, mode: "pie", sources: src, title: `${fac.name}별 식단 구성 지도` }), `${fac.name}별 사후 중앙값 식단(원 크기: 개체 수). 좌표가 없는 곳은 지역 중심(대략)에 점선으로 표시.`);
        h += figure(CH.stackBars(pts.map((p) => ({ label: p.name, n: p.n, props: p.props })), src, `${fac.name}별 식단 구성 비교`), "");
      }
      h += `<details ${L <= 12 ? "open" : ""}><summary>${esc(fac.name)}별 표</summary>${table(r.tables["levels" + fi])}</details>`;
      if (r.tables["contrasts" + fi]) h += `<h4>${esc(fac.name)} 수준 간 차이</h4>` + figure(CH.forest(r.tables["contrasts" + fi], `${fac.name} 수준 간 기여도 차이`), "") + table(r.tables["contrasts" + fi]);
      else h += `<p class="small muted">수준이 ${L}개로 많아 쌍별 차이 표는 만들지 않았습니다(최대 ${MAX_CONTRAST_LEVELS}개). 관심 있는 수준만 골라 분석설정으로 다시 비교하세요.</p>`;
    });
    if (r.combos) h += `<h4>요인 조합별 식단 기여도</h4>` + figure(CH.intervals(r.combos, src, `${r.plan.name}: 조합별`), "") + table(r.tables.combos);
    if (spec.continuous) {
      h += `<h4>${esc(spec.continuous.name)}에 따른 변화</h4>` + figure(CH.ribbons(r.curve, src, spec.continuous.name, r.isBp, spec.continuous.values, `${r.plan.name}: ${spec.continuous.name}에 따른 식단 기여도`, r.isCE ? fmtCE : null), "ILR 공간의 선형 효과를 비율로 되돌린 곡선(MixSIAR plot_continuous_var)");
      h += table(r.tables.cont_at) + table(r.tables.cont_change);
    }
    if (r.combined) h += `<h4>결합 식이원 (사후 결합)</h4>` + figure(CH.intervals(r.combined.draws, r.combined.names, `${r.plan.name}: 결합 식이원`), "") + table(r.tables.combined) + table(r.tables.combined_prior);
    if (r.tables.chains) h += `<details open><summary>체인별 사후 중앙값 (수렴 실패 진단)</summary>${table(r.tables.chains)}<p class="small muted">체인마다 값이 크게 다르면 사후분포에 봉우리가 여러 개 있다는 뜻입니다. 이때 요약값은 봉우리들을 섞은 것이므로 해당 식이원의 개별 비율을 해석하지 마세요.</p></details>`;
    if (r.tables.epsilon) h += `<details><summary>잔차 승수 ε</summary>${table(r.tables.epsilon)}<p class="small muted">ε≈1이면 과정오차만으로 소비자 분산이 설명됩니다. ε가 매우 크면 식이원 누락·TDF 부적합·개체 이질성을 의심하세요.</p></details>`;
    const items = indItems(r); const grpName = items.key ? D.label(items.key) : "";
    const indFig = figure(`<div class="scrollx">${CH.indivColumns(items.list, src, `${r.plan.name}: 개체별 식단 기여도 (사후 중앙값)`)}</div>`, `개체마다 한 막대${grpName ? `, ${grpName}별로 묶음` : ""}. 막대에 마우스를 올리면 95% 신용구간이 보입니다.`);
    if (r.isIndividual) {
      h += `<h4>개체별 식단 기여도 (${r.ids.length}명)</h4><p class="small muted">개체 무작위효과 모형: 개체마다 고유한 식단 편차를 추정합니다(Jia et al. 2026). 개체의 동위원소 값이 하나뿐이므로 개체 추정치는 집단 평균 쪽으로 당겨지며(수축), 신용구간이 넓습니다.</p>` + indFig;
      const site = siteAverage(r, "site"), reg = siteAverage(r, "region");
      if (site.length) h += figure(CH.map({ base: DATA.basemap, points: site, mode: "pie", sources: src, title: `${r.plan.name}: 유적별 평균 개체 식단` }), "각 유적 개체 사후 중앙값의 평균. 좌표가 없는 유적은 지역 중심(대략)에 합쳐 점선으로 표시.");
      if (reg.length > 1) h += figure(CH.stackBars(reg.map((p) => ({ label: p.name, n: p.n, props: p.props })), src, "지역별 평균 개체 식단"), "");
      h += `<details open><summary>개체별 자료와 추정값 표</summary>${table(r.tables.individual, { nd: 2 })}</details>`;
    } else {
      h += `<details><summary>개체별 기대 식단 (${r.ids.length}명)</summary>${indFig}<p class="small muted">개체의 요인·공변량에 따른 모형 기대값(개체 고유 편차는 포함하지 않음). 개체 고유 식단은 '개체별 식단' 모형으로 추정하세요.</p>${table(r.tables.individual, { nd: 2 })}</details>`;
    }
    h += `<details><summary>MCMC 진단 표</summary>${table(d)}</details>`;
    return h + "</details>";
  }

  // --------------------------------------------------------- map helpers
  function coordIndex() { // site -> {lat, lon, region}; region -> centroid of located consumers (or 유적좌표 centre)
    const wb = state.wb; const site = {}, reg = {};
    for (const r of wb.samples) {
      if (r._role !== "consumer") continue;
      if (Number.isFinite(r.lat) && Number.isFinite(r.lon)) {
        if (r.site && !site[r.site]) site[r.site] = { lat: r.lat, lon: r.lon, region: r.region };
        if (r.region) { const g = (reg[r.region] = reg[r.region] || { la: 0, lo: 0, n: 0 }); g.la += r.lat; g.lo += r.lon; g.n++; }
      }
    }
    const regionAt = (name) => { const g = reg[name]; if (g && g.n) return { lat: g.la / g.n, lon: g.lo / g.n, approx: false }; const c = (wb.regionCentres || {})[name]; return c ? { lat: c[0], lon: c[1], approx: true } : null; };
    return { site, regionAt };
  }
  /** Aggregate {level: props} onto map points. key: region | site. Sites without coordinates merge into their region centre. */
  function levelPoints(key, med, ids, fac) {
    const wb = state.wb; const ci = coordIndex(); const idset = new Set(ids); const n = {}, regOf = {};
    for (const r of wb.samples) if (idset.has(r.sample_id)) { const v = String(r[key] ?? "").trim(); n[v] = (n[v] || 0) + 1; regOf[v] = r.region; }
    const out = [], merged = {};
    for (const [lab, props] of Object.entries(med)) {
      if (key === "region") { const c = ci.regionAt(lab); if (c) out.push({ name: lab, lat: c.lat, lon: c.lon, approx: c.approx, n: n[lab] || 0, props }); continue; }
      const c = ci.site[lab];
      if (c) out.push({ name: lab, lat: c.lat, lon: c.lon, n: n[lab] || 0, props });
      else if (regOf[lab] && ci.regionAt(regOf[lab])) { const m = (merged[regOf[lab]] = merged[regOf[lab]] || { n: 0, s: props.map(() => 0) }); const w = n[lab] || 1; m.n += w; props.forEach((v, k) => { m.s[k] += v * w; }); }
    }
    for (const [reg, m] of Object.entries(merged)) { const c = ci.regionAt(reg); out.push({ name: `${reg} (좌표 없는 유적)`, lat: c.lat, lon: c.lon, approx: true, n: m.n, props: m.s.map((v) => v / m.n) }); }
    return out;
  }
  function siteAverage(r, key) {
    const byId = new Map(state.wb.samples.map((x) => [x.sample_id, x])); const acc = {};
    r.ids.forEach((id, i) => { const v = String((byId.get(id) || {})[key] ?? "").trim(); if (!v) return; const a = (acc[v] = acc[v] || { n: 0, s: r.spec.sources.map(() => 0) }); a.n++; r.ind[i].forEach((q, k) => { a.s[k] += q[1]; }); });
    const med = Object.fromEntries(Object.entries(acc).map(([k, a]) => [k, a.s.map((v) => v / a.n)]));
    return levelPoints(key, med, r.ids);
  }
  function indItems(r) {
    const byId = new Map(state.wb.samples.map((x) => [x.sample_id, x]));
    const key = ["site", "region", "period", "sample_type"].find((k) => r.ids.some((id) => (byId.get(id) || {})[k]));
    return { key, list: r.ids.map((id, i) => ({ id, group: key ? String((byId.get(id) || {})[key] || "") : "", med: r.ind[i].map((q) => q[1]), lo: r.ind[i].map((q) => q[0]), hi: r.ind[i].map((q) => q[2]) })) };
  }
  function renderResults() {
    const el = $("#results-body");
    if (!state.results.length) { el.innerHTML = `<p class="muted">분석을 실행하면 여기에 요약, 그림, 표, 모형 비교가 나타납니다. 예제 자료는 <b>test</b> 길이로 약 30초 걸립니다.</p>`; $("#dl-bar").hidden = true; return; }
    let h = `<h3>요약</h3><ul class="find">${findings().map((t) => `<li>${t}</li>`).join("")}</ul>`;
    h += `<h3>분석별 결과</h3>` + state.results.map((r, i) => analysisHtml(r, i === 0)).join("");
    h += `<h3>모형 비교 (PSIS-LOO)</h3><p class="small">LOOic가 낮을수록 새 자료에 대한 예측 성능이 좋습니다. 비교는 같은 개체에 적합한 모형끼리만 합니다. ΔLOOic가 SE(Δ)의 약 2배보다 작으면 차이는 불확실합니다.</p>`;
    h += state.comparisons.length ? state.comparisons.map((c) => `<h4>${esc(c.label)} (n=${c.n})</h4>${table(c.table, { nd: 2 })}`).join("") : `<p class="muted">같은 개체를 공유하는 모형 쌍이 없습니다.</p>`;
    h += `<h3>방법 서술(논문용 초안)</h3><div class="methods" id="methods-text">${esc(methodsText())}</div><button class="btn" id="copy-methods">방법 서술 복사</button>`;
    h += `<h3>해석상 유의점</h3><ul class="small">${CAVEATS.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>`;
    el.innerHTML = h; $("#dl-bar").hidden = false;
    $("#copy-methods").addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(methodsText()); toast("방법 서술을 복사했습니다."); }
      catch (e) { const rng = document.createRange(); rng.selectNodeContents($("#methods-text")); const s = getSelection(); s.removeAllRanges(); s.addRange(rng); toast("텍스트를 선택했습니다. Ctrl+C로 복사하세요."); }
    });
  }


  // --------------------------------------------------------- step 5: map
  function mapLayers() {
    const wb = state.wb; const layers = [];
    for (const t of wb.tracers.slice(0, 3)) layers.push({ id: "iso:" + t, label: `소비자 ${CH.isoLabel(t)} 평균 (유적)`, kind: "value", tracer: t });
    const regBase = state.results.filter((r) => !r.error && !r.plan.baselineFor && !r.spec.factors.length && !r.spec.continuous && r.plan.filter && r.plan.filter.region && r.plan.filter.region.length === 1);
    if (regBase.length > 1) layers.push({ id: "regbase", label: "식단: 지역별 기본모형 비교", kind: "pie", regBase });
    state.results.forEach((r, ri) => {
      if (r.error || r.plan.baselineFor) return;
      r.spec.factors.forEach((fac, fi) => { if (["region", "site"].includes(fac.key) && r.levelMed[fi]) layers.push({ id: `lv:${ri}:${fi}`, label: `식단: ${r.plan.name} (${fac.name}별)`, kind: "pie", r, fi }); });
      if (r.isIndividual) for (const key of ["site", "region"]) if (new Set(r.ids.map((id) => (state.wb.samples.find((x) => x.sample_id === id) || {})[key]).filter(Boolean)).size > 1) layers.push({ id: `ind:${ri}:${key}`, label: `식단: ${r.plan.name} (${D.label(key)}별 개체 평균)`, kind: "pie", r, key });
    });
    return layers;
  }
  function isoPoints(tracer, type) {
    const ci = coordIndex(); const g = {}, reg = {};
    for (const r of consumers(state.wb)) {
      if (type && r.sample_type !== type) continue; if (!Number.isFinite(r[tracer])) continue;
      const located = Number.isFinite(r.lat) && Number.isFinite(r.lon);
      if (located) { const k = r.site || `${r.lat.toFixed(2)},${r.lon.toFixed(2)}`; (g[k] = g[k] || { lat: r.lat, lon: r.lon, v: [], region: r.region }).v.push(r[tracer]); }
      else if (r.region && ci.regionAt(r.region)) (reg[r.region] = reg[r.region] || []).push(r[tracer]);
    }
    const pt = (name, lat, lon, v, approx, region) => ({ name, lat, lon, n: v.length, value: D.mean(v), sd: v.length > 1 ? D.sd(v) : null, approx, region });
    const out = Object.entries(g).map(([k, o]) => pt(k, o.lat, o.lon, o.v, false, o.region));
    for (const [k, v] of Object.entries(reg)) { const c = ci.regionAt(k); out.push(pt(`${k} (좌표 없는 유적)`, c.lat, c.lon, v, true, k)); }
    return out;
  }
  function layerPoints(L) {
    if (L.kind === "value") return isoPoints(L.tracer, state.mapType);
    if (L.regBase) {
      const names = []; for (const r of L.regBase) for (const s of r.spec.sources) if (!names.includes(s)) names.push(s);
      L.sources = names; const med = {}, ids = [];
      for (const r of L.regBase) { med[r.plan.filter.region[0]] = names.map((s) => { const k = r.spec.sources.indexOf(s); return k < 0 ? 0 : D.quantile(D.col(r.global, k).sort(), 0.5); }); ids.push(...r.ids); }
      return levelPoints("region", med, ids);
    }
    if (L.fi !== undefined) return levelPoints(L.r.spec.factors[L.fi].key, L.r.levelMed[L.fi], L.r.ids);
    return siteAverage(L.r, L.key);
  }
  function regionTable(L, pts) {
    const wb = state.wb;
    if (L.kind === "value") {
      const g = {}; for (const r of consumers(wb)) { if (state.mapType && r.sample_type !== state.mapType) continue; if (!Number.isFinite(r[L.tracer])) continue; const k = r.region || "(지역 미기재)"; (g[k] = g[k] || []).push(r); }
      return Object.keys(g).sort(D.cmpStr).map((k) => { const row = { "지역": k, n: g[k].length }; for (const t of wb.tracers) { const v = g[k].map((r) => r[t]).filter(Number.isFinite); row[`${t} 평균`] = D.mean(v); row[`${t} SD`] = v.length > 1 ? D.sd(v) : NaN; } row["좌표 있는 개체"] = g[k].filter((r) => Number.isFinite(r.lat)).length; return row; });
    }
    return pts.map((p) => { const row = { "위치": p.name, n: p.n, "위도": +p.lat.toFixed(3), "경도": +p.lon.toFixed(3), "좌표": p.approx ? "지역 중심(대략)" : "유적" }; (L.sources || L.r.spec.sources).forEach((s, k) => { row[s] = p.props[k]; }); return row; });
  }
  function renderMap() {
    const el = $("#map-body"); if (!el || !state.wb) return;
    if (!DATA.basemap) { el.innerHTML = `<p class="muted">이 빌드에는 지도 자료가 없습니다.</p>`; return; }
    const layers = mapLayers(); if (!layers.find((l) => l.id === state.mapLayer)) state.mapLayer = (layers.find((l) => l.kind === "pie") || layers[0] || {}).id;
    const L = layers.find((l) => l.id === state.mapLayer);
    const types = [...new Set(consumers(state.wb).map((r) => r.sample_type).filter(Boolean))];
    if (state.mapType === undefined) state.mapType = types.includes("인골") ? "인골" : "";
    const pts = L ? layerPoints(L) : [];
    if (!pts.length) { el.innerHTML = `<div class="mapctl">${layerSelect(layers)}</div><p class="muted">좌표가 있는 유적이 없습니다. 시료 시트에 <b>위도</b>·<b>경도</b> 열을 넣거나 <b>유적좌표</b> 시트(유적, 위도, 경도)를 추가하세요. 지역 중심만 알면 유적 칸에 <code>[지역중심] 지역명</code>으로 적습니다.</p>`; wireMap(layers); return; }
    if (!state.mapExt || state.mapExtFor !== state.mapLayer) { state.mapExt = CH.mapExtent(pts); state.mapExtFor = state.mapLayer; }
    const svg = CH.map({ base: DATA.basemap, points: pts, mode: L.kind, sources: L.kind === "pie" ? (L.sources || L.r.spec.sources) : null, extent: state.mapExt, valueLabel: L.tracer ? CH.isoLabel(L.tracer) : "", title: L.label });
    const rt = regionTable(L, pts);
    let h = `<div class="mapctl">${layerSelect(layers)}${L.kind === "value" && types.length > 1 ? `<label>소비자<select id="map-type"><option value="">전체</option>${types.map((t) => `<option ${t === state.mapType ? "selected" : ""}>${esc(t)}</option>`).join("")}</select></label>` : ""}
      <label>유적 이름<select id="map-lab"><option value="auto">자동</option><option value="off" ${state.mapLabels === false ? "selected" : ""}>숨김</option></select></label></div>`;
    h += `<div class="mapbox"><div class="plate" id="map-plate">${svg}</div><div class="zoom"><button class="btn" id="mz-in" aria-label="확대">+</button><button class="btn" id="mz-out" aria-label="축소">−</button><button class="btn" id="mz-reset" aria-label="처음 범위" style="font-size:12px">⤢</button></div></div>`;
    if (L.kind === "pie") {
      h += `<h4>${esc(L.label)} — 위치별 비교</h4>` + figure(CH.stackBars(pts.slice().sort((a, b) => D.cmpStr(a.name, b.name)).map((p) => ({ label: p.name, n: p.n, props: p.props })), L.sources || L.r.spec.sources, "위치별 식단 구성"), "") + table(rt, { nd: 3 });
    } else h += `<h4>지역별 동위원소 비교</h4>` + table(rt, { nd: 2 }) + `<details><summary>유적별 평균 (${pts.length}곳)</summary>${table(pts.map((p) => ({ "유적": p.name, "지역": p.region || "", n: p.n, "평균": p.value, "SD": p.sd ?? NaN, "위도": +p.lat.toFixed(3), "경도": +p.lon.toFixed(3), "좌표": p.approx ? "지역 중심(대략)" : "유적" })), { nd: 2 })}</details>`;
    el.innerHTML = h; wireMap(layers, L, pts);
  }
  function layerSelect(layers) {
    return `<label>지도 내용<select id="map-layer">${layers.map((l) => `<option value="${esc(l.id)}" ${l.id === state.mapLayer ? "selected" : ""}>${esc(l.label)}</option>`).join("")}</select></label>`;
  }
  function wireMap(layers, L, pts) {
    const sel = $("#map-layer"); if (sel) sel.addEventListener("change", () => { state.mapLayer = sel.value; renderMap(); });
    const ty = $("#map-type"); if (ty) ty.addEventListener("change", () => { state.mapType = ty.value; state.mapExt = null; renderMap(); });
    const lb = $("#map-lab"); if (lb) lb.addEventListener("change", () => { state.mapLabels = lb.value === "off" ? false : undefined; redraw(); });
    const plate = $("#map-plate"); if (!plate || !L) return;
    const W = 760, H = 540;
    const geom = () => { const e = state.mapExt; const k = Math.cos(((e.lat0 + e.lat1) / 2) * Math.PI / 180); const u = Math.min(W / ((e.lon1 - e.lon0) * k), H / (e.lat1 - e.lat0)); return { k, u, cx: (e.lon0 + e.lon1) / 2, cy: (e.lat0 + e.lat1) / 2 }; };
    const setView = (cx, cy, halfLon, halfLat) => { state.mapExt = { lon0: cx - halfLon, lon1: cx + halfLon, lat0: cy - halfLat, lat1: cy + halfLat }; };
    let raf = 0;
    function redraw() { cancelAnimationFrame(raf); raf = requestAnimationFrame(() => { plate.innerHTML = CH.map({ base: DATA.basemap, points: pts, mode: L.kind, sources: L.kind === "pie" ? (L.sources || L.r.spec.sources) : null, extent: state.mapExt, valueLabel: L.tracer ? CH.isoLabel(L.tracer) : "", title: L.label, labels: state.mapLabels }); }); }
    const zoom = (f, fx = 0.5, fy = 0.5) => { // f < 1 zooms in; (fx, fy) = anchor as fraction of the map area
      const { k, u, cx, cy } = geom(); const hl = W / 2 / (k * u), ha = H / 2 / u;
      const ax = cx + (fx - 0.5) * 2 * hl, ay = cy - (fy - 0.5) * 2 * ha;
      const nhl = Math.min(40, Math.max(0.3, hl * f)), nha = nhl * (ha / hl);
      setView(ax - (fx - 0.5) * 2 * nhl, ay + (fy - 0.5) * 2 * nha, nhl, nha); redraw();
    };
    $("#mz-in").addEventListener("click", () => zoom(0.6)); $("#mz-out").addEventListener("click", () => zoom(1 / 0.6));
    $("#mz-reset").addEventListener("click", () => { state.mapExt = CH.mapExtent(pts); redraw(); });
    const frac = (e) => { const b = plate.getBoundingClientRect(); const sc = W / b.width; return [(e.clientX - b.left) * sc / W, (e.clientY - b.top) * sc / H]; };
    plate.addEventListener("wheel", (e) => { e.preventDefault(); const [fx, fy] = frac(e); if (fy <= 1) zoom(e.deltaY < 0 ? 0.8 : 1.25, fx, fy); }, { passive: false });
    let drag = null;
    plate.addEventListener("pointerdown", (e) => { drag = { x: e.clientX, y: e.clientY, ext: { ...state.mapExt } }; plate.setPointerCapture(e.pointerId); });
    plate.addEventListener("pointermove", (e) => {
      if (!drag) return; const b = plate.getBoundingClientRect(); const sc = W / b.width; state.mapExt = drag.ext; const { k, u } = geom();
      const dLon = -(e.clientX - drag.x) * sc / (k * u), dLat = (e.clientY - drag.y) * sc / u;
      state.mapExt = { lon0: drag.ext.lon0 + dLon, lon1: drag.ext.lon1 + dLon, lat0: drag.ext.lat0 + dLat, lat1: drag.ext.lat1 + dLat }; redraw();
    });
    const end = () => { drag = null; }; plate.addEventListener("pointerup", end); plate.addEventListener("pointercancel", end);
  }
  /** Static maps and tables for the saved report / workbook. */
  function mapExports() {
    if (!DATA.basemap || !state.wb) return [];
    return mapLayers().map((L) => { const pts = layerPoints(L); return pts.length ? { L, pts, svg: CH.map({ base: DATA.basemap, points: pts, mode: L.kind, sources: L.kind === "pie" ? (L.sources || L.r.spec.sources) : null, valueLabel: L.tracer ? CH.isoLabel(L.tracer) : "", title: L.label }), table: regionTable(L, pts) } : null; }).filter(Boolean);
  }

  // --------------------------------------------------------- exports
  function reportHtml() {
    const wb = state.wb; const cons = consumers(wb);
    const colorBy = ["region", "sample_type", "period", "date_bin", "sex"].find((k) => cons.some((r) => r[k]));
    const css = document.getElementById("report-css").textContent;
    let b = `<header><h1>동위원소 식단 기여도 베이지안 분석 보고서</h1><p class="meta">${esc(state.fileName)} · 생성 ${esc(state.runInfo.when)} · 실행길이 ${esc(state.runInfo.run.name)} · seed ${state.runInfo.seed} · dietmix ${D.VERSION} (MixSIAR 모형 구조, 브라우저판)</p></header>`;
    b += `<h2>1. 요약</h2><ul>${findings().map((t) => `<li>${t}</li>`).join("")}</ul>` + wb.issues.filter((i) => i.level !== "info").map((i) => `<div class="note ${i.level === "error" ? "err" : ""}">${esc(i.sample_id ? i.sample_id + ": " : "")}${esc(i.message)}</div>`).join("");
    const qc = wb.samples.filter((r) => r._qc || r._correction).map((r) => ({ "시료ID": r.sample_id, "역할": { consumer: "소비자", source: "식이원", exclude: "제외" }[r._role], "품질관리": r._qc, "보정": r._correction, "분석 사용": r._use ? "예" : "아니오" }));
    b += `<h2>2. 자료와 품질관리</h2><p class="meta">기준: C:N ${wb.settings.qc_cn_min}–${wb.settings.qc_cn_max}, 콜라겐 수율 ≥ ${wb.settings.qc_yield_min}% (식물 제외) · 처리: ${wb.settings.qc_action === "exclude" ? "제외" : "표시만"}</p>${table(qc)}<h3>소비자 기술통계</h3>${table(descriptives(wb), { nd: 2 })}`;
    if (Object.keys(wb.cal).length) b += `<h2>3. 방사성탄소연대 보정</h2>${figure(CH.dateRidges(wb.cal), "IntCal20 보정. 막대는 95.4% 최고밀도구간.")}${table(dateRows(wb), { nd: 2 })}`;
    b += `<h2>4. 식이원과 TDF</h2>${$("#check-body").querySelector(".grid2 > div:last-child table") ? $("#check-body").querySelector(".grid2 > div:last-child .tw").outerHTML : ""}${figure(CH.isospace(wb, cons, colorBy), "사각형: 식이원 평균 + TDF, 막대: ±1 SD")}`;
    if (state.polygon) b += `<p>혼합다각형 모의실험에서 다각형 안에 든 비율이 5% 미만인 소비자: ${state.polygon.filter((r) => r["판정"] === "밖(재검토)").length}명.</p>`;
    b += `<h2>5. 분석별 결과</h2>` + state.results.map((r) => analysisHtml(r, true)).join("");
    const maps = mapExports();
    if (maps.length) b += `<h2>6. 지도로 보는 지역 차이</h2>` + maps.map((m) => `<h3>${esc(m.L.label)}</h3>${figure(m.svg, "원 크기: 개체 수 · 점선: 좌표가 없어 지역 중심(대략)에 표시")}${table(m.table, { nd: m.L.kind === "pie" ? 3 : 2 })}`).join("");
    b += `<h2>${maps.length ? 7 : 6}. 모형 비교 (PSIS-LOO)</h2>` + (state.comparisons.map((c) => `<h3>${esc(c.label)} (n=${c.n})</h3>${table(c.table, { nd: 2 })}`).join("") || "<p>같은 개체를 공유하는 모형 쌍이 없습니다.</p>");
    const sec = maps.length ? 8 : 7;
    b += `<h2>${sec}. 방법 서술과 해석상 유의점</h2><div class="methods">${esc(methodsText())}</div><ul>${CAVEATS.map((c) => `<li>${esc(c)}</li>`).join("")}</ul><h3>참고문헌</h3><ol class="meta">${REFS.map((x) => `<li>${esc(x)}</li>`).join("")}</ol>`;
    b += `<h2>${sec + 1}. 재현 정보</h2>${table([{ "항목": "입력 파일", "값": state.fileName }, { "항목": "MCMC", "값": JSON.stringify(state.runInfo.run) }, { "항목": "seed", "값": String(state.runInfo.seed) }, { "항목": "소요 시간", "값": state.runInfo.seconds.toFixed(0) + "초" }, { "항목": "소프트웨어", "값": `dietmix ${D.VERSION} (browser)` }])}`;
    return `<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>식단 기여도 분석 보고서</title><style>${css}</style></head><body><main class="report">${b}</main></body></html>`;
  }
  function stripTags(s) { const d = document.createElement("div"); d.innerHTML = s; return d.textContent; }
  function workbookOut() {
    const X = window.XLSX; if (!X) throw new Error("엑셀 저장에는 SheetJS가 필요합니다(인터넷 연결).");
    const out = X.utils.book_new(); const used = new Set();
    const name = (n) => { let s = n.replace(/[\][:*?/\\]/g, "_").slice(0, 28) || "sheet", b = s, i = 2; while (used.has(s)) s = b.slice(0, 25) + "_" + i++; used.add(s); return s; };
    const add = (n, rows) => X.utils.book_append_sheet(out, X.utils.json_to_sheet(rows.length ? rows : [{ "-": "" }]), name(n));
    const wb = state.wb;
    add("요약", findings().map((t) => ({ "요약": stripTags(t) })));
    add("자료_QC", wb.samples.map((r) => { const o = {}; for (const [k, v] of Object.entries(r)) if (!k.startsWith("_")) o[k] = v; o["분석사용"] = r._use; o["품질관리"] = r._qc; o["보정"] = r._correction; return o; }));
    add("기술통계", descriptives(wb));
    if (Object.keys(wb.cal).length) add("연대보정", dateRows(wb));
    add("식이원_TDF", Object.values(wb.sources).map((s) => { const r = { "식이원": s.name, "유형": s.kind, n: s.n, "출처": s.origin, "TDF 출처": wb.tdfOrigin[s.name] }; for (const t of wb.tracers) Object.assign(r, { [`Mean_${t}`]: s.mean[t], [`SD_${t}`]: s.sd[t], [`TDF_Mean_${t}`]: wb.tdf[s.name][t][0], [`TDF_SD_${t}`]: wb.tdf[s.name][t][1] }); return r; }));
    if (state.polygon) add("혼합다각형", state.polygon);
    if (state.comparisons.length) add("모형비교_LOO", state.comparisons.flatMap((c) => c.table.map((t) => Object.assign({ "표본": c.label, n: c.n }, t))));
    for (const r of state.results) {
      if (r.error) continue;
      const aoa = [];
      for (const [k, rows] of Object.entries(r.tables)) { if (!rows.length) continue; aoa.push([`[${k}]`]); const cols = Object.keys(rows[0]); aoa.push(cols); for (const row of rows) aoa.push(cols.map((c) => row[c])); aoa.push([]); }
      X.utils.book_append_sheet(out, X.utils.aoa_to_sheet(aoa), name(r.plan.name));
    }
    const dens = state.results.filter((r) => !r.error).flatMap((r) => CH.densityRows({ [r.glabel]: r.global }, r.spec.sources, r.spec.alpha).map((row) => Object.assign({ "분석": r.plan.name }, row)));
    if (dens.length) add("사전사후_밀도", dens);
    const indRows = state.results.filter((r) => !r.error && r.isIndividual).flatMap((r) => r.tables.individual.map((row) => Object.assign({ "분석": r.plan.name }, row)));
    if (indRows.length) add("개체별_식단", indRows);
    const maps = mapExports();
    if (maps.length) add("지도_지역비교", maps.flatMap((m) => m.table.map((row) => Object.assign({ "지도": m.L.label }, row))));
    add("방법", [{ "방법 서술": methodsText() }]);
    return new Blob([X.write(out, { type: "array", bookType: "xlsx", compression: true })], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
  }
  /** Prior/posterior density curves of the base level, compact: {x, level, prior: {source: [..]}, posterior: {source: [..]}}. */
  function densityJson(r) {
    const rows = CH.densityRows({ [r.glabel]: r.global }, r.spec.sources, r.spec.alpha); const o = { x: [], level: r.glabel, alpha: r.spec.alpha, prior: {}, posterior: {} };
    for (const row of rows) { const s = row["식이원"]; if (s === r.spec.sources[0]) o.x.push(row["기여도 x"]); (o.prior[s] = o.prior[s] || []).push(+row["사전밀도"].toPrecision(5)); (o.posterior[s] = o.posterior[s] || []).push(+row["사후밀도"].toPrecision(5)); }
    return o;
  }
  function summaryJson() {
    const wb = state.wb;
    return JSON.stringify({ input: state.fileName, tracers: wb.tracers, sources: Object.keys(wb.sources), settings: wb.settings, issues: wb.issues, findings: findings().map(stripTags), methods: methodsText(),
      comparisons: state.comparisons, run: state.runInfo,
      analyses: state.results.map((r) => r.error ? { name: r.plan.name, ok: false, error: r.error } : { name: r.plan.name, ok: true, n: r.ids.length, looic: r.loo.looic, se_looic: r.loo.se_looic, notes: r.notes,
        factors: r.spec.factors.map((x) => ({ name: x.name, random: x.random, levels: x.labels })), continuous: r.spec.continuous ? r.spec.continuous.name : null,
        tables: Object.fromEntries(Object.entries(r.tables).filter(([k]) => k !== "individual" && k !== "diagnostics")),
        density: densityJson(r) }) }, null, 1);
  }
  const base = () => (state.fileName || "diet").replace(/\.[^.]+$/, "");

  // --------------------------------------------------------- template
  function templateBook(example) {
    const X = window.XLSX; if (!X) throw new Error("엑셀 저장에는 SheetJS가 필요합니다(인터넷 연결).");
    const out = X.utils.book_new();
    if (example) for (const [n, rows] of Object.entries(DATA.example)) X.utils.book_append_sheet(out, X.utils.json_to_sheet(rows.length ? rows : [{}], { header: (DATA.template[n] || [[]])[0] }), n);
    else for (const [n, aoa] of Object.entries(DATA.template)) X.utils.book_append_sheet(out, X.utils.aoa_to_sheet(aoa), n);
    return new Blob([X.write(out, { type: "array", bookType: "xlsx", compression: true })]);
  }

  // --------------------------------------------------------- wire up
  function init() {
    const inp = $("#file-input");
    inp.addEventListener("change", async () => { const fl = inp.files[0]; if (!fl) return; try { loadSheets(await readFile(fl), fl.name, false); } catch (e) { toast(e.message, "err"); } inp.value = ""; });
    const dz = $("#drop");
    ["dragover", "dragenter"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("over"); }));
    ["dragleave", "drop"].forEach((ev) => dz.addEventListener(ev, () => dz.classList.remove("over")));
    dz.addEventListener("drop", async (e) => { e.preventDefault(); const fl = e.dataTransfer.files[0]; if (fl) { try { loadSheets(await readFile(fl), fl.name, false); } catch (err) { toast(err.message, "err"); } } });
    $("#btn-example").addEventListener("click", () => loadSheets(JSON.parse(JSON.stringify(DATA.example)), "diet_mixing_example.xlsx", true));
    $("#btn-template").addEventListener("click", async () => { try { await saveFile("diet_mixing_template.xlsx", templateBook(false)); } catch (e) { toast(e.message, "err"); } });
    $("#btn-example-xlsx").addEventListener("click", async () => { try { await saveFile("diet_mixing_example.xlsx", templateBook(true)); } catch (e) { toast(e.message, "err"); } });
    $("#dl-report").addEventListener("click", () => saveFile(`${base()}_diet_report.html`, reportHtml(), "text/html"));
    $("#dl-xlsx").addEventListener("click", async () => { try { await saveFile(`${base()}_diet_results.xlsx`, workbookOut()); } catch (e) { toast(e.message, "err"); } });
    $("#dl-json").addEventListener("click", () => saveFile(`${base()}_diet_summary.json`, summaryJson(), "application/json"));
    if (DATA.initial) loadSheets(JSON.parse(JSON.stringify(DATA.initial.sheets)), DATA.initial.name, false);
    else loadSheets(JSON.parse(JSON.stringify(DATA.example)), "diet_mixing_example.xlsx", true);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
