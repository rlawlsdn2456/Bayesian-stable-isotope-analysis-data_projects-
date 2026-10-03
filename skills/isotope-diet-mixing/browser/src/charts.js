/* SVG chart builders. Every chart returns an SVG string styled through CSS
 * custom properties (--ink, --ink2, --muted, --grid, --axis, --surface,
 * --s1..--s8) so it follows the page theme and can be pasted into reports. */
(function (root) {
  "use strict";
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const f2 = (v) => (Number.isFinite(v) ? v.toFixed(2) : "–");
  const series = (i) => `var(--s${(i % 8) + 1})`;
  const ISO = { d13C: "δ¹³C (‰)", d15N: "δ¹⁵N (‰)", d34S: "δ³⁴S (‰)", d18O: "δ¹⁸O (‰)", d2H: "δ²H (‰)" };
  const isoLabel = (t) => ISO[t] || t;

  function niceTicks(lo, hi, n = 5) {
    if (!(hi > lo)) { hi = lo + 1; }
    const span = hi - lo; const step0 = span / n; const mag = Math.pow(10, Math.floor(Math.log10(step0)));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= n + 0.5) || 10 * mag;
    const out = []; for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10));
    return out;
  }
  const textW = (str, size = 11) => [...String(str)].reduce((a, c) => a + (c.charCodeAt(0) > 0x2e80 ? 1.05 : 0.6) * size, 0);
  const scale = (d0, d1, r0, r1) => (v) => r0 + (v - d0) / (d1 - d0) * (r1 - r0);
  function svgOpen(w, h, title) {
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" role="img" aria-label="${esc(title)}" class="chart" style="font-family:inherit">`;
  }
  const text = (x, y, s, o = {}) => `<text x="${x}" y="${y}" fill="${o.fill || "var(--ink2)"}" font-size="${o.size || 11}" text-anchor="${o.anchor || "start"}"${o.weight ? ` font-weight="${o.weight}"` : ""}${o.baseline ? ` dominant-baseline="${o.baseline}"` : ""}${o.rotate ? ` transform="rotate(${o.rotate} ${x} ${y})"` : ""}>${esc(s)}</text>`;

  function legend(items, x, y, maxW) {
    let cx = x, cy = y, out = "";
    for (const it of items) {
      const w = 22 + textW(it.label, 11);
      if (cx + w > x + maxW) { cx = x; cy += 18; }
      out += `<circle cx="${cx + 5}" cy="${cy - 4}" r="5" fill="${it.color}"/>` + text(cx + 14, cy, it.label, { fill: "var(--ink2)", size: 11 });
      cx += w + 10;
    }
    return { svg: out, bottom: cy + 8 };
  }

  /** Biplot of consumers and TDF-corrected sources (mean ± 1 SD). */
  function isospace(wb, consumers, colorBy, tx = 0, ty = 1) {
    const tr = wb.tracers; const a = tr[tx], b = tr[ty];
    const W = 640, H = 460, L = 56, R = 20, T = 34, B = 50;
    const src = Object.keys(wb.sources).map((n) => {
      const s = wb.sources[n];
      return { n, x: s.mean[a] + wb.tdf[n][a][0], y: s.mean[b] + wb.tdf[n][b][0], sx: Math.hypot(s.sd[a], wb.tdf[n][a][1]), sy: Math.hypot(s.sd[b], wb.tdf[n][b][1]) };
    });
    const xs = consumers.map((r) => r[a]).concat(src.flatMap((s) => [s.x - s.sx, s.x + s.sx]));
    const ys = consumers.map((r) => r[b]).concat(src.flatMap((s) => [s.y - s.sy, s.y + s.sy]));
    const xpad = (Math.max(...xs) - Math.min(...xs)) * 0.08, ypad = (Math.max(...ys) - Math.min(...ys)) * 0.08;
    const x0 = Math.min(...xs) - xpad, x1 = Math.max(...xs) + xpad, y0 = Math.min(...ys) - ypad, y1 = Math.max(...ys) + ypad;
    const X = scale(x0, x1, L, W - R), Y = scale(y0, y1, H - B, T);
    let g = svgOpen(W, H, "동위원소 공간");
    for (const t of niceTicks(x0, x1)) g += `<line x1="${X(t)}" x2="${X(t)}" y1="${T}" y2="${H - B}" stroke="var(--grid)"/>` + text(X(t), H - B + 16, t, { anchor: "middle", fill: "var(--muted)" });
    for (const t of niceTicks(y0, y1)) g += `<line x1="${L}" x2="${W - R}" y1="${Y(t)}" y2="${Y(t)}" stroke="var(--grid)"/>` + text(L - 8, Y(t) + 4, t, { anchor: "end", fill: "var(--muted)" });
    g += `<line x1="${L}" x2="${W - R}" y1="${H - B}" y2="${H - B}" stroke="var(--axis)"/>`;
    g += text((L + W - R) / 2, H - 12, isoLabel(a), { anchor: "middle" }) + text(16, (T + H - B) / 2, isoLabel(b), { anchor: "middle", rotate: -90 });
    const groups = colorBy ? [...new Set(consumers.map((r) => String(r[colorBy] || "(미기재)")))].sort(root.DietMix ? root.DietMix.cmpStr : undefined).slice(0, 8) : ["소비자"];
    const gi = (r) => (colorBy ? groups.indexOf(String(r[colorBy] || "(미기재)")) : 0);
    for (const s of src) {
      g += `<g><title>${esc(s.n)}: ${f2(s.x)}, ${f2(s.y)} (TDF 포함, ±1 SD ${f2(s.sx)}, ${f2(s.sy)})</title>` +
        `<line x1="${X(s.x - s.sx)}" x2="${X(s.x + s.sx)}" y1="${Y(s.y)}" y2="${Y(s.y)}" stroke="var(--ink2)" stroke-width="1.5"/>` +
        `<line x1="${X(s.x)}" x2="${X(s.x)}" y1="${Y(s.y - s.sy)}" y2="${Y(s.y + s.sy)}" stroke="var(--ink2)" stroke-width="1.5"/>` +
        `<rect x="${X(s.x) - 5}" y="${Y(s.y) - 5}" width="10" height="10" fill="var(--ink2)"/></g>`;
    }
    const cx = src.reduce((t, s) => t + s.x, 0) / src.length, cy = src.reduce((t, s) => t + s.y, 0) / src.length;
    for (const s of src) {
      const dx = s.x >= cx ? 1 : -1, dy = s.y >= cy ? -1 : 1;
      g += text(X(s.x) + 9 * dx, Y(s.y) + (dy < 0 ? -8 : 16), s.n, { anchor: dx > 0 ? "start" : "end", fill: "var(--ink)", weight: 600, size: 12 });
    }
    for (const r of consumers) {
      const i = gi(r); if (i < 0) continue;
      g += `<circle cx="${X(r[a]).toFixed(1)}" cy="${Y(r[b]).toFixed(1)}" r="4.5" fill="${series(i)}" stroke="var(--surface)" stroke-width="1.5"><title>${esc(r.sample_id)}: ${f2(r[a])}, ${f2(r[b])}${colorBy ? " · " + esc(r[colorBy] || "") : ""}</title></circle>`;
    }
    const lg = legend(groups.map((grp, i) => ({ label: `${grp} (n=${consumers.filter((r) => gi(r) === i).length})`, color: series(i) })), L, 18, W - L - R);
    g += lg.svg + "</svg>";
    return g;
  }

  /** Posterior intervals: one panel per source, one row per level. named: {label: [Float64Array(K)]} */
  function intervals(named, sources, title) {
    const labs = Object.keys(named); const K = sources.length;
    const labW = Math.min(220, 24 + Math.max(...labs.map((l) => textW(l))));
    const panelW = 190, gap = 18, rowH = 26, T = 46, B = 40;
    const W = labW + K * (panelW + gap), H = T + labs.length * rowH + B;
    let g = svgOpen(W, H, title) + text(0, 16, title, { fill: "var(--ink)", weight: 600, size: 13 });
    sources.forEach((s, k) => {
      const x0 = labW + k * (panelW + gap); const X = scale(0, 1, x0, x0 + panelW);
      g += text(x0, T - 10, s, { fill: "var(--ink)", weight: 600, size: 12 });
      for (const t of [0, 0.5, 1]) g += `<line x1="${X(t)}" x2="${X(t)}" y1="${T - 2}" y2="${T + labs.length * rowH}" stroke="var(--grid)"/>` + text(X(t), T + labs.length * rowH + 16, t, { anchor: "middle", fill: "var(--muted)", size: 10 });
      labs.forEach((lab, i) => {
        const v = Float64Array.from(named[lab], (p) => p[k]).sort();
        const q = [0.025, 0.25, 0.5, 0.75, 0.975].map((p) => root.DietMix.quantile(v, p));
        const y = T + i * rowH + rowH / 2; const c = series(i);
        g += `<g><title>${esc(lab)} · ${esc(s)}: 중앙값 ${f2(q[2])}, 50% ${f2(q[1])}–${f2(q[3])}, 95% ${f2(q[0])}–${f2(q[4])}</title>` +
          `<line x1="${X(q[0])}" x2="${X(q[4])}" y1="${y}" y2="${y}" stroke="${c}" stroke-width="1.5" stroke-linecap="round"/>` +
          `<line x1="${X(q[1])}" x2="${X(q[3])}" y1="${y}" y2="${y}" stroke="${c}" stroke-width="6" stroke-linecap="round"/>` +
          `<circle cx="${X(q[2])}" cy="${y}" r="4.5" fill="${c}" stroke="var(--surface)" stroke-width="2"/>` +
          `<rect x="${x0}" y="${y - rowH / 2}" width="${panelW}" height="${rowH}" fill="transparent"/></g>`;
      });
    });
    labs.forEach((lab, i) => { g += text(labW - 10, T + i * rowH + rowH / 2 + 4, lab, { anchor: "end", fill: "var(--ink2)" }); });
    g += text(labW, H - 6, "점: 중앙값 · 굵은 막대: 50% · 가는 막대: 95% 신용구간", { fill: "var(--muted)", size: 10.5 });
    return g + "</svg>";
  }

  /** Forest plot of level contrasts. */
  function forest(rows, title) {
    if (!rows.length) return "";
    const lab = (r) => `${r["수준 A"]} − ${r["수준 B"]} · ${r["식이원"]}`;
    const labW = Math.min(330, 20 + Math.max(...rows.map((r) => textW(lab(r), 10.5))));
    const W = labW + 360 + 90, rowH = 22, T = 34, B = 40, H = T + rows.length * rowH + B;
    const lim = Math.max(0.1, ...rows.map((r) => Math.max(Math.abs(r["95% 하한"]), Math.abs(r["95% 상한"])))) * 1.05;
    const X = scale(-lim, lim, labW, labW + 360);
    let g = svgOpen(W, H, title) + text(0, 16, title, { fill: "var(--ink)", weight: 600, size: 13 });
    for (const t of niceTicks(-lim, lim, 6)) g += `<line x1="${X(t)}" x2="${X(t)}" y1="${T - 4}" y2="${T + rows.length * rowH}" stroke="var(--grid)"/>` + text(X(t), T + rows.length * rowH + 16, t, { anchor: "middle", fill: "var(--muted)", size: 10 });
    g += `<line x1="${X(0)}" x2="${X(0)}" y1="${T - 4}" y2="${T + rows.length * rowH}" stroke="var(--ink2)"/>`;
    rows.forEach((r, i) => {
      const y = T + i * rowH + rowH / 2; const p = r["P(A>B)"]; const strong = p >= 0.95 || p <= 0.05; const c = strong ? "var(--s1)" : "var(--muted)";
      g += text(labW - 10, y + 4, lab(r), { anchor: "end", size: 10.5 });
      g += `<g><title>${esc(lab(r))}: ${f2(r["차이(A−B) 중앙값"])} (95% ${f2(r["95% 하한"])}–${f2(r["95% 상한"])}), P(A>B)=${f2(p)}</title>` +
        `<line x1="${X(r["95% 하한"])}" x2="${X(r["95% 상한"])}" y1="${y}" y2="${y}" stroke="${c}" stroke-width="1.8" stroke-linecap="round"/>` +
        `<circle cx="${X(r["차이(A−B) 중앙값"])}" cy="${y}" r="4.5" fill="${c}" stroke="var(--surface)" stroke-width="2"/></g>`;
      g += text(labW + 370, y + 4, `P(A>B)=${f2(p)}`, { size: 10.5 });
    });
    g += text(labW, H - 6, "기여도 차이 (A − B), 95% 신용구간 · 파란색: 사후확률 ≥0.95 또는 ≤0.05", { fill: "var(--muted)", size: 10.5 });
    return g + "</svg>";
  }

  /** Continuous-effect ribbons, one small panel per source. curve: {grid, bands[G][K][lo,med,hi]} */
  function ribbons(curve, sources, xlabel, isBp, observed, title, fmt) {
    const fx = fmt || (isBp ? root.DietMix.bpToCal : (v) => v);
    const K = sources.length, cols = Math.min(K, 4), rowsN = Math.ceil(K / cols);
    const pw = 190, ph = 140, gx = 26, gy = 46, L = 40, T = 40;
    const W = L + cols * (pw + gx), H = T + rowsN * (ph + gy) + 20;
    const lo = Math.min(...curve.grid), hi = Math.max(...curve.grid);
    let g = svgOpen(W, H, title) + text(0, 16, title, { fill: "var(--ink)", weight: 600, size: 13 });
    sources.forEach((s, k) => {
      const ox = L + (k % cols) * (pw + gx), oy = T + Math.floor(k / cols) * (ph + gy);
      const X = isBp ? scale(hi, lo, ox, ox + pw) : scale(lo, hi, ox, ox + pw); const Y = scale(0, 1, oy + ph, oy);
      g += text(ox, oy - 8, s, { fill: "var(--ink)", weight: 600, size: 12 });
      for (const t of [0, 0.5, 1]) g += `<line x1="${ox}" x2="${ox + pw}" y1="${Y(t)}" y2="${Y(t)}" stroke="var(--grid)"/>` + text(ox - 6, Y(t) + 4, t, { anchor: "end", fill: "var(--muted)", size: 10 });
      const up = curve.grid.map((x, i) => `${X(x).toFixed(1)},${Y(curve.bands[i][k][2]).toFixed(1)}`);
      const dn = curve.grid.map((x, i) => `${X(x).toFixed(1)},${Y(curve.bands[i][k][0]).toFixed(1)}`).reverse();
      g += `<polygon points="${up.concat(dn).join(" ")}" fill="${series(k)}" fill-opacity="0.14"/>`;
      g += `<polyline points="${curve.grid.map((x, i) => `${X(x).toFixed(1)},${Y(curve.bands[i][k][1]).toFixed(1)}`).join(" ")}" fill="none" stroke="${series(k)}" stroke-width="2" stroke-linejoin="round"/>`;
      for (const v of observed || []) g += `<line x1="${X(v).toFixed(1)}" x2="${X(v).toFixed(1)}" y1="${oy + ph}" y2="${oy + ph + 5}" stroke="var(--muted)"/>`;
      const ticks = niceTicks(lo, hi, 3);
      for (const t of ticks) g += text(X(t), oy + ph + 18, fx(t), { anchor: "middle", fill: "var(--muted)", size: 9.5 });
      const last = curve.bands.length - 1; const endX = X(curve.grid[isBp ? 0 : last]);
      g += `<g><title>${esc(s)}: ${esc(xlabel)} ${isBp ? fx(curve.grid[last]) : fmt ? fx(curve.grid[0]) : f2(curve.grid[0])} → ${isBp ? fx(curve.grid[0]) : fmt ? fx(curve.grid[last]) : f2(curve.grid[last])}: 중앙값 ${f2(curve.bands[isBp ? last : 0][k][1])} → ${f2(curve.bands[isBp ? 0 : last][k][1])}</title><circle cx="${endX}" cy="${Y(curve.bands[isBp ? 0 : last][k][1])}" r="4" fill="${series(k)}" stroke="var(--surface)" stroke-width="2"/></g>`;
    });
    g += text(L, H - 4, `${xlabel}${isBp ? " (왼쪽이 이른 시기)" : ""} · 선: 사후 중앙값 · 음영: 95% 신용구간 · 눈금: 관측값`, { fill: "var(--muted)", size: 10.5 });
    return g + "</svg>";
  }

  /** Calibrated date densities (ridges), oldest at top. */
  function dateRidges(cal, maxN = 40) {
    const items = Object.values(cal).sort((a, b) => b.median - a.median).slice(0, maxN);
    if (!items.length) return "";
    const W = 700, rowH = 20, T = 30, B = 44, L = 10, R = 140, H = T + items.length * rowH + B;
    const hi = Math.max(...items.map((c) => c.grid[c.grid.length - 1])) + 20, lo = Math.min(...items.map((c) => c.grid[0])) - 20;
    const X = scale(hi, lo, L, W - R);
    let g = svgOpen(W, H, "방사성탄소연대 보정") + text(0, 16, "방사성탄소연대 보정 확률분포 (IntCal20)", { fill: "var(--ink)", weight: 600, size: 13 });
    for (const t of niceTicks(lo, hi, 6)) g += `<line x1="${X(t)}" x2="${X(t)}" y1="${T}" y2="${T + items.length * rowH}" stroke="var(--grid)"/>` + text(X(t), T + items.length * rowH + 16, root.DietMix.bpToCal(t), { anchor: "middle", fill: "var(--muted)", size: 10 });
    items.forEach((c, i) => {
      const base = T + (i + 1) * rowH - 3; const pm = Math.max(...c.prob); const step = Math.max(1, Math.floor(c.grid.length / 80));
      const pts = []; for (let t = 0; t < c.grid.length; t += step) pts.push(`${X(c.grid[t]).toFixed(1)},${(base - c.prob[t] / pm * (rowH - 4)).toFixed(1)}`);
      g += `<g><title>${esc(c.sample_id)}: ${c.age}±${c.error} BP → 95.4% ${esc(root.DietMix.formatRanges(c.hpd95))}</title>` +
        `<polygon points="${X(c.grid[0]).toFixed(1)},${base} ${pts.join(" ")} ${X(c.grid[c.grid.length - 1]).toFixed(1)},${base}" fill="var(--s1)" fill-opacity="0.25" stroke="var(--s1)" stroke-width="1"/>`;
      for (const [a, b] of c.hpd95) g += `<line x1="${X(a)}" x2="${X(b)}" y1="${base + 2}" y2="${base + 2}" stroke="var(--ink2)" stroke-width="2"/>`;
      g += `</g>` + text(W - R + 8, base - 2, `${c.sample_id}  ${c.age}±${c.error}`, { size: 10.5 });
    });
    g += text(L, H - 6, "막대: 95.4% 최고밀도구간", { fill: "var(--muted)", size: 10.5 });
    return g + "</svg>";
  }

  /** Stacked bars of individual expected diets (posterior medians, renormalised). */
  function individuals(ids, ind, sources, title) {
    const n = ids.length, rowH = 14, labW = 70, W = 640, T = 50, H = T + n * rowH + 30; const pw = W - labW - 10;
    let g = svgOpen(W, H, title) + text(0, 16, title, { fill: "var(--ink)", weight: 600, size: 13 });
    g += legend(sources.map((s, k) => ({ label: s, color: series(k) })), labW, 36, pw).svg;
    const med = ind.map((r) => { const m = r.map((q) => q[1]); const s = m.reduce((a, b) => a + b, 0); return m.map((v) => v / s); });
    const order = med.map((_, i) => i).sort((a, b) => med[b][0] - med[a][0]);
    order.forEach((i, r) => {
      let x = labW; const y = T + r * rowH;
      g += text(labW - 6, y + rowH - 3, ids[i], { anchor: "end", size: 9.5 });
      med[i].forEach((v, k) => { const w = v * pw; g += `<rect x="${x.toFixed(1)}" y="${y + 1}" width="${Math.max(0, w - 1).toFixed(1)}" height="${rowH - 2}" fill="${series(k)}"><title>${esc(ids[i])} · ${esc(sources[k])}: ${f2(v)}</title></rect>`; x += w; });
    });
    return g + "</svg>";
  }


  // ------------------------------------------------------------ v0.3 charts
  function lgamma(x) { // Lanczos
    const g = 7, c = [0.99999999999980993, 676.5203681218851, -1259.1392167224028, 771.32342877765313, -176.61502916214059, 12.507343278686905, -0.13857109526572012, 9.9843695780195716e-6, 1.5056327351493116e-7];
    if (x < 0.5) return Math.log(Math.PI / Math.abs(Math.sin(Math.PI * x))) - lgamma(1 - x);
    x -= 1; let a = c[0]; const t = x + g + 0.5; for (let i = 1; i < 9; i++) a += c[i] / (x + i);
    return 0.5 * Math.log(2 * Math.PI) + (x + 0.5) * Math.log(t) - t + Math.log(a);
  }
  const betaPdf = (x, a, b) => Math.exp((a - 1) * Math.log(x) + (b - 1) * Math.log(1 - x) + lgamma(a + b) - lgamma(a) - lgamma(b));
  /** Reflected Gaussian KDE on [0, 1]. */
  function kde01(v, grid) {
    const n = v.length; const m = v.reduce((a, b) => a + b, 0) / n; const sdv = Math.sqrt(v.reduce((a, b) => a + (b - m) ** 2, 0) / Math.max(1, n - 1));
    const h = Math.max(0.004, 1.06 * sdv * Math.pow(n, -0.2));
    const bins = 400, hist = new Float64Array(bins); for (const x of v) hist[Math.min(bins - 1, Math.max(0, Math.floor(x * bins)))]++;
    return grid.map((x) => { let s = 0; for (let b = 0; b < bins; b++) { if (!hist[b]) continue; const c = (b + 0.5) / bins; for (const y of [c, -c, 2 - c]) { const u = (x - y) / h; if (u > -5 && u < 5) s += hist[b] * Math.exp(-0.5 * u * u); } } return s / (n * h * Math.sqrt(2 * Math.PI)); });
  }

  const DENS_GRID = Array.from({ length: 121 }, (_, i) => 0.002 + 0.996 * i / 120);
  /** Density values behind priorPost: one row per grid point x source x level (prior Beta pdf, posterior reflected KDE). */
  function densityRows(named, sources, alpha, grid = DENS_GRID) {
    const A = alpha.reduce((a, b) => a + b, 0), rows = [];
    for (const lab of Object.keys(named)) sources.forEach((s, k) => {
      const post = kde01(Array.from(named[lab], (p) => p[k]), grid);
      grid.forEach((x, i) => rows.push({ "수준": lab, "식이원": s, "기여도 x": +x.toFixed(4), "사전밀도": betaPdf(x, alpha[k], A - alpha[k]), "사후밀도": post[i] }));
    });
    return rows;
  }
  /** Prior (Dirichlet marginal Beta) vs posterior densities, one panel per source. named: {label: [Float64Array(K)]} */
  function priorPost(named, sources, alpha, title) {
    const K = sources.length, cols = Math.min(K, 3), rowsN = Math.ceil(K / cols);
    const pw = 220, ph = 130, gx = 44, gy = 56, L = 40, T = 64;
    const W = L + cols * (pw + gx), H = T + rowsN * (ph + gy) + 10;
    const labs = Object.keys(named).slice(0, 8); const A = alpha.reduce((a, b) => a + b, 0);
    const grid = DENS_GRID;
    let g = svgOpen(W, H, title) + text(0, 16, title, { fill: "var(--ink)", weight: 600, size: 13 });
    g += legend([{ label: `사전분포 Dirichlet(α) 주변분포`, color: "var(--muted)" }].concat(labs.map((l, i) => ({ label: `사후: ${l}`, color: series(i) }))), 0, 40, W).svg;
    sources.forEach((s, k) => {
      const ox = L + (k % cols) * (pw + gx), oy = T + 12 + Math.floor(k / cols) * (ph + gy);
      const prior = grid.map((x) => betaPdf(x, alpha[k], A - alpha[k]));
      const posts = labs.map((lab) => kde01(Array.from(named[lab], (p) => p[k]), grid));
      const ymax = Math.max(1e-9, ...posts.flat(), ...prior.filter(Number.isFinite).map((v) => Math.min(v, 12))) * 1.08;
      const X = scale(0, 1, ox, ox + pw), Y = scale(0, ymax, oy + ph, oy);
      g += text(ox, oy - 8, s, { fill: "var(--ink)", weight: 600, size: 12 });
      g += `<line x1="${ox}" x2="${ox + pw}" y1="${oy + ph}" y2="${oy + ph}" stroke="var(--axis)"/><line x1="${ox}" x2="${ox}" y1="${oy}" y2="${oy + ph}" stroke="var(--axis)"/>`;
      const ys = niceTicks(0, ymax, 4).filter((t) => t <= ymax);
      for (const t of ys) g += `<line x1="${ox - 3}" x2="${ox}" y1="${Y(t)}" y2="${Y(t)}" stroke="var(--axis)"/>` + text(ox - 5, Y(t) + 3.5, +t.toFixed(2), { anchor: "end", fill: "var(--muted)", size: 9 });
      for (const t of [0, 0.25, 0.5, 0.75, 1]) g += `<line x1="${X(t)}" x2="${X(t)}" y1="${oy}" y2="${oy + ph}" stroke="var(--grid)"/>` + text(X(t), oy + ph + 14, t, { anchor: "middle", fill: "var(--muted)", size: 9.5 });
      const line = (ys) => grid.map((x, i) => `${X(x).toFixed(1)},${Y(Math.min(ys[i], ymax)).toFixed(1)}`).join(" ");
      g += `<polyline points="${line(prior)}" fill="none" stroke="var(--muted)" stroke-width="1.6" stroke-dasharray="5 4"/>`;
      posts.forEach((ys, i) => {
        const col = Float64Array.from(named[labs[i]], (p) => p[k]).sort(); const med = col[Math.floor(col.length / 2)];
        g += `<polygon points="${X(0)},${Y(0)} ${line(ys)} ${X(1)},${Y(0)}" fill="${series(i)}" fill-opacity="${labs.length > 1 ? 0.08 : 0.18}"/>`;
        g += `<g><title>${esc(labs[i])} · ${esc(s)}: 사후 중앙값 ${f2(med)} (사전 평균 ${f2(alpha[k] / A)})</title><polyline points="${line(ys)}" fill="none" stroke="${series(i)}" stroke-width="2"/></g>`;
        g += `<line x1="${X(med)}" x2="${X(med)}" y1="${oy}" y2="${oy + ph}" stroke="${series(i)}" stroke-width="1" stroke-dasharray="2 2"/>`;
      });
    });
    g += text(0, H - 4, "x축: 식단 기여도 비율, y축: 확률밀도 · 점선(회색): 사전분포 · 실선: 사후분포(KDE), 세로 점선: 사후 중앙값", { fill: "var(--muted)", size: 10.5 });
    return g + "</svg>";
  }

  /** Pairs plot of posterior proportions: scatter below, histogram on the diagonal, correlation above. */
  function pairs(draws, sources, title) {
    const K = sources.length, c = K > 5 ? 92 : 112, L = 70, T = 34;
    const W = L + K * c + 10, H = T + K * c + 30;
    const step = Math.max(1, Math.floor(draws.length / 350)); const sub = draws.filter((_, i) => i % step === 0);
    let g = svgOpen(W, H, title) + text(0, 16, title, { fill: "var(--ink)", weight: 600, size: 13 });
    const colv = (k) => draws.map((p) => p[k]);
    const cor = (a, b) => { const n = a.length; const ma = a.reduce((x, y) => x + y, 0) / n, mb = b.reduce((x, y) => x + y, 0) / n; let sab = 0, sa = 0, sb = 0; for (let i = 0; i < n; i++) { sab += (a[i] - ma) * (b[i] - mb); sa += (a[i] - ma) ** 2; sb += (b[i] - mb) ** 2; } return sab / Math.sqrt(sa * sb || 1); };
    const cols = sources.map((_, k) => colv(k));
    for (let r = 0; r < K; r++) for (let q = 0; q < K; q++) {
      const ox = L + q * c, oy = T + r * c; const X = scale(0, 1, ox + 4, ox + c - 4), Y = scale(0, 1, oy + c - 4, oy + 4);
      g += `<rect x="${ox}" y="${oy}" width="${c}" height="${c}" fill="none" stroke="var(--grid)"/>`;
      if (r === q) {
        const nb = 24, h = new Array(nb).fill(0); for (const v of cols[q]) h[Math.min(nb - 1, Math.floor(v * nb))]++;
        const hm = Math.max(...h); h.forEach((v, b) => { const x0 = X(b / nb), x1 = X((b + 1) / nb); const y = oy + c - 4 - (v / hm) * (c - 10); g += `<rect x="${x0.toFixed(1)}" y="${y.toFixed(1)}" width="${Math.max(0.5, x1 - x0 - 0.5).toFixed(1)}" height="${(oy + c - 4 - y).toFixed(1)}" fill="${series(q)}" fill-opacity="0.75"/>`; });
      } else if (r > q) {
        for (const p of sub) g += `<circle cx="${X(p[q]).toFixed(1)}" cy="${Y(p[r]).toFixed(1)}" r="1.3" fill="var(--ink2)" fill-opacity="0.35"/>`;
      } else {
        const rho = cor(cols[q], cols[r]);
        g += `<rect x="${ox + 1}" y="${oy + 1}" width="${c - 2}" height="${c - 2}" fill="${rho < 0 ? "var(--s8)" : "var(--s1)"}" fill-opacity="${(Math.abs(rho) * 0.35).toFixed(2)}"/>`;
        g += text(ox + c / 2, oy + c / 2 + 6, rho.toFixed(2), { anchor: "middle", size: 10 + Math.abs(rho) * 8, fill: "var(--ink)", weight: 600 });
      }
    }
    sources.forEach((s, k) => {
      g += text(L - 6, T + k * c + c / 2 + 4, s.length > 9 ? s.slice(0, 8) + "…" : s, { anchor: "end", size: 10.5 });
      g += text(L + k * c + c / 2, T + K * c + 16, s.length > 12 ? s.slice(0, 11) + "…" : s, { anchor: "middle", size: 10.5 });
    });
    return g + text(0, H - 2, "아래: 사후표본 산점도 · 대각선: 분포 · 위: 상관계수(빨강=음의 상관: 동위원소로 구별이 어려운 쌍)", { fill: "var(--muted)", size: 10.5 }) + "</svg>";
  }

  /** One stacked column per individual (posterior medians), grouped. items: [{id, group, med:[K], lo?, hi?}] */
  function indivColumns(items, sources, title) {
    const byG = {}; for (const it of items) (byG[it.group || "(미기재)"] = byG[it.group || "(미기재)"] || []).push(it);
    const groups = Object.keys(byG).sort(root.DietMix ? root.DietMix.cmpStr : undefined);
    for (const k of groups) byG[k].sort((a, b) => b.med[0] - a.med[0]);
    const n = items.length, gap = 6; const bw = Math.max(3, Math.min(16, Math.floor(1100 / Math.max(1, n))));
    const L = 40, T = 58, ph = 220, B = 96;
    const W = Math.max(520, L + n * bw + groups.length * gap + 20), H = T + ph + B;
    const Y = scale(0, 1, T + ph, T);
    let g = svgOpen(W, H, title) + text(0, 16, title, { fill: "var(--ink)", weight: 600, size: 13 });
    g += legend(sources.map((s, k) => ({ label: s, color: series(k) })), 0, 40, Math.min(W, 900)).svg;
    for (const t of [0, 0.25, 0.5, 0.75, 1]) g += `<line x1="${L}" x2="${W - 10}" y1="${Y(t)}" y2="${Y(t)}" stroke="var(--grid)"/>` + text(L - 6, Y(t) + 4, t, { anchor: "end", fill: "var(--muted)", size: 9.5 });
    let x = L;
    for (const grp of groups) {
      const x0 = x;
      for (const it of byG[grp]) {
        const tot = it.med.reduce((a, b) => a + b, 0) || 1; let y = T + ph;
        g += `<g><title>${esc(it.id)} (${esc(grp)})\n${sources.map((s, k) => `${s}: ${f2(it.med[k] / tot)}${it.lo ? ` (95% ${f2(it.lo[k])}–${f2(it.hi[k])})` : ""}`).join("\n")}</title>`;
        it.med.forEach((v, k) => { const h = (v / tot) * ph; y -= h; g += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${Math.max(1, bw - (bw > 4 ? 1 : 0))}" height="${Math.max(0, h).toFixed(1)}" fill="${series(k)}"/>`; });
        g += `</g>`; x += bw;
      }
      const span = x - x0; const lab = grp.length > 14 ? grp.slice(0, 13) + "…" : grp;
      g += `<line x1="${x0}" x2="${x}" y1="${T + ph + 5}" y2="${T + ph + 5}" stroke="var(--ink2)"/>`;
      g += span > lab.length * 11 ? text((x0 + x) / 2, T + ph + 20, `${lab} (${byG[grp].length})`, { anchor: "middle", size: 10.5 })
        : text((x0 + x) / 2, T + ph + 14, `${lab} (${byG[grp].length})`, { anchor: "end", size: 10, rotate: -50 });
      x += gap;
    }
    return g + "</svg>";
  }

  /** Horizontal stacked bars (group mean diets). items: [{label, n, props:[K]}] */
  function stackBars(items, sources, title) {
    const labW = Math.min(300, 16 + Math.max(...items.map((i) => textW(`${i.label} (n=${i.n})`)))), pw = 520, rowH = 24, T = 58;
    const W = labW + pw + 20, H = T + items.length * rowH + 30; const X = scale(0, 1, labW, labW + pw);
    let g = svgOpen(W, H, title) + text(0, 16, title, { fill: "var(--ink)", weight: 600, size: 13 });
    g += legend(sources.map((s, k) => ({ label: s, color: series(k) })), 0, 40, W).svg;
    items.forEach((it, i) => {
      const y = T + i * rowH; let x = labW; const tot = it.props.reduce((a, b) => a + b, 0) || 1;
      g += text(labW - 8, y + rowH / 2 + 4, `${it.label} (n=${it.n})`, { anchor: "end" });
      it.props.forEach((v, k) => { const w = (v / tot) * pw; g += `<rect x="${x.toFixed(1)}" y="${y + 3}" width="${Math.max(0, w - 1).toFixed(1)}" height="${rowH - 6}" fill="${series(k)}"><title>${esc(it.label)} · ${esc(sources[k])}: ${f2(v / tot)}</title></rect>`; if (w > 30) g += text(x + w / 2, y + rowH / 2 + 4, (v / tot).toFixed(2), { anchor: "middle", size: 10, fill: "#fff" }); x += w; });
    });
    for (const t of [0, 0.5, 1]) g += text(X(t), H - 10, t, { anchor: "middle", fill: "var(--muted)", size: 10 });
    return g + "</svg>";
  }

  // ------------------------------------------------------------ GIS map
  let mapSeq = 0;
  const VIR = ["#440154", "#3b528b", "#21918c", "#5ec962", "#fde725"];
  function viridis(t) { t = Math.max(0, Math.min(1, t)); const x = t * 4, i = Math.min(3, Math.floor(x)), u = x - i; const a = VIR[i], b = VIR[i + 1]; const h = (c, o) => parseInt(c.slice(o, o + 2), 16); const m = (o) => Math.round(h(a, o) + (h(b, o) - h(a, o)) * u).toString(16).padStart(2, "0"); return "#" + m(1) + m(3) + m(5); }
  /** Default extent {lon0, lon1, lat0, lat1} around points (degrees, padded). */
  function mapExtent(points, pad = 2.5) {
    const la = points.map((p) => p.lat), lo = points.map((p) => p.lon);
    if (!la.length) return { lon0: 100, lon1: 145, lat0: 30, lat1: 55 };
    let e = { lon0: Math.min(...lo) - pad, lon1: Math.max(...lo) + pad, lat0: Math.min(...la) - pad, lat1: Math.max(...la) + pad };
    if (e.lon1 - e.lon0 < 8) { const c = (e.lon0 + e.lon1) / 2; e.lon0 = c - 4; e.lon1 = c + 4; }
    if (e.lat1 - e.lat0 < 6) { const c = (e.lat0 + e.lat1) / 2; e.lat0 = c - 3; e.lat1 = c + 3; }
    return e;
  }
  /**
   * Map of NE Asia (equirectangular, x = lon·cos(lat0)).
   * o: {base, points:[{name, lat, lon, n, props?, value?, approx?}], mode: "pie"|"value", sources, extent, W, H, title, valueLabel, labels}
   */
  function map(o) {
    const W = o.W || 760, H = o.H || 540; const ext = o.extent || mapExtent(o.points);
    const k = Math.cos(((ext.lat0 + ext.lat1) / 2) * Math.PI / 180);
    const sx = W / ((ext.lon1 - ext.lon0) * k), sy = H / (ext.lat1 - ext.lat0), u = Math.min(sx, sy);
    const cx = (ext.lon0 + ext.lon1) / 2, cy = (ext.lat0 + ext.lat1) / 2;
    const P = (lon, lat) => [W / 2 + (lon - cx) * k * u, H / 2 - (lat - cy) * u];
    const vis = { lon0: cx - W / 2 / (k * u), lon1: cx + W / 2 / (k * u), lat0: cy - H / 2 / u, lat1: cy + H / 2 / u };
    let g = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${W} ${H + 64}" width="${W}" height="${H + 64}" role="img" aria-label="${esc(o.title || "지도")}" class="chart map" style="font-family:inherit">`;
    const cid = "mclip" + (++mapSeq); g += `<defs><clipPath id="${cid}"><rect x="0" y="0" width="${W}" height="${H}"/></clipPath></defs>`;
    g += `<rect x="0" y="0" width="${W}" height="${H}" fill="var(--sea)"/><g clip-path="url(#${cid})">`;
    for (const c of o.base.countries) {
      let d = "";
      for (const ring of c.rings) {
        let minx = 1e9, maxx = -1e9, miny = 1e9, maxy = -1e9; for (const [lo, la] of ring) { if (lo < minx) minx = lo; if (lo > maxx) maxx = lo; if (la < miny) miny = la; if (la > maxy) maxy = la; }
        if (maxx < vis.lon0 - 1 || minx > vis.lon1 + 1 || maxy < vis.lat0 - 1 || miny > vis.lat1 + 1) continue;
        d += "M" + ring.map(([lo, la]) => P(lo, la).map((v) => v.toFixed(1)).join(",")).join("L") + "Z";
      }
      if (d) g += `<path d="${d}" fill="var(--land)" stroke="var(--axis)" stroke-width="0.8" stroke-linejoin="round"><title>${esc(c.ko || c.name)}</title></path>`;
    }
    const st = (ext.lon1 - ext.lon0) > 30 ? 10 : (ext.lon1 - ext.lon0) > 12 ? 5 : 2;
    for (let lo = Math.ceil(vis.lon0 / st) * st; lo <= vis.lon1; lo += st) { const [x] = P(lo, cy); g += `<line x1="${x.toFixed(1)}" x2="${x.toFixed(1)}" y1="0" y2="${H}" stroke="var(--ink2)" stroke-opacity="0.12"/>` + text(x + 3, H - 5, `${lo}°E`, { fill: "var(--muted)", size: 9.5 }); }
    for (let la = Math.ceil(vis.lat0 / st) * st; la <= vis.lat1; la += st) { const [, y] = P(cx, la); g += `<line x1="0" x2="${W}" y1="${y.toFixed(1)}" y2="${y.toFixed(1)}" stroke="var(--ink2)" stroke-opacity="0.12"/>` + text(4, y - 3, `${la}°N`, { fill: "var(--muted)", size: 9.5 }); }
    const pts = o.points.filter((p) => Number.isFinite(p.lat) && Number.isFinite(p.lon)).slice().sort((a, b) => b.n - a.n);
    const nmax = Math.max(1, ...pts.map((p) => p.n)); const rad = (n) => (o.mode === "pie" ? 9 : 5) + (o.mode === "pie" ? 17 : 11) * Math.sqrt(n / nmax);
    let vmin = Infinity, vmax = -Infinity; if (o.mode === "value") for (const p of pts) { if (p.value < vmin) vmin = p.value; if (p.value > vmax) vmax = p.value; }
    const showLab = o.labels !== false && pts.filter((p) => { const [x, y] = P(p.lon, p.lat); return x > 0 && x < W && y > 0 && y < H; }).length <= 28;
    for (const p of pts) {
      const [x, y] = P(p.lon, p.lat); if (x < -30 || x > W + 30 || y < -30 || y > H + 30) continue;
      const r = rad(p.n); const tip = `${p.name}${p.approx ? " (좌표 없음: 지역 중심 대략)" : ""} · n=${p.n}` + (o.mode === "pie" ? "\n" + o.sources.map((s, i) => `${s}: ${f2(p.props[i])}`).join("\n") : `\n${o.valueLabel || ""} 평균 ${f2(p.value)}${p.sd != null ? ` ± ${f2(p.sd)}` : ""}`);
      g += `<g class="mpt" data-name="${esc(p.name)}"><title>${esc(tip)}</title>`;
      if (o.mode === "pie") {
        const tot = p.props.reduce((a, b) => a + b, 0) || 1; let a0 = -Math.PI / 2;
        p.props.forEach((v, i) => {
          const a1 = a0 + 2 * Math.PI * v / tot; if (v / tot > 0.999) { g += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${r.toFixed(1)}" fill="${series(i)}"/>`; }
          else if (v / tot > 0.001) g += `<path d="M${x.toFixed(1)},${y.toFixed(1)}L${(x + r * Math.cos(a0)).toFixed(1)},${(y + r * Math.sin(a0)).toFixed(1)}A${r.toFixed(1)},${r.toFixed(1)} 0 ${a1 - a0 > Math.PI ? 1 : 0} 1 ${(x + r * Math.cos(a1)).toFixed(1)},${(y + r * Math.sin(a1)).toFixed(1)}Z" fill="${series(i)}"/>`;
          a0 = a1;
        });
        g += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${r.toFixed(1)}" fill="none" stroke="var(--surface)" stroke-width="1.5"${p.approx ? ' stroke-dasharray="3 2"' : ""}/>`;
      } else {
        const t = vmax > vmin ? (p.value - vmin) / (vmax - vmin) : 0.5;
        g += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${r.toFixed(1)}" fill="${viridis(t)}" fill-opacity="0.9" stroke="var(--surface)" stroke-width="1.2"${p.approx ? ' stroke-dasharray="3 2"' : ""}/>`;
      }
      if (showLab) g += `<text x="${(x + r + 3).toFixed(1)}" y="${(y + 4).toFixed(1)}" font-size="11" fill="var(--ink)" stroke="var(--surface)" stroke-width="3" paint-order="stroke">${esc(p.name)}${p.approx ? "*" : ""}</text>`;
      g += `</g>`;
    }
    g += `</g><rect x="0.5" y="0.5" width="${W - 1}" height="${H - 1}" fill="none" stroke="var(--axis)"/>`;
    // legend strip
    const ly = H + 18;
    if (o.mode === "pie") g += legend(o.sources.map((s, i) => ({ label: s, color: series(i) })), 0, ly, W).svg;
    else if (pts.length) {
      for (let i = 0; i < 60; i++) g += `<rect x="${(i * 3).toFixed(0)}" y="${ly - 10}" width="3.2" height="10" fill="${viridis(i / 59)}"/>`;
      g += text(0, ly + 13, f2(vmin), { size: 10, fill: "var(--muted)" }) + text(180, ly + 13, f2(vmax), { size: 10, fill: "var(--muted)", anchor: "end" }) + text(192, ly, `${o.valueLabel || ""} (유적 평균)`, { size: 11 });
    }
    g += text(0, H + 56, `원 크기: 개체 수(최대 ${nmax}) · 점선 테두리·*: 좌표가 없어 지역 중심(대략)에 표시 · 지도: Natural Earth`, { fill: "var(--muted)", size: 10.5 });
    return g + "</svg>";
  }

  root.DietCharts = { isospace, intervals, forest, ribbons, dateRidges, individuals, priorPost, densityRows, pairs, indivColumns, stackBars, map, mapExtent, viridis, isoLabel, esc };
})(typeof self !== "undefined" ? self : this);
