/* dietmix browser engine — JavaScript port of scripts/dietmix (same model,
 * sampler, diagnostics and workbook rules). Runs in the page, in Web Workers
 * and in Node (tests). No dependencies. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.DietMix = api;
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";
  const VERSION = "0.4.0";
  const VECTOR_LEVELS = 8; // random factors with more levels get vectorised level updates
  const LOG_2PI = Math.log(2 * Math.PI);
  const UMAX = 20;
  const SLOPE_PREC = 0.001; // MixSIAR write_JAGS_model: ilr.cont ~ dnorm(0, .001)
  const RUN_PRESETS = {
    "test": [1000, 500, 1, 3], "very short": [10000, 5000, 5, 3], "short": [50000, 25000, 25, 3],
    "normal": [100000, 50000, 50, 3], "long": [300000, 200000, 100, 3],
  };

  // ------------------------------------------------------------------ utils
  function mulberry32(a) {
    return function () {
      a |= 0; a = (a + 0x6D2B79F5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  function makeRng(seed) {
    const u = mulberry32(seed >>> 0 || 1);
    let spare = null;
    const rng = () => u();
    rng.normal = () => {
      if (spare !== null) { const s = spare; spare = null; return s; }
      let a, b, r;
      do { a = 2 * u() - 1; b = 2 * u() - 1; r = a * a + b * b; } while (r >= 1 || r === 0);
      const f = Math.sqrt(-2 * Math.log(r) / r);
      spare = b * f; return a * f;
    };
    rng.gamma = (k) => { // Marsaglia–Tsang
      if (k < 1) return rng.gamma(k + 1) * Math.pow(u(), 1 / k);
      const d = k - 1 / 3, c = 1 / Math.sqrt(9 * d);
      for (;;) {
        let x, v; do { x = rng.normal(); v = 1 + c * x; } while (v <= 0);
        v = v * v * v; const uu = u();
        if (uu < 1 - 0.0331 * x * x * x * x || Math.log(uu) < 0.5 * x * x + d * (1 - v + Math.log(v))) return d * v;
      }
    };
    return rng;
  }
  const softplus = (x) => (x > 0 ? x + Math.log1p(Math.exp(-x)) : Math.log1p(Math.exp(x)));
  const logistic = (u) => 1 / (1 + Math.exp(-u));
  const logUL = (u) => -softplus(-u) - softplus(u);
  // Residual-only error: mixture precision Lambda = L L' (MixSIAR dwish(I, n.iso + 1) on the
  // per-mil scale), packed lower Cholesky factor with log-diagonal; mirrors scripts/dietmix/model.py.
  const trilPairs = (J) => { const o = []; for (let i = 0; i < J; i++) for (let k = 0; k <= i; k++) o.push([i, k]); return o; };
  function cholFrom(th, a, J, out) {
    const L = out || new Float64Array(J * J); L.fill(0); let q = a;
    for (let i = 0; i < J; i++) for (let k = 0; k <= i; k++) { L[i * J + k] = i === k ? Math.exp(th[q]) : th[q]; q++; }
    return L;
  }
  function wishPrior(th, a, J, invS2, grad) {
    const L = cholFrom(th, a, J); let lp = 0, q = a;
    for (let i = 0; i < J; i++) for (let k = 0; k <= i; k++) {
      const v = L[i * J + k]; lp -= 0.5 * invS2[i] * v * v;
      if (i === k) { lp += (J - i + 1) * th[q]; if (grad) grad[q] += -invS2[i] * v * v + (J - i + 1); }
      else if (grad) grad[q] += -invS2[i] * v;
      q++;
    }
    return lp;
  }
  const mean = (a) => a.reduce((s, v) => s + v, 0) / a.length;
  function sd(a) { const m = mean(a); return Math.sqrt(a.reduce((s, v) => s + (v - m) * (v - m), 0) / (a.length - 1)); }
  function quantile(sorted, q) {
    const n = sorted.length; if (!n) return NaN;
    const h = (n - 1) * q, lo = Math.floor(h), hi = Math.ceil(h);
    return sorted[lo] + (sorted[hi] - sorted[lo]) * (h - lo);
  }
  function summarize(x) {
    const s = Float64Array.from(x).sort();
    return { mean: mean(x), sd: sd(x), q2_5: quantile(s, 0.025), q25: quantile(s, 0.25), q50: quantile(s, 0.5),
      q75: quantile(s, 0.75), q97_5: quantile(s, 0.975) };
  }
  function cholesky(A, d) { // A flat d*d, returns lower L or null
    const L = new Float64Array(d * d);
    for (let i = 0; i < d; i++) for (let j = 0; j <= i; j++) {
      let s = A[i * d + j];
      for (let k = 0; k < j; k++) s -= L[i * d + k] * L[j * d + k];
      if (i === j) { if (s <= 0) return null; L[i * d + i] = Math.sqrt(s); } else L[i * d + j] = s / L[j * d + j];
    }
    return L;
  }
  function num(v) {
    if (v === null || v === undefined) return NaN;
    if (typeof v === "number") return v;
    const s = String(v).replace(/,/g, "").replace(/%/g, "").trim();
    if (!s) return NaN;
    const x = Number(s); return Number.isFinite(x) ? x : NaN;
  }
  const truthy = (v) => ["y", "yes", "true", "1", "예", "o", "네", "사용", "적용"].includes(String(v).trim().toLowerCase());

  // ------------------------------------------------------------ ILR basis
  function ilrBasis(K) { // V[k][j], clr = V ilr
    const V = []; for (let k = 0; k < K; k++) V.push(new Float64Array(K - 1));
    for (let j = 0; j < K - 1; j++) {
      const f = Math.sqrt((j + 1) / (j + 2));
      for (let k = 0; k <= j; k++) V[k][j] = f / (j + 1);
      V[j + 1][j] = -f;
    }
    return V;
  }
  function ilrToP(ilr, V, out) {
    const K = V.length; let mx = -Infinity; const c = out || new Float64Array(K);
    for (let k = 0; k < K; k++) { let s = 0; const Vk = V[k]; for (let j = 0; j < ilr.length; j++) s += Vk[j] * ilr[j]; c[k] = s; if (s > mx) mx = s; }
    let tot = 0; for (let k = 0; k < K; k++) { c[k] = Math.exp(c[k] - mx); tot += c[k]; }
    for (let k = 0; k < K; k++) c[k] /= tot;
    return c;
  }
  function pToIlr(p, V) {
    const K = p.length; const lp = p.map(Math.log); const m = mean(lp);
    const out = new Float64Array(K - 1);
    for (let j = 0; j < K - 1; j++) { let s = 0; for (let k = 0; k < K; k++) s += (lp[k] - m) * V[k][j]; out[j] = s; }
    return out;
  }

  // ======================================================= WORKBOOK RULES
  const CANONICAL = {
    sample_id: ["시료id", "시료번호", "시료", "sampleid", "sample", "id", "labid", "개체번호"],
    role: ["역할", "role", "구분"], source: ["식이원", "식이원그룹", "source", "sourcegroup", "먹이원"],
    sample_type: ["시료유형", "유형", "sampletype", "type", "재료", "자료구분"], taxon: ["종", "분류군", "taxon", "species", "종명", "분류군한글"],
    site: ["유적", "site", "유적명", "유적한글"], region: ["지역", "region", "권역", "지역권"], lat: ["위도", "lat", "latitude"],
    lon: ["경도", "lon", "lng", "long", "longitude"], date_ce: ["연대중앙값ce", "연대ce", "추정연대ce", "연대중앙값", "datece", "yearce"], context: ["유구", "context", "feature", "무덤", "호수"],
    period: ["시기", "period", "phase", "문화기", "통합시기대", "시기대"], sex: ["성별", "sex"],
    age_class: ["연령단계", "연령대", "ageclass", "agegroup", "연령집단"], age_years: ["연령", "추정연령", "age", "ageyears", "나이"],
    stature: ["신장", "추정신장", "stature", "height", "키"], pathology: ["병리", "병변", "pathology", "병리소견"],
    burial: ["매장유형", "묘제", "burial", "burialtype"], cn: ["c:n", "cn", "c/n", "atomicc:n", "c:n비", "cn비"],
    yield: ["콜라겐수율", "수율", "collagenyield", "yield", "수율%"], pc: ["%c", "pc", "탄소함량", "c%"], pn: ["%n", "pn", "질소함량", "n%"],
    c14_age: ["14cbp", "14c연대", "14c", "c14", "radiocarbonage", "bp", "14cage", "방사성탄소연대"],
    c14_err: ["14c오차", "14cerror", "오차", "error", "±", "14csd", "c14error"], lab_code: ["측정번호", "labcode", "기관번호", "측정기관번호"],
    cal_bp: ["보정연대calbp", "calbp", "보정연대"], marine_frac: ["해양식이비율", "marinefraction", "해양비율", "%marine"],
    delta_r: ["δr", "deltar", "dr", "지역저장고효과"], delta_r_err: ["δr오차", "deltarerror", "dr오차", "drerror"],
    fw_offset: ["담수저장고효과", "freshwateroffset", "fro", "fre"], fw_frac: ["담수식이비율", "freshwaterfraction", "담수비율"],
    modern: ["현생시료", "현생", "modern"], charred: ["탄화", "탄화시료", "charred"], note: ["비고", "note", "notes", "메모"],
  };
  const LABELS = { sex: "성별", age_class: "연령단계", pathology: "병리", period: "시기", date_bin: "연대구간", taxon: "종",
    burial: "매장유형", site: "유적", context: "유구", cal_bp: "보정연대(cal BP)", age_years: "연령(세)", stature: "신장(cm)",
    sample_type: "시료유형", region: "지역", date_ce: "연대 중앙값(CE)", sample_id: "개체" };
  const label = (k) => LABELS[k] || k;
  const FIXED_KEYS = ["region", "sex", "age_class", "pathology", "period", "date_bin", "taxon", "burial"];
  const RANDOM_KEYS = ["site", "context"];
  const CONT_KEYS = ["cal_bp", "date_ce", "age_years", "stature"];
  const PLANT_WORDS = ["식물", "plant", "곡물", "cereal", "grain", "종자", "seed", "탄화", "견과", "nut", "c3", "c4"];
  const DEFAULTS = {
    run: "short", seed: 1, curve: "intcal20", qc_cn_min: 2.9, qc_cn_max: 3.6, qc_yield_min: 1.0, qc_action: "exclude",
    suess_d13c: 1.5, charring_d13c: 0.11, charring_d15n: 0.31, auto_analyses: true, min_group_n: 3, min_cont_n: 8,
    individual_max_n: 800, error: "resid*process", tdf_animal_d13C: [1.0, 0.5], tdf_animal_d15N: [4.0, 1.0], tdf_plant_d13C: [4.8, 0.5],
    tdf_plant_d15N: [5.5, 0.5], tdf_default_d34S: [0.0, 1.0], tracers: null, sensitivity_tdf: false,
  };
  const SETTING_ALIASES = {
    "실행길이": "run", "mcmc": "run", "run": "run", "mcmc길이": "run", "난수seed": "seed", "seed": "seed", "시드": "seed",
    "보정곡선": "curve", "curve": "curve", "qc_cn_min": "qc_cn_min", "c:n최소": "qc_cn_min", "cn최소": "qc_cn_min",
    "qc_cn_max": "qc_cn_max", "c:n최대": "qc_cn_max", "cn최대": "qc_cn_max", "qc_수율_min": "qc_yield_min", "수율최소": "qc_yield_min",
    "qc_yield_min": "qc_yield_min", "qc_적용": "qc_action", "qc처리": "qc_action", "qc_action": "qc_action",
    "suess보정값": "suess_d13c", "suess": "suess_d13c", "suess_d13c": "suess_d13c", "탄화보정_d13c": "charring_d13c",
    "탄화보정_d15n": "charring_d15n", "자동분석": "auto_analyses", "auto_analyses": "auto_analyses", "최소집단크기": "min_group_n",
    "min_group_n": "min_group_n", "연속변수최소n": "min_cont_n", "min_cont_n": "min_cont_n", "개체별최대n": "individual_max_n", "individual_max_n": "individual_max_n", "오차구조": "error", "error": "error",
    "동위원소": "tracers", "tracers": "tracers", "tdf민감도": "sensitivity_tdf", "sensitivity_tdf": "sensitivity_tdf",
    "tdf_동물_d13c": "tdf_animal_d13C", "tdf_동물_d15n": "tdf_animal_d15N", "tdf_식물_d13c": "tdf_plant_d13C",
    "tdf_식물_d15n": "tdf_plant_d15N", "tdf_d34s": "tdf_default_d34S",
  };
  const ERROR_ALIASES = { "resid*process": "resid*process", "잔차*과정": "resid*process", "기본": "resid*process",
    "process": "process", "과정": "process", "과정만": "process", "mixsir": "process", "resid": "resid", "잔차": "resid", "잔차만": "resid" };

  function norm(h) {
    return String(h).trim().toLowerCase().replace(/δ/g, "d").replace(/‰/g, "").replace(/permil/g, "").replace(/[\s_\-()[\]]/g, "");
  }
  const SETTING_LOOKUP = {}; for (const [k, v] of Object.entries(SETTING_ALIASES)) SETTING_LOOKUP[norm(k).replace(/:/g, "")] = v;
  function tracerKey(h) {
    const s = norm(h);
    for (const iso of ["13c", "15n", "34s", "18o", "2h"]) {
      const opts = [`d${iso}`, iso, `delta${iso}`, `d${iso}coll`, `d${iso}collagen`, `d${iso}vpdb`, `d${iso}air`, `d${iso}vcdt`, `d${iso}vsmow`];
      if (opts.includes(s)) return "d" + iso.slice(0, -1) + iso.slice(-1).toUpperCase();
    }
    return null;
  }
  const ALIAS = {}; for (const [k, lst] of Object.entries(CANONICAL)) for (const a of lst) ALIAS[norm(a)] = k;
  function columnKey(k) {
    const n = norm(k);
    if (ALIAS[n]) return ALIAS[n];
    for (const [kk, v] of Object.entries(LABELS)) if (norm(v) === n) return kk;
    if (["연대구간", "datebin"].includes(n)) return "date_bin";
    if (["보정연대", "연대"].includes(n)) return "cal_bp";
    return String(k).trim();
  }
  function findSheet(sheets, names) {
    const want = names.map(norm);
    for (const s of Object.keys(sheets)) if (want.includes(norm(s))) return sheets[s];
    return null;
  }
  function yearToBp(y) { return y > 0 ? 1950 - y : 1950 - y - 1; }
  function isPlant(r) {
    const t = ["sample_type", "source", "taxon"].map((k) => String(r[k] || "")).join(" ").toLowerCase();
    return PLANT_WORDS.some((w) => t.includes(w));
  }
  function parsePair(v, d) {
    if (Array.isArray(v)) return v.map(Number);
    const m = String(v).match(/-?\d+(?:\.\d+)?/g) || [];
    if (m.length >= 2) return [Number(m[0]), Number(m[1])];
    if (m.length === 1) return [Number(m[0]), d[1]];
    return d;
  }

  function parseSettings(rows) {
    const s = JSON.parse(JSON.stringify(DEFAULTS));
    if (!rows) return s;
    for (const r of rows) {
      const vals = Object.values(r); if (vals.length < 2) continue;
      const key = SETTING_LOOKUP[norm(vals[0]).replace(/:/g, "")]; if (!key) continue;
      const v = vals[1]; if (String(v).trim() === "") continue;
      if (["seed", "min_group_n", "min_cont_n", "individual_max_n"].includes(key)) s[key] = Math.round(num(v));
      else if (["qc_cn_min", "qc_cn_max", "qc_yield_min", "suess_d13c", "charring_d13c", "charring_d15n"].includes(key)) s[key] = num(v);
      else if (["auto_analyses", "sensitivity_tdf"].includes(key)) s[key] = truthy(v);
      else if (key === "qc_action") s[key] = ["표시", "flag", "표시만", "유지"].includes(norm(v)) ? "flag" : "exclude";
      else if (key === "error") s[key] = ERROR_ALIASES[norm(v).replace(/×/g, "*").replace(/x/g, "*")] || ERROR_ALIASES[norm(v)] || "resid*process";
      else if (key === "tracers") s[key] = String(v).split(/[,;/\s]+/).map(tracerKey).filter(Boolean);
      else if (key.startsWith("tdf_")) s[key] = parsePair(v, DEFAULTS[key]);
      else if (key === "run") s[key] = String(v).trim().toLowerCase();
      else s[key] = String(v).trim();
    }
    return s;
  }

  /** sheets: {sheetName: [rowObject]}; curves: {intcal20, marine20} (see calibrate) */
  function loadWorkbook(sheets, curves, fileName) {
    const issues = [];
    const issue = (level, message, sample_id = "") => issues.push({ level, message, sample_id });
    let samp = findSheet(sheets, ["시료", "samples", "data", "자료", "sheet1"]);
    if (!samp) { samp = sheets[Object.keys(sheets)[0]]; issue("info", "'시료' 시트가 없어 첫 시트를 자료로 사용했습니다."); }
    const settings = parseSettings(findSheet(sheets, ["설정", "settings", "options"]));
    // canonical column mapping
    const headers = samp.length ? Object.keys(samp[0]) : [];
    const map = {}; const used = new Set(); const extra = [];
    for (const h of headers) {
      const t = tracerKey(h); const n = norm(h);
      if (t && !used.has(t)) { map[h] = t; used.add(t); } else if (ALIAS[n] && !used.has(ALIAS[n])) { map[h] = ALIAS[n]; used.add(ALIAS[n]); } else { map[h] = String(h).trim(); extra.push(String(h)); }
    }
    let rows = samp.map((r) => { const o = {}; for (const h of headers) o[map[h]] = r[h]; return o; })
      .filter((r) => Object.values(r).some((v) => String(v ?? "").trim() !== ""));
    if (!used.has("sample_id")) { rows.forEach((r, i) => { r.sample_id = "S" + String(i + 1).padStart(3, "0"); }); issue("warning", "시료ID 열이 없어 S001부터 번호를 붙였습니다."); }
    const seen = new Set();
    for (const r of rows) { r.sample_id = String(r.sample_id).trim(); if (seen.has(r.sample_id)) issue("error", "시료ID가 중복됩니다.", r.sample_id); seen.add(r.sample_id); }
    const allTr = ["d13C", "d15N", "d34S", "d18O", "d2H"].filter((t) => used.has(t));
    if (!allTr.length) throw new Error("동위원소 열(d13C, d15N 등)을 찾을 수 없습니다.");
    let tracers = (settings.tracers && settings.tracers.length ? settings.tracers : allTr.filter((t) => ["d13C", "d15N", "d34S"].includes(t))).filter((t) => used.has(t));
    const numeric = allTr.concat(["cn", "yield", "pc", "pn", "c14_age", "c14_err", "cal_bp", "date_ce", "age_years", "stature", "lat", "lon", "marine_frac", "delta_r", "delta_r_err", "fw_offset", "fw_frac"]);
    for (const r of rows) {
      for (const c of numeric) if (c in r) r[c] = num(r[c]);
      for (const k of ["source", "sample_type", "taxon", "site", "context", "period", "sex", "age_class", "pathology", "burial", "region"])
        if (k in r) r[k] = String(r[k] ?? "").trim();
      const v = norm(r.role || "");
      if (["제외", "exclude", "x"].includes(v)) r._role = "exclude";
      else if (["식이원", "source", "먹이원", "diet"].includes(v)) r._role = "source";
      else if (["소비자", "consumer", "mix", "mixture", "인골", "대상"].includes(v)) r._role = "consumer";
      else r._role = String(r.source || "").trim() ? "source" : "consumer";
      r._correction = ""; r._qc = "";
      if (truthy(r.modern) && Number.isFinite(r.d13C)) { r.d13C += settings.suess_d13c; r._correction += `Suess +${settings.suess_d13c}‰; `; }
      if (truthy(r.charred)) {
        if (Number.isFinite(r.d13C)) r.d13C -= settings.charring_d13c;
        if (Number.isFinite(r.d15N)) r.d15N -= settings.charring_d15n;
        r._correction += `탄화 보정 δ13C −${settings.charring_d13c}, δ15N −${settings.charring_d15n}‰; `;
      }
      const plant = isPlant(r);
      if (Number.isFinite(r.cn) && !plant && (r.cn < settings.qc_cn_min || r.cn > settings.qc_cn_max)) r._qc += `C:N ${settings.qc_cn_min}–${settings.qc_cn_max} 범위 밖; `;
      if (Number.isFinite(r.yield) && !plant && r.yield < settings.qc_yield_min) r._qc += `콜라겐 수율 < ${settings.qc_yield_min}%; `;
      const miss = tracers.some((t) => !Number.isFinite(r[t]));
      if (miss) r._qc += "분석 동위원소 결측; ";
      r._use = r._role !== "exclude" && !miss && !(settings.qc_action === "exclude" && /범위 밖|수율/.test(r._qc));
      if (r._qc) issue("warning", r._qc.replace(/; $/, ""), r.sample_id);
    }
    // radiocarbon
    const cal = {};
    const hasC14 = rows.some((r) => Number.isFinite(r.c14_age));
    if (hasC14 && curves) {
      for (const r of rows) {
        const a = r.c14_age, e = r.c14_err;
        if (!(Number.isFinite(a) && Number.isFinite(e) && e > 0)) { r.cal_range95 = ""; continue; }
        let mf = Number.isFinite(r.marine_frac) ? r.marine_frac : 0; if (mf > 1) mf /= 100;
        let ff = Number.isFinite(r.fw_frac) ? r.fw_frac : 0; if (ff > 1) ff /= 100;
        try {
          const cd = calibrate(curves, a, e, r.sample_id, { marine_fraction: mf, delta_r: nz(r.delta_r), delta_r_err: nz(r.delta_r_err), fw_fraction: ff, fw_offset: nz(r.fw_offset) });
          cal[r.sample_id] = cd;
          if (!Number.isFinite(r.cal_bp)) r.cal_bp = cd.median;
          r.cal_range95 = formatRanges(cd.hpd95);
        } catch (err) { issue("error", err.message, r.sample_id); }
      }
    }
    // date bins
    const bins = [];
    const bs = findSheet(sheets, ["연대구간", "datebins", "bins", "시기구분"]);
    if (bs) for (const r of bs) {
      const v = Object.values(r);
      if (v.length >= 3 && String(v[0]).trim() && Number.isFinite(num(v[1])) && Number.isFinite(num(v[2]))) bins.push([String(v[0]).trim(), yearToBp(num(v[1])), yearToBp(num(v[2]))]);
    }
    if (bins.length) for (const r of rows) {
      const c = cal[r.sample_id];
      if (c) {
        const pr = bins.map((b) => probBetween(c, b[1], b[2])); let j = 0; pr.forEach((p, i) => { if (p > pr[j]) j = i; });
        r.date_bin = pr[j] > 0 ? bins[j][0] : ""; r.date_bin_prob = pr[j];
        if (pr[j] < 0.8) issue("info", `연대구간 배정 확률 ${pr[j].toFixed(2)} (< 0.80)`, r.sample_id);
      } else if (Number.isFinite(r.cal_bp)) {
        const hit = bins.find((b) => Math.min(b[1], b[2]) <= r.cal_bp && r.cal_bp <= Math.max(b[1], b[2]));
        r.date_bin = hit ? hit[0] : ""; r.date_bin_prob = NaN;
      } else { r.date_bin = ""; r.date_bin_prob = NaN; }
    }
    // Site coordinates (유적좌표 sheet); '[지역중심] X' rows are map fallbacks for regions.
    const regionCentres = {};
    const cs = findSheet(sheets, ["유적좌표", "sitecoordinates", "sites", "좌표"]);
    if (cs && cs.length) {
      const cols = {}; for (const c of Object.keys(cs[0])) cols[norm(c)] = c;
      const sc = cols["유적"] || Object.keys(cs[0])[0], lac = cols["위도"], loc = cols["경도"];
      const coords = {};
      if (lac && loc) for (const r of cs) {
        const name = String(r[sc] ?? "").trim(), la = num(r[lac]), lo = num(r[loc]);
        if (!name || !Number.isFinite(la) || !Number.isFinite(lo)) continue;
        if (name.startsWith("[지역중심]")) regionCentres[name.replace("[지역중심]", "").trim()] = [la, lo]; else coords[name] = [la, lo];
      }
      for (const r of rows) if (!(Number.isFinite(r.lat) && Number.isFinite(r.lon)) && coords[r.site]) { r.lat = coords[r.site][0]; r.lon = coords[r.site][1]; }
    }
    const rawSources = buildSources(rows, tracers, sheets, issue);
    const { sources, members } = applySourceGroups(rawSources, tracers, sheets, issue);
    if (Object.keys(sources).length < 2) throw new Error("사용할 수 있는 식이원이 2개 미만입니다. '역할=식이원'과 '식이원' 열, '식이원요약' 시트, '식이원분류' 시트의 사용 여부를 확인하세요.");
    const { tdf, tdfOrigin } = buildTdf(sources, members, rawSources, tracers, sheets, settings, issue);
    const wb = { samples: rows, tracers, sources, tdf, tdfOrigin, settings, plans: [], issues, cal, dateBins: bins, extra, fileName: fileName || "", rawSources, sourceMembers: members, regionCentres };
    let plans = parsePlans(findSheet(sheets, ["분석설정", "analyses", "models", "모형"]), wb);
    if (settings.auto_analyses || !plans.length) plans = plans.concat(autoPlans(wb, plans));
    wb.plans = plans;
    const K = Object.keys(sources).length;
    if (K > tracers.length + 1) issue("warning", `식이원 ${K}개 > 동위원소 ${tracers.length}개 + 1: 해가 하나로 정해지지 않는(underdetermined) 혼합모형입니다. 사후분포가 넓고 식이원끼리 강하게 상관될 수 있으니 생태·고고학적으로 의미 있는 식이원을 사전에 묶거나(a priori) 결과를 결합(식이원결합)해 해석하세요.`);
    const sn = Object.keys(sources);
    for (let a = 0; a < sn.length; a++) for (let b = a + 1; b < sn.length; b++) {
      let d2 = 0;
      for (const t of tracers) {
        const A = sources[sn[a]], B = sources[sn[b]], ta = tdf[sn[a]][t], tb = tdf[sn[b]][t];
        const va = A.sd[t] ** 2 + ta[1] ** 2, vb = B.sd[t] ** 2 + tb[1] ** 2;
        d2 += (A.mean[t] + ta[0] - B.mean[t] - tb[0]) ** 2 / ((va + vb) / 2);
      }
      const d = Math.sqrt(d2);
      if (d < 1) issue("warning", `식이원 '${sn[a]}'·'${sn[b]}'는 TDF를 더한 평균이 거의 같습니다(차이 = 표준편차의 ${d.toFixed(2)}배). 동위원소만으로는 두 식이원을 구별할 수 없어 비율이 서로 바뀌는 해가 함께 나옵니다. 식이원분류에서 묶거나 결합 결과로 해석하세요.`);
    }
    return wb;
  }
  const nz = (v) => (Number.isFinite(v) ? v : 0);

  function buildSources(rows, tracers, sheets, issue) {
    const out = {};
    const groups = {};
    for (const r of rows) if (r._role === "source" && r._use && r.source) (groups[r.source] = groups[r.source] || []).push(r);
    for (const [name, g] of Object.entries(groups)) {
      const n = g.length; const kind = g.filter(isPlant).length / n >= 0.5 ? "plant" : "animal";
      const m = {}, s = {};
      for (const t of tracers) { const v = g.map((r) => r[t]); m[t] = mean(v); s[t] = n > 1 ? sd(v) : NaN; }
      out[name] = { name, kind, n, mean: m, sd: s, conc: {}, origin: `시료 ${n}점` };
    }
    const ss = findSheet(sheets, ["식이원요약", "sources", "sourcesummary", "식이원"]);
    if (ss && ss.length) {
      const cols = Object.keys(ss[0]);
      const pick = (names) => cols.find((c) => names.includes(norm(c)));
      const nameCol = pick(["식이원", "source", "sources", "name", "이름"]) || cols[0];
      const nCol = pick(["n", "시료수", "개수"]); const kindCol = pick(["유형", "kind", "식이원유형", "type"]);
      for (const r of ss) {
        const name = String(r[nameCol] ?? "").trim(); if (!name) continue;
        const m = {}, s = {}, conc = {};
        for (const t of tracers) {
          const iso = t.slice(1).toLowerCase();
          const mc = pick([`meand${iso}`, `d${iso}mean`, `평균d${iso}`, `d${iso}평균`]);
          const sc = pick([`sdd${iso}`, `d${iso}sd`, `표준편차d${iso}`, `d${iso}표준편차`]);
          const cc = pick([`concd${iso}`, `conc${iso}`, `농도d${iso}`]);
          m[t] = mc ? num(r[mc]) : NaN; s[t] = sc ? num(r[sc]) : NaN;
          if (cc && Number.isFinite(num(r[cc]))) conc[t] = num(r[cc]);
        }
        const kindTxt = (kindCol ? String(r[kindCol]) : "") + " " + name;
        const kind = PLANT_WORDS.some((w) => kindTxt.toLowerCase().includes(w)) ? "plant" : "animal";
        if (out[name]) issue("info", `식이원 '${name}': 식이원요약 시트 값이 개별 시료 값보다 우선합니다.`);
        out[name] = { name, kind, n: nCol ? num(r[nCol]) : NaN, mean: m, sd: s, conc, origin: "요약값" };
      }
    }
    for (const s of Object.values(out)) {
      if (s.origin === "요약값" && !Number.isFinite(s.n) && !tracers.some((t) => Number.isFinite(s.mean[t]))) {
        issue("info", `식이원 '${s.name}': 식이원요약 값이 비어 있어 건너뜁니다(값을 넣으면 사용됩니다).`); delete out[s.name]; continue;
      }
      const prob = [];
      if (!(Number.isFinite(s.n) && s.n >= 2)) prob.push("n < 2");
      for (const t of tracers) {
        if (!Number.isFinite(s.mean[t])) prob.push(`${t} 평균 없음`);
        else if (!Number.isFinite(s.sd[t]) || s.sd[t] <= 0) prob.push(`${t} 표준편차 없음/0`);
      }
      if (prob.length) { issue("error", `식이원 '${s.name}' 제외: ` + prob.join(", ")); delete out[s.name]; }
    }
    const sorted = {}; for (const k of Object.keys(out).sort(cmpStr)) sorted[k] = out[k];
    return sorted;
  }
  // Python sorts strings by code point; match it.
  function cmpStr(a, b) { a = String(a); b = String(b); return a < b ? -1 : a > b ? 1 : 0; }

  function groupSheetRows(sheets) {
    const out = {};
    const gs = findSheet(sheets, ["식이원분류", "식이원묶기", "sourcegroups", "sourcemap", "sourcegrouping"]);
    if (!gs || !gs.length) return out;
    const colsList = Object.keys(gs[0]); const cols = {}; for (const c of colsList) cols[norm(c)] = c;
    const pick = (...ks) => { for (const k of ks) if (cols[k] !== undefined) return cols[k]; return null; };
    const nameCol = pick("식이원", "원래식이원", "source", "원식이원") || colsList[0];
    const grpCol = pick("분류", "묶음", "그룹", "새식이원", "group", "category", "분류명");
    const useCol = pick("사용", "포함", "use", "include");
    const kindCol = pick("유형", "kind", "type", "식이원유형");
    for (const r of gs) {
      const name = String(r[nameCol] ?? "").trim(); if (!name || name.toLowerCase() === "nan") continue;
      let grp = grpCol ? String(r[grpCol] ?? "").trim() : ""; if (!grp || grp.toLowerCase() === "nan") grp = name;
      const useTxt = useCol ? String(r[useCol] ?? "").trim() : "";
      const use = !["아니오", "n", "no", "false", "0", "x", "제외", "미사용"].includes(norm(useTxt));
      const kt = kindCol ? String(r[kindCol] ?? "").trim().toLowerCase() : "";
      const kind = kt && kt !== "nan" ? (PLANT_WORDS.some((w) => kt.includes(w)) ? "plant" : "animal") : null;
      out[name] = [grp, use, kind];
    }
    return out;
  }
  function poolStats(parts) { // [[n, mean, sd]] -> [N, mean, sd] of the combined sample
    const N = parts.reduce((a, p) => a + p[0], 0);
    const m = parts.reduce((a, p) => a + p[0] * p[1], 0) / N;
    const ss = parts.reduce((a, p) => a + (p[0] - 1) * p[2] * p[2] + p[0] * (p[1] - m) ** 2, 0);
    return [N, m, Math.sqrt(ss / (N - 1))];
  }
  function applySourceGroups(raw, tracers, sheets, issue) {
    const rules = groupSheetRows(sheets);
    for (const name of Object.keys(rules)) if (!raw[name]) issue("info", `식이원분류 시트의 '${name}'은(는) 현재 자료에 값이 없는 식이원입니다.`);
    const groups = {}, kinds = {};
    for (const name of Object.keys(raw)) {
      const [grp, use, kind] = rules[name] || [name, true, null];
      if (!use) { issue("info", `식이원 '${name}'을(를) 식이원분류 시트에 따라 분석에서 뺐습니다.`); continue; }
      (groups[grp] = groups[grp] || []).push(name);
      if (kind) { kinds[grp] = kind; raw[name].kind = kind; } // member type decides its default TDF inside a mixed group
    }
    const out = {};
    for (const [grp, members] of Object.entries(groups)) {
      const ss = members.map((m) => raw[m]);
      if (ss.length === 1) {
        const s0 = ss[0];
        out[grp] = { name: grp, kind: kinds[grp] || s0.kind, n: s0.n, mean: { ...s0.mean }, sd: { ...s0.sd }, conc: { ...s0.conc }, origin: grp === s0.name ? s0.origin : `${s0.name} → ${grp}` };
        continue;
      }
      const mean = {}, sdv = {}; let N = 0;
      for (const t of tracers) { const r = poolStats(ss.map((x) => [x.n, x.mean[t], x.sd[t]])); N = r[0]; mean[t] = r[1]; sdv[t] = r[2]; }
      const conc = {};
      for (const t of tracers) if (ss.every((x) => t in x.conc)) conc[t] = ss.reduce((a, x) => a + x.n * x.conc[t], 0) / N;
      const byKind = {}; for (const x of ss) byKind[x.kind] = (byKind[x.kind] || 0) + x.n;
      let best = null; for (const [k, v] of Object.entries(byKind)) if (best === null || v > byKind[best]) best = k;
      out[grp] = { name: grp, kind: kinds[grp] || best, n: N, mean, sd: sdv, conc, origin: "묶음: " + ss.map((x) => `${x.name}(n=${x.n})`).join(" + ") };
      issue("info", `식이원 '${grp}' = ${members.join(" + ")} (평균·SD는 합친 표본 기준)`);
      const wide = tracers.filter((t) => sdv[t] > 2 * Math.max(...ss.map((x) => x.sd[t])));
      if (wide.length) issue("warning", `식이원 '${grp}': 묶은 식이원들의 ${wide.join(", ")} 값 차이가 커서 합친 SD가 구성 식이원 SD의 2배를 넘습니다. 동위원소로 구별되는 식이원을 묶으면 추정이 넓어집니다.`);
    }
    const sorted = {}, mem = {};
    for (const k of Object.keys(out).sort(cmpStr)) { sorted[k] = out[k]; mem[k] = groups[k]; }
    return { sources: sorted, members: mem };
  }

  function buildTdf(sources, members, raw, tracers, sheets, settings, issue) {
    const given = {};
    const ts = findSheet(sheets, ["tdf", "분별값", "영양단계분별", "discrimination"]);
    if (ts && ts.length) {
      const cols = Object.keys(ts[0]);
      for (const r of ts) {
        const name = String(r[cols[0]] ?? "").trim(); if (!name) continue;
        const vals = {};
        for (const t of tracers) {
          const iso = t.slice(1).toLowerCase();
          const mc = cols.find((c) => [`meand${iso}`, `d${iso}mean`, `평균d${iso}`, `δd${iso}`, `deltad${iso}`, `d${iso}`].includes(norm(c)));
          const sc = cols.find((c) => [`sdd${iso}`, `d${iso}sd`, `표준편차d${iso}`].includes(norm(c)));
          if (mc && Number.isFinite(num(r[mc]))) vals[t] = [num(r[mc]), sc && Number.isFinite(num(r[sc])) ? num(r[sc]) : 0];
        }
        given[name] = vals;
      }
    }
    const wildcard = given["*"] || given["전체"] || {};
    const def = (kind, t) => { const key = settings[`tdf_${kind}_${t}`] ? `tdf_${kind}_${t}` : `tdf_default_${t}`; return settings[key] || [0, 1]; };
    const tdf = {}, tdfOrigin = {};
    for (const [name, s] of Object.entries(sources)) {
      tdf[name] = {}; const notes = new Set(); const mem = members[name] || [name];
      for (const t of tracers) {
        if (given[name] && given[name][t]) { tdf[name][t] = given[name][t]; notes.add("TDF 시트"); continue; }
        const parts = mem.map((m) => {
          if (given[m] && given[m][t]) { notes.add("TDF 시트"); return [raw[m].n, ...given[m][t]]; }
          if (wildcard[t]) { notes.add("TDF 시트"); return [raw[m].n, ...wildcard[t]]; }
          const mk = raw[m] ? raw[m].kind : s.kind; notes.add(`기본값(${mk === "plant" ? "식물→콜라겐" : "콜라겐→콜라겐"})`); return [raw[m].n, ...def(mk, t)];
        });
        if (parts.length === 1) tdf[name][t] = [Number(parts[0][1]), Number(parts[0][2])];
        else {
          const nt = parts.reduce((a, p) => a + p[0], 0); const mu = parts.reduce((a, p) => a + p[0] * p[1], 0) / nt;
          const v = parts.reduce((a, p) => a + p[0] * (p[2] * p[2] + (p[1] - mu) ** 2), 0) / nt;
          tdf[name][t] = [mu, Math.sqrt(v)]; notes.add("구성 식이원 가중");
        }
      }
      tdfOrigin[name] = [...notes].sort(cmpStr).join(", ");
    }
    if (Object.values(tdfOrigin).some((v) => v.includes("기본값"))) issue("warning", "일부 식이원에 기본 TDF를 적용했습니다. TDF는 결과를 크게 좌우하므로 연구 맥락에 맞는 값을 'TDF' 시트에 입력하고 근거 문헌을 보고서에 기록하세요.");
    return { tdf, tdfOrigin };
  }

  function parseFilter(text) {
    const out = {};
    for (const part of String(text || "").split(/[;&]/)) {
      if (!part.includes("=")) continue;
      const i = part.indexOf("="); const k = columnKey(part.slice(0, i));
      out[k] = part.slice(i + 1).split(/[|,]/).map((x) => x.trim()).filter(Boolean);
    }
    return out;
  }
  function parsePlans(rows, wb) {
    if (!rows || !rows.length) return [];
    const plans = [];
    for (const r of rows) {
      const cols = {}; for (const c of Object.keys(r)) cols[norm(c)] = c;
      const get = (...names) => { for (const n of names) { const c = cols[norm(n)]; if (c !== undefined) { const v = String(r[c] ?? "").trim(); return v.toLowerCase() === "nan" ? "" : v; } } return ""; };
      const name = get("분석명", "name", "모형명"); if (!name) continue;
      const factors = [];
      for (const i of [1, 2]) { const f = get(`요인${i}`, `factor${i}`); if (f) factors.push([columnKey(f), ["무작위", "random", "랜덤", "r"].includes(norm(get(`요인${i}유형`, `factor${i}type`)))]); }
      const src = get("식이원", "sources"), trc = get("동위원소", "tracers"), at = get("사전분포", "prior", "alpha"), ct = get("식이원결합", "combine"), err = get("오차구조", "error"), cont = get("연속변수", "continuous");
      let alpha = null; if (at.includes("=")) { alpha = {}; for (const p of at.split(/[;,]/)) if (p.includes("=")) { const [k, v] = p.split("="); alpha[k.trim()] = Number(v); } }
      let combine = null; if (ct) { combine = {}; for (const part of ct.split(";")) if (part.includes("=")) { const i = part.indexOf("="); combine[part.slice(0, i).trim()] = part.slice(i + 1).split(/[+,|]/).map((x) => x.trim()).filter(Boolean); } }
      plans.push({ name, filter: parseFilter(get("소비자조건", "filter", "consumers")), sources: src ? src.split(/[,;|]/).map((s) => s.trim()).filter(Boolean) : null,
        tracers: trc ? trc.split(/[,;/\s]+/).map(tracerKey).filter(Boolean) : null, factors, nested: truthy(get("중첩", "nested")),
        continuous: cont ? columnKey(cont) : null, error: err ? (ERROR_ALIASES[norm(err).replace(/×/g, "*")] || null) : null, alpha, combine, auto: false });
    }
    return plans;
  }
  function selectConsumers(wb, filter, ids) {
    return wb.samples.filter((r) => r._role === "consumer" && r._use &&
      Object.entries(filter || {}).every(([k, vals]) => { if (!wb.samples.some((x) => k in x)) throw new Error(`소비자조건 열 '${k}'이(가) 자료에 없습니다.`); return vals.includes(String(r[k] ?? "").trim()); }) &&
      (!ids || ids.includes(r.sample_id)));
  }
  function consumerGroups(wb) {
    const c = wb.samples.filter((r) => r._role === "consumer" && r._use);
    if (!c.some((r) => r.sample_type)) return [""];
    const cnt = {}; for (const r of c) cnt[r.sample_type] = (cnt[r.sample_type] || 0) + 1;
    return Object.entries(cnt).sort((a, b) => b[1] - a[1]).filter(([, n]) => n >= wb.settings.min_group_n).map(([g]) => g);
  }
  function autoPlans(wb, existing) {
    const names = new Set((existing || []).map((p) => p.name)); const plans = []; const minN = wb.settings.min_group_n;
    for (const grp of consumerGroups(wb)) {
      const filter = grp ? { sample_type: [grp] } : {}; const prefix = grp ? grp + " " : "";
      const sub = selectConsumers(wb, filter); if (sub.length < 2) continue;
      const mk = (o) => Object.assign({ filter: { ...filter }, sources: null, tracers: null, factors: [], nested: false, continuous: null, error: null, alpha: null, combine: null, auto: true }, o);
      if (!names.has(prefix + "기본모형")) plans.push(mk({ name: prefix + "기본모형" }));
      const indName = `${prefix}개체별 식단(개체 무작위효과)`;
      if (sub.length <= wb.settings.individual_max_n && !names.has(indName)) plans.push(mk({ name: indName, factors: [["sample_id", true]] }));
      for (const [key, rnd] of FIXED_KEYS.map((k) => [k, false]).concat(RANDOM_KEYS.map((k) => [k, true]))) {
        if (!sub.some((r) => key in r)) continue;
        const cnt = {}; for (const r of sub) { const v = String(r[key] ?? "").trim(); if (v) cnt[v] = (cnt[v] || 0) + 1; }
        if (Object.values(cnt).filter((n) => n >= minN).length < 2) continue;
        const name = `${prefix}${label(key)}별`; if (!names.has(name)) plans.push(mk({ name, factors: [[key, rnd]] }));
      }
      for (const key of CONT_KEYS) {
        const v = sub.map((r) => r[key]).filter(Number.isFinite);
        if (v.length >= wb.settings.min_cont_n && new Set(v).size >= 3) { const name = `${prefix}${label(key)} 연속효과`; if (!names.has(name)) plans.push(mk({ name, continuous: key })); }
      }
    }
    return plans;
  }

  // ----------------------------------------------------------- build spec
  function sortLevels(vals) {
    const u = [...new Set(vals)];
    return u.every((v) => Number.isFinite(Number(v))) ? u.sort((a, b) => Number(a) - Number(b)) : u.sort(cmpStr);
  }
  function resolveSource(wb, name) {
    if (wb.sources[name]) return name;
    for (const [g, m] of Object.entries(wb.sourceMembers || {})) if (m.includes(name)) return g;
    return null;
  }
  function buildSpec(wb, plan) {
    let df = selectConsumers(wb, plan.filter, plan.ids || null);
    const tracers = plan.tracers || wb.tracers;
    const excluded = [];
    const keys = plan.factors.map((f) => f[0]).concat(plan.continuous ? [plan.continuous] : []);
    for (const k of keys) if (!wb.samples.some((r) => k in r)) throw new Error(`'${label(k)}' 열이 자료에 없습니다.`);
    for (const k of keys) {
      df = df.filter((r) => {
        const bad = k === plan.continuous ? !Number.isFinite(num(r[k])) : ["", "nan", "미상", "unknown", "?"].includes(String(r[k] ?? "").trim());
        if (bad) excluded.push([r.sample_id, `${label(k)} 결측/미상`]); return !bad;
      });
    }
    const minN = wb.settings.min_group_n;
    for (const [k, rnd] of plan.factors) {
      if (rnd) continue;
      const cnt = {}; for (const r of df) { const v = String(r[k]); cnt[v] = (cnt[v] || 0) + 1; }
      df = df.filter((r) => { const small = cnt[String(r[k])] < minN; if (small) excluded.push([r.sample_id, `${label(k)}='${r[k]}' 수준의 개체 < ${minN}`]); return !small; });
    }
    df = df.filter((r) => tracers.every((t) => Number.isFinite(r[t])));
    if (df.length < 2) throw new Error("조건을 만족하는 소비자가 2개 미만입니다.");
    const src = [], unknown = [];
    for (const nm of plan.sources || Object.keys(wb.sources)) { const f = resolveSource(wb, nm); if (f === null) unknown.push(nm); else if (!src.includes(f)) src.push(f); }
    if (unknown.length) throw new Error(`식이원 이름을 찾을 수 없습니다: ${unknown.join(", ")}`);
    src.sort(cmpStr);
    const S = src.map((s) => wb.sources[s]);
    const conc = S.every((s) => tracers.every((t) => t in s.conc)) && S.some((s) => Object.keys(s.conc).length) ? S.map((s) => tracers.map((t) => s.conc[t])) : null;
    const factors = plan.factors.map(([k, rnd]) => {
      const vals = df.map((r) => String(r[k]).trim()); const labels = sortLevels(vals);
      return { key: k, name: label(k), labels, index: vals.map((v) => labels.indexOf(v)), random: rnd, parent: null };
    });
    if (plan.nested && factors.length === 2) {
      const parent = new Array(factors[1].labels.length).fill(-1);
      factors[0].index.forEach((a, i) => { const b = factors[1].index[i]; if (parent[b] !== -1 && parent[b] !== a) throw new Error(`'${factors[1].name}'이(가) '${factors[0].name}' 안에 중첩되지 않습니다.`); parent[b] = a; });
      factors[1].parent = parent;
    }
    let continuous = null;
    if (plan.continuous) {
      const values = df.map((r) => num(r[plan.continuous])); const c = mean(values); let s = values.length > 1 ? sd(values) : 1; if (!(s > 0)) s = 1;
      continuous = { key: plan.continuous, name: label(plan.continuous), values, center: c, scale: s };
    }
    const alpha = src.map((s) => (plan.alpha && plan.alpha[s] ? plan.alpha[s] : 1));
    const spec = { name: plan.name, tracers, ids: df.map((r) => r.sample_id), X: df.map((r) => tracers.map((t) => r[t])), sources: src,
      srcMean: S.map((s) => tracers.map((t) => s.mean[t])), srcSd: S.map((s) => tracers.map((t) => s.sd[t])), srcN: S.map((s) => s.n), conc,
      tdfMean: src.map((s) => tracers.map((t) => wb.tdf[s][t][0])), tdfSd: src.map((s) => tracers.map((t) => wb.tdf[s][t][1])),
      factors, continuous, error: plan.error || wb.settings.error, alpha };
    validateSpec(spec);
    return { spec, excluded };
  }
  function validateSpec(s) {
    if (s.sources.length < 2) throw new Error("식이원이 2개 이상 필요합니다.");
    if (s.factors.length > 2) throw new Error("MixSIAR처럼 요인은 모형당 최대 2개입니다.");
    if (s.srcSd.some((r) => r.some((v) => !(v > 0)))) throw new Error("식이원 SD는 0보다 커야 합니다.");
    if (s.srcN.some((n) => !(n >= 2))) throw new Error("식이원마다 n ≥ 2가 필요합니다.");
    if (s.error !== "process" && s.X.length < 2) throw new Error("소비자가 1명이면 process 오차 구조를 쓰세요.");
  }

  // ============================================================== MODEL
  function compile(spec) {
    const K = spec.sources.length, J = spec.tracers.length, N = spec.X.length, K1 = K - 1;
    const V = ilrBasis(K);
    const center = [], scale = [];
    for (let j = 0; j < J; j++) {
      const pooled = spec.X.map((r) => r[j]).concat(spec.srcMean.map((r) => r[j]));
      center.push(mean(pooled)); const s = sd(pooled); scale.push(s > 0 ? s : 1);
    }
    const Xn = new Float64Array(N * J);
    for (let i = 0; i < N; i++) for (let j = 0; j < J; j++) Xn[i * J + j] = (spec.X[i][j] - center[j]) / scale[j];
    const m = [], s2 = [], d = [], dv = [];
    for (let k = 0; k < K; k++) for (let j = 0; j < J; j++) {
      m.push((spec.srcMean[k][j] - center[j]) / scale[j]); s2.push((spec.srcSd[k][j] / scale[j]) ** 2);
      d.push(spec.tdfMean[k][j] / scale[j]); dv.push((spec.tdfSd[k][j] / scale[j]) ** 2);
    }
    const x = spec.continuous ? spec.continuous.values.map((v) => (v - spec.continuous.center) / spec.continuous.scale) : null;
    // layout
    const sl = {}; let pos = 0; const add = (n, size) => { sl[n] = [pos, pos + size]; pos += size; };
    add("g", K1);
    spec.factors.forEach((f, fi) => { const L = f.labels.length; if (f.random) { add("z" + fi, L * K1); add("sig" + fi, K1); } else add("beta" + fi, (L - 1) * K1); });
    if (x) add("b", K1);
    add("mu", K * J); add("t", K * J);
    if (spec.error === "resid*process") add("eps", J); else if (spec.error === "resid") add("rch", J * (J + 1) / 2);
    const D = pos;
    const range = (a, b) => Array.from({ length: b - a }, (_, i) => a + i);
    const blocks = [];
    const meanIdx = range(...sl.g); const meanTerms = [["g", range(...sl.g)]];
    spec.factors.forEach((f, fi) => { if (!f.random && f.labels.length > 1) { meanIdx.push(...range(...sl["beta" + fi])); meanTerms.push(["normal", range(...sl["beta" + fi])]); } });
    if (sl.b) { meanIdx.push(...range(...sl.b)); meanTerms.push(["slope", range(...sl.b)]); }
    blocks.push({ idx: meanIdx, rows: null, terms: meanTerms });
    const levelGroups = []; // random factors with many levels: one vectorised level-wise step per iteration
    spec.factors.forEach((f, fi) => {
      if (!f.random) return;
      const [s0] = sl["z" + fi];
      if (f.labels.length > VECTOR_LEVELS) {
        levelGroups.push({ fi, z0: s0, L: f.labels.length });
        blocks.push({ idx: range(...sl["sig" + fi]), rows: null, terms: [["ulogit", range(...sl["sig" + fi])]] });
        return;
      }
      for (let lev = 0; lev < f.labels.length; lev++) {
        const idx = range(s0 + lev * K1, s0 + (lev + 1) * K1);
        blocks.push({ idx, rows: f.index.map((v, i) => (v === lev ? i : -1)).filter((i) => i >= 0), terms: [["normal", idx]] });
      }
      blocks.push({ idx: range(...sl["sig" + fi]), rows: null, terms: [["ulogit", range(...sl["sig" + fi])]] });
    });
    for (let k = 0; k < K; k++) {
      const imu = range(sl.mu[0] + k * J, sl.mu[0] + (k + 1) * J), it = range(sl.t[0] + k * J, sl.t[0] + (k + 1) * J);
      blocks.push({ idx: imu.concat(it), rows: null, terms: [["src", [k, imu, it]]] });
    }
    if (sl.eps) blocks.push({ idx: range(...sl.eps), rows: null, terms: [["ulogit", range(...sl.eps)]] });
    if (sl.rch) blocks.push({ idx: range(...sl.rch), rows: null, terms: [["wish", range(...sl.rch)]] });
    const pop = blocks.filter((b) => b.rows === null);
    if (pop.length > 1) blocks.push({ idx: [].concat(...pop.map((b) => b.idx)), rows: null, terms: [].concat(...pop.map((b) => b.terms)) });
    const alphaSum = spec.alpha.reduce((a, b) => a + b, 0);
    const invS2 = scale.map((v) => 1 / (v * v));
    const cm = { spec, K, J, N, K1, V, center, scale, Xn, m, s2, d, dv, x, sl, D, blocks, levelGroups, alphaSum, invS2 };
    // scratch buffers
    const ilr = new Float64Array(K1), p = new Float64Array(K), muS = new Float64Array(K * J), varS = new Float64Array(K * J);
    const effs = spec.factors.map((f) => new Float64Array(f.labels.length * K1));

    cm.blockPrior = function (bi, th) {
      let lp = 0;
      for (const [kind, idx] of blocks[bi].terms) {
        if (kind === "g") {
          const c = new Float64Array(K); let mx = -Infinity;
          for (let k = 0; k < K; k++) { let s = 0; for (let j = 0; j < K1; j++) s += V[k][j] * th[idx[j]]; c[k] = s; if (s > mx) mx = s; }
          let se = 0, a = 0; for (let k = 0; k < K; k++) { se += Math.exp(c[k] - mx); a += spec.alpha[k] * (c[k] - mx); }
          lp += a - alphaSum * Math.log(se);
        } else if (kind === "normal") { for (const i of idx) lp -= 0.5 * th[i] * th[i]; }
        else if (kind === "slope") { for (const i of idx) lp -= 0.5 * SLOPE_PREC * th[i] * th[i]; }
        else if (kind === "ulogit") { for (const i of idx) lp += logUL(th[i]); }
        else if (kind === "src") {
          const [k, imu, it] = idx; const n = spec.srcN[k];
          for (let j = 0; j < J; j++) {
            const q = k * J + j; const mu = th[imu[j]], t = th[it[j]];
            lp += -0.5 * (n / s2[q]) * (mu - m[q]) ** 2 + (n / 2) * t - (s2[q] * (n - 1) / 2) * Math.exp(t);
          }
        } else if (kind === "wish") lp += wishPrior(th, idx[0], J, invS2, null);
      }
      return lp;
    };
    /** pointwise log-lik into out (length N, or rows.length) */
    cm.loglik = function (th, rows, out) {
      for (let k = 0; k < K; k++) for (let j = 0; j < J; j++) { const q = k * J + j; muS[q] = th[sl.mu[0] + q] + d[q]; varS[q] = Math.exp(-th[sl.t[0] + q]) + dv[q]; }
      spec.factors.forEach((f, fi) => {
        const e = effs[fi]; const L = f.labels.length;
        if (f.random) { const z0 = sl["z" + fi][0], s0 = sl["sig" + fi][0]; for (let l = 0; l < L; l++) for (let j = 0; j < K1; j++) e[l * K1 + j] = th[z0 + l * K1 + j] * UMAX * logistic(th[s0 + j]); }
        else { e.fill(0); if (L > 1) { const b0 = sl["beta" + fi][0]; for (let l = 1; l < L; l++) for (let j = 0; j < K1; j++) e[l * K1 + j] = th[b0 + (l - 1) * K1 + j]; } }
      });
      const epsv = sl.eps ? Array.from({ length: J }, (_, j) => UMAX * logistic(th[sl.eps[0] + j])) : null;
      const Lc = sl.rch ? cholFrom(th, sl.rch[0], J) : null;
      let llc = -0.5 * J * LOG_2PI; if (Lc) for (let j = 0; j < J; j++) llc += Math.log(Lc[j * J + j]);
      const res = new Float64Array(J);
      const n = rows ? rows.length : N;
      for (let r = 0; r < n; r++) {
        const i = rows ? rows[r] : r;
        for (let j = 0; j < K1; j++) ilr[j] = th[sl.g[0] + j];
        spec.factors.forEach((f, fi) => { const lv = f.index[i]; for (let j = 0; j < K1; j++) ilr[j] += effs[fi][lv * K1 + j]; });
        if (x) for (let j = 0; j < K1; j++) ilr[j] += x[i] * th[sl.b[0] + j];
        ilrToP(ilr, V, p);
        let ll = 0;
        for (let j = 0; j < J; j++) {
          let mm = 0, pv = 0;
          if (spec.conc) { // concentration-weighted mean; process variance with p^2 as in MixSIAR
            let w = 0; for (let k = 0; k < K; k++) w += p[k] * spec.conc[k][j];
            for (let k = 0; k < K; k++) { mm += p[k] * spec.conc[k][j] / w * muS[k * J + j]; pv += p[k] * p[k] * varS[k * J + j]; }
          } else for (let k = 0; k < K; k++) { mm += p[k] * muS[k * J + j]; pv += p[k] * p[k] * varS[k * J + j]; }
          res[j] = Xn[i * J + j] - mm;
          if (!Lc) { const v = spec.error === "resid*process" ? pv * epsv[j] : pv; ll += -0.5 * (LOG_2PI + Math.log(v) + res[j] * res[j] / v); }
        }
        if (Lc) { ll = llc; for (let k = 0; k < J; k++) { let s = 0; for (let j = k; j < J; j++) s += res[j] * Lc[j * J + k]; ll -= 0.5 * s * s; } }
        out[r] = ll;
      }
      return out;
    };
    cm.initial = function (rng) {
      const th = new Float64Array(D);
      const g = Array.from({ length: K }, () => rng.gamma(2)); const tot = g.reduce((a, b) => a + b, 0);
      th.set(pToIlr(g.map((v) => v / tot), V), sl.g[0]);
      spec.factors.forEach((f, fi) => {
        if (f.random) { for (let i = sl["z" + fi][0]; i < sl["z" + fi][1]; i++) th[i] = 0.3 * rng.normal(); for (let i = sl["sig" + fi][0]; i < sl["sig" + fi][1]; i++) th[i] = Math.log(0.5 / (UMAX - 0.5)) + 0.1 * rng.normal(); }
        else if (f.labels.length > 1) for (let i = sl["beta" + fi][0]; i < sl["beta" + fi][1]; i++) th[i] = 0.3 * rng.normal();
      });
      if (sl.b) for (let i = sl.b[0]; i < sl.b[1]; i++) th[i] = 0.3 * rng.normal();
      for (let k = 0; k < K; k++) for (let j = 0; j < J; j++) {
        const q = k * J + j; th[sl.mu[0] + q] = m[q] + rng.normal() * Math.sqrt(s2[q] / spec.srcN[k]); th[sl.t[0] + q] = -Math.log(s2[q]) + 0.1 * rng.normal();
      }
      if (sl.eps) for (let j = 0; j < J; j++) th[sl.eps[0] + j] = Math.log(1 / (UMAX - 1)) + 0.1 * rng.normal();
      if (sl.rch) for (let i = sl.rch[0]; i < sl.rch[1]; i++) th[i] = 0.1 * rng.normal();
      return th;
    };
    return cm;
  }

  // ============================================================== NUTS
  // Gradient-based No-U-Turn sampler (Hoffman & Gelman 2014) for all models;
  // mirrors scripts/dietmix/hmc.py.
  const DENSE_MAX = 250;
  function logpostGrad(cm, th, grad) {
    const { spec, K, J, N, K1, V, sl, Xn } = cm; grad.fill(0);
    const B = cm._gb || (cm._gb = { ilr: new Float64Array(N * K1), Gi: new Float64Array(N * K1), kj: Array.from({ length: 5 }, () => new Float64Array(K * J)), j: Array.from({ length: 5 }, () => new Float64Array(J)), k: Array.from({ length: 3 }, () => new Float64Array(K)) });
    const ilr = B.ilr;
    for (let i = 0; i < N; i++) for (let j = 0; j < K1; j++) ilr[i * K1 + j] = th[sl.g[0] + j];
    const eff = spec.factors.map((f, fi) => {
      const L = f.labels.length; const e = new Float64Array(L * K1); let s = null;
      if (f.random) { s = new Float64Array(K1); for (let j = 0; j < K1; j++) s[j] = UMAX * logistic(th[sl["sig" + fi][0] + j]); const z0 = sl["z" + fi][0]; for (let l = 0; l < L; l++) for (let j = 0; j < K1; j++) e[l * K1 + j] = th[z0 + l * K1 + j] * s[j]; }
      else if (L > 1) { const b0 = sl["beta" + fi][0]; for (let l = 1; l < L; l++) for (let j = 0; j < K1; j++) e[l * K1 + j] = th[b0 + (l - 1) * K1 + j]; }
      for (let i = 0; i < N; i++) { const lv = f.index[i]; for (let j = 0; j < K1; j++) ilr[i * K1 + j] += e[lv * K1 + j]; }
      return s;
    });
    if (cm.x) for (let i = 0; i < N; i++) for (let j = 0; j < K1; j++) ilr[i * K1 + j] += cm.x[i] * th[sl.b[0] + j];
    const [muS, varS, ev, gMu, gVs] = B.kj; gMu.fill(0); gVs.fill(0);
    for (let q = 0; q < K * J; q++) { muS[q] = th[sl.mu[0] + q] + cm.d[q]; ev[q] = Math.exp(-th[sl.t[0] + q]); varS[q] = ev[q] + cm.dv[q]; }
    const err = spec.error; const [E, PV, rv, Bp, dE] = B.j; dE.fill(0);
    for (let j = 0; j < J; j++) E[j] = err === "resid*process" ? UMAX * logistic(th[sl.eps[0] + j]) : 1;
    const RJ = new Float64Array(J), RL = new Float64Array(J), MJ = new Float64Array(J), DEN = new Float64Array(J); const conc = spec.conc;
    const Lc = err === "resid" ? cholFrom(th, sl.rch[0], J) : null; const dL = Lc ? new Float64Array(J * J) : null;
    let llc = -0.5 * J * LOG_2PI; if (Lc) for (let j = 0; j < J; j++) llc += Math.log(Lc[j * J + j]);
    const [p, Gp, cg] = B.k; const Gi = B.Gi;
    let ll = 0;
    for (let i = 0; i < N; i++) {
      let mx = -Infinity;
      for (let k = 0; k < K; k++) { let s = 0; const Vk = V[k]; for (let j = 0; j < K1; j++) s += Vk[j] * ilr[i * K1 + j]; p[k] = s; if (s > mx) mx = s; }
      let tot = 0; for (let k = 0; k < K; k++) { p[k] = Math.exp(p[k] - mx); tot += p[k]; } for (let k = 0; k < K; k++) p[k] /= tot;
      for (let j = 0; j < J; j++) {
        let m = 0, pv = 0, den = 1;
        if (conc) { den = 0; for (let k = 0; k < K; k++) { den += p[k] * conc[k][j]; m += p[k] * conc[k][j] * muS[k * J + j]; } m /= den; }
        else for (let k = 0; k < K; k++) m += p[k] * muS[k * J + j];
        for (let k = 0; k < K; k++) pv += p[k] * p[k] * varS[k * J + j];
        RJ[j] = Xn[i * J + j] - m; PV[j] = pv; MJ[j] = m; DEN[j] = den;
      }
      if (Lc) { // multivariate normal, precision L L': d ll / d mean = L L' r
        ll += llc;
        for (let k = 0; k < J; k++) { let s = 0; for (let j = k; j < J; j++) s += RJ[j] * Lc[j * J + k]; RL[k] = s; ll -= 0.5 * s * s; }
        for (let j = 0; j < J; j++) { let s = 0; for (let k = 0; k <= j; k++) { s += Lc[j * J + k] * RL[k]; dL[j * J + k] -= RJ[j] * RL[k]; } rv[j] = s; Bp[j] = 0; }
      } else for (let j = 0; j < J; j++) {
        const v = PV[j] * E[j], r = RJ[j];
        rv[j] = r / v; ll += -0.5 * (LOG_2PI + Math.log(v) + r * rv[j]);
        const A = 0.5 * (rv[j] * rv[j] - 1 / v);
        Bp[j] = A * E[j]; if (err === "resid*process") dE[j] += A * PV[j];
      }
      let pg = 0;
      for (let k = 0; k < K; k++) {
        let s = 0;
        for (let j = 0; j < J; j++) {
          // concentration dependence: d mean_j / d p_k = c_kj (mu_kj - mean_j) / den_j, d mean_j / d mu_kj = p_k c_kj / den_j
          if (conc) { const q = rv[j] / DEN[j]; s += q * conc[k][j] * (muS[k * J + j] - MJ[j]); gMu[k * J + j] += p[k] * conc[k][j] * q; }
          else { s += rv[j] * muS[k * J + j]; gMu[k * J + j] += p[k] * rv[j]; }
          s += 2 * p[k] * Bp[j] * varS[k * J + j]; gVs[k * J + j] += p[k] * p[k] * Bp[j];
        }
        Gp[k] = s; pg += p[k] * s;
      }
      for (let j = 0; j < K1; j++) { let s = 0; for (let k = 0; k < K; k++) s += p[k] * (Gp[k] - pg) * V[k][j]; Gi[i * K1 + j] = s; }
    }
    for (let q = 0; q < K * J; q++) { grad[sl.mu[0] + q] += gMu[q]; grad[sl.t[0] + q] += -ev[q] * gVs[q]; }
    if (err === "resid*process") for (let j = 0; j < J; j++) { const sg = logistic(th[sl.eps[0] + j]); grad[sl.eps[0] + j] += dE[j] * UMAX * sg * (1 - sg); }
    if (Lc) { let q = sl.rch[0]; for (let i = 0; i < J; i++) for (let k = 0; k <= i; k++) { const L = Lc[i * J + k]; grad[q++] += i === k ? (dL[i * J + i] + N / L) * L : dL[i * J + k]; } }
    for (let i = 0; i < N; i++) for (let j = 0; j < K1; j++) grad[sl.g[0] + j] += Gi[i * K1 + j];
    spec.factors.forEach((f, fi) => {
      const L = f.labels.length; if (L < 2 && !f.random) return;
      const Gl = new Float64Array(L * K1); for (let i = 0; i < N; i++) { const lv = f.index[i]; for (let j = 0; j < K1; j++) Gl[lv * K1 + j] += Gi[i * K1 + j]; }
      if (f.random) {
        const s = eff[fi], z0 = sl["z" + fi][0], s0 = sl["sig" + fi][0];
        for (let l = 0; l < L; l++) for (let j = 0; j < K1; j++) { grad[z0 + l * K1 + j] += Gl[l * K1 + j] * s[j]; }
        for (let j = 0; j < K1; j++) { let ds = 0; for (let l = 0; l < L; l++) ds += Gl[l * K1 + j] * th[z0 + l * K1 + j]; const sg = logistic(th[s0 + j]); grad[s0 + j] += ds * UMAX * sg * (1 - sg); }
      } else { const b0 = sl["beta" + fi][0]; for (let l = 1; l < L; l++) for (let j = 0; j < K1; j++) grad[b0 + (l - 1) * K1 + j] += Gl[l * K1 + j]; }
    });
    if (cm.x) for (let i = 0; i < N; i++) for (let j = 0; j < K1; j++) grad[sl.b[0] + j] += cm.x[i] * Gi[i * K1 + j];
    // priors
    let lp = 0;
    { const c = cg; let mx = -Infinity; for (let k = 0; k < K; k++) { let s = 0; for (let j = 0; j < K1; j++) s += V[k][j] * th[sl.g[0] + j]; c[k] = s; if (s > mx) mx = s; }
      let se = 0; for (let k = 0; k < K; k++) se += Math.exp(c[k] - mx); const lse = mx + Math.log(se);
      for (let k = 0; k < K; k++) { lp += spec.alpha[k] * (c[k] - lse); const w = spec.alpha[k] - cm.alphaSum * Math.exp(c[k] - lse); for (let j = 0; j < K1; j++) grad[sl.g[0] + j] += V[k][j] * w; } }
    const normal = (a, b) => { for (let i = a; i < b; i++) { lp -= 0.5 * th[i] * th[i]; grad[i] -= th[i]; } };
    const ulogit = (a, b) => { for (let i = a; i < b; i++) { lp += logUL(th[i]); grad[i] += 1 - 2 * logistic(th[i]); } };
    spec.factors.forEach((f, fi) => { if (f.random) { normal(...sl["z" + fi]); ulogit(...sl["sig" + fi]); } else if (f.labels.length > 1) normal(...sl["beta" + fi]); });
    if (sl.b) for (let i = sl.b[0]; i < sl.b[1]; i++) { lp -= 0.5 * SLOPE_PREC * th[i] * th[i]; grad[i] -= SLOPE_PREC * th[i]; }
    for (let k = 0; k < K; k++) for (let j = 0; j < J; j++) {
      const q = k * J + j, n = spec.srcN[k], mu = th[sl.mu[0] + q], t = th[sl.t[0] + q];
      lp += -0.5 * (n / cm.s2[q]) * (mu - cm.m[q]) ** 2 + (n / 2) * t - (cm.s2[q] * (n - 1) / 2) * Math.exp(t);
      grad[sl.mu[0] + q] += -(n / cm.s2[q]) * (mu - cm.m[q]); grad[sl.t[0] + q] += n / 2 - (cm.s2[q] * (n - 1) / 2) * Math.exp(t);
    }
    if (sl.eps) ulogit(...sl.eps);
    if (sl.rch) lp += wishPrior(th, sl.rch[0], J, cm.invS2, grad);
    const val = ll + lp;
    if (!Number.isFinite(val)) return -Infinity;
    for (let i = 0; i < grad.length; i++) if (!Number.isFinite(grad[i])) return -Infinity;
    return val;
  }
  function nutsSettings(nIter, burn, thin) {
    const keep = Math.max(1, Math.floor((nIter - burn) / thin));
    return { warm: Math.max(150, Math.min(2000, Math.floor(burn / thin))), keep, depth: nIter <= 1000 ? 7 : 10 };
  }
  function makeMetric(inv, D, dense) {
    if (!dense) return { sample: (rng) => { const r = new Float64Array(D); for (let i = 0; i < D; i++) r[i] = rng.normal() / Math.sqrt(inv[i]); return r; },
      vel: (r) => { const v = new Float64Array(D); for (let i = 0; i < D; i++) v[i] = inv[i] * r[i]; return v; } };
    const L = cholesky(inv, D); if (!L) return null;
    return {
      sample: (rng) => { // r = L^-T z  ->  r ~ N(0, inv^-1)
        const z = new Float64Array(D); for (let i = 0; i < D; i++) z[i] = rng.normal();
        for (let i = D - 1; i >= 0; i--) { let s = z[i]; for (let k = i + 1; k < D; k++) s -= L[k * D + i] * z[k]; z[i] = s / L[i * D + i]; }
        return z;
      },
      vel: (r) => { const v = new Float64Array(D); for (let i = 0; i < D; i++) { let s = 0; const o = i * D; for (let k = 0; k < D; k++) s += inv[o + k] * r[k]; v[i] = s; } return v; },
    };
  }
  const dot = (a, b) => { let s = 0; for (let i = 0; i < a.length; i++) s += a[i] * b[i]; return s; };
  function runNuts(cm, theta0, rng, warm, nDraws, maxDepth, onProgress) {
    const D = theta0.length; const target = 0.8;
    const f = (th) => { const g = new Float64Array(D); const lp = logpostGrad(cm, th, g); return [lp, g]; };
    let M = makeMetric(new Float64Array(D).fill(1), D, false); const useDense = D <= DENSE_MAX;
    const kin = (r) => 0.5 * dot(r, M.vel(r));
    const leap = (th, r, g, eps) => {
      const r1 = new Float64Array(D); for (let i = 0; i < D; i++) r1[i] = r[i] + 0.5 * eps * g[i];
      const v = M.vel(r1); const t1 = new Float64Array(D); for (let i = 0; i < D; i++) t1[i] = th[i] + eps * v[i];
      const [lp1, g1] = f(t1); for (let i = 0; i < D; i++) r1[i] += 0.5 * eps * g1[i];
      return [t1, r1, lp1, g1];
    };
    const noU = (rho, a, b) => dot(M.vel(a), rho) > 0 && dot(M.vel(b), rho) > 0;
    const add = (a, b) => { const o = new Float64Array(D); for (let i = 0; i < D; i++) o[i] = a[i] + b[i]; return o; };
    const lae = (a, b) => (a === -Infinity ? b : b === -Infinity ? a : Math.max(a, b) + Math.log1p(Math.exp(-Math.abs(a - b))));
    function initStep(th, lp, g) {
      let eps = 0.1; const r = M.sample(rng); const h0 = lp - kin(r);
      let [, r1, lp1] = leap(th, r, g, eps); let h1 = Number.isFinite(lp1) ? lp1 - kin(r1) : -Infinity;
      const a = h1 - h0 > Math.log(0.5) ? 1 : -1;
      for (let t = 0; t < 60; t++) { const e2 = eps * Math.pow(2, a); [, r1, lp1] = leap(th, r, g, e2); h1 = Number.isFinite(lp1) ? lp1 - kin(r1) : -Infinity; if (a * (h1 - h0) <= a * Math.log(0.5)) break; eps = e2; }
      return Math.max(eps, 1e-6);
    }
    function build(th, r, g, dir, depth, eps, H0) {
      if (depth === 0) {
        const [t1, r1, lp1, g1] = leap(th, r, g, dir * eps);
        const H1 = Number.isFinite(lp1) ? lp1 - kin(r1) : -Infinity; const dH = H1 - H0; const div = !(dH > -1000);
        return { t: t1, r: r1, g: g1, prop: t1, plp: lp1, pg: g1, logw: Number.isFinite(dH) ? dH : -Infinity, rho: r1, stop: div, div, sa: Number.isFinite(dH) ? Math.exp(Math.min(0, dH)) : 0, na: 1, rf: r1 };
      }
      const a = build(th, r, g, dir, depth - 1, eps, H0); if (a.stop) return a;
      const b = build(a.t, a.r, a.g, dir, depth - 1, eps, H0);
      const out = { t: b.t, r: b.r, g: b.g, sa: a.sa + b.sa, na: a.na + b.na, div: a.div || b.div, rf: a.rf };
      if (b.stop) return Object.assign(out, { prop: a.prop, plp: a.plp, pg: a.pg, logw: a.logw, rho: a.rho, stop: true });
      const logw = lae(a.logw, b.logw); const takeB = Math.log(rng() + 1e-300) < b.logw - logw;
      const rho = add(a.rho, b.rho);
      let stop = !noU(rho, a.rf, b.r);
      if (!stop) stop = !noU(add(a.rho, b.rf), a.rf, b.rf) || !noU(add(a.r, b.rho), a.r, b.r);
      return Object.assign(out, { prop: takeB ? b.prop : a.prop, plp: takeB ? b.plp : a.plp, pg: takeB ? b.pg : a.pg, logw, rho, stop });
    }
    let th = Float64Array.from(theta0); let [lp, g] = f(th);
    let eps = initStep(th, lp, g); let muDa = Math.log(10 * eps), hbar = 0, logEb = 0, mA = 0;
    const initBuf = Math.max(15, Math.floor(0.15 * warm)), termBuf = Math.max(25, Math.floor(0.1 * warm));
    const windows = []; { let s = initBuf, w = 25; while (s < warm - termBuf) { let e = s + w; if (e + 2 * w > warm - termBuf) e = warm - termBuf; windows.push([s, e]); s = e; w *= 2; } }
    let wn = 0, wmean = new Float64Array(D), wm2 = new Float64Array(useDense ? D * D : D);
    const draws = new Float64Array(nDraws * D); let accSum = 0, nDiv = 0, depthSum = 0;
    for (let it = 0; it < warm + nDraws; it++) {
      // one NUTS transition
      const r0 = M.sample(rng); const H0 = lp - kin(r0);
      let tl = th, rl = r0, gl = g, tr = th, rr = r0, gr = g, prop = th, plp = lp, pg = g, logw = 0, rho = Float64Array.from(r0), sa = 0, na = 0, div = 0, depth = 0;
      for (depth = 0; depth < maxDepth; depth++) {
        const dir = rng() < 0.5 ? -1 : 1; let res;
        if (dir === 1) { res = build(tr, rr, gr, 1, depth, eps, H0); tr = res.t; rr = res.r; gr = res.g; }
        else { res = build(tl, rl, gl, -1, depth, eps, H0); tl = res.t; rl = res.r; gl = res.g; }
        sa += res.sa; na += res.na; if (res.div) div = 1; if (res.stop) break;
        if (Math.log(rng() + 1e-300) < res.logw - logw) { prop = res.prop; plp = res.plp; pg = res.pg; }
        logw = lae(logw, res.logw); rho = add(rho, res.rho);
        if (!noU(rho, rl, rr)) break;
      }
      th = prop; lp = plp; g = pg; const aStat = sa / Math.max(1, na);
      if (it < warm) {
        mA++; hbar = (1 - 1 / (mA + 10)) * hbar + (target - aStat) / (mA + 10);
        const logE = muDa - Math.sqrt(mA) / 0.05 * hbar; const eta = Math.pow(mA, -0.75); logEb = eta * logE + (1 - eta) * logEb; eps = Math.exp(logE);
        for (const [a, b] of windows) {
          if (it < a || it >= b) continue;
          wn++; const dl = new Float64Array(D); for (let i = 0; i < D; i++) { dl[i] = th[i] - wmean[i]; wmean[i] += dl[i] / wn; }
          if (useDense) { for (let i = 0; i < D; i++) { const di = dl[i]; for (let k = 0; k < D; k++) wm2[i * D + k] += di * (th[k] - wmean[k]); } }
          else for (let i = 0; i < D; i++) wm2[i] += dl[i] * (th[i] - wmean[i]);
          if (it === b - 1) {
            const sh = wn / (wn + 5), reg = 1e-3 * (5 / (wn + 5)); let nm = null;
            if (useDense) { const cov = new Float64Array(D * D); for (let q = 0; q < D * D; q++) cov[q] = sh * wm2[q] / Math.max(1, wn - 1); for (let i = 0; i < D; i++) cov[i * D + i] += reg; nm = makeMetric(cov, D, true); if (!nm) { const dg = new Float64Array(D); for (let i = 0; i < D; i++) dg[i] = cov[i * D + i]; nm = makeMetric(dg, D, false); } }
            else { const dg = new Float64Array(D); for (let i = 0; i < D; i++) dg[i] = sh * wm2[i] / Math.max(1, wn - 1) + reg; nm = makeMetric(dg, D, false); }
            M = nm; wn = 0; wmean = new Float64Array(D); wm2 = new Float64Array(wm2.length);
            eps = initStep(th, lp, g); muDa = Math.log(10 * eps); hbar = 0; logEb = 0; mA = 0;
          }
          break;
        }
        if (it === warm - 1 && logEb !== 0) eps = Math.exp(logEb);
      } else { draws.set(th, (it - warm) * D); accSum += aStat; nDiv += div; depthSum += depth + 1; }
      if (onProgress && it % 20 === 0) onProgress(it / (warm + nDraws));
    }
    return { draws, nKeep: nDraws, D, acceptance: [accSum / Math.max(1, nDraws)], divergent: nDiv, treedepth: depthSum / Math.max(1, nDraws), stepSize: eps };
  }

  const samplerFor = (spec) => (spec.sampler === "rwm" ? "rwm" : "nuts");
  /** One chain; returns {draws: Float64Array(nKeep*D), nKeep, D, acceptance}. */
  function runChain(spec, run, seed, onProgress) {
    const cm = compile(spec); const rng = makeRng(seed);
    const [nIter, burn, thin] = [run.chainLength, run.burn, run.thin];
    let th = cm.initial(rng); let ll = new Float64Array(cm.N); cm.loglik(th, null, ll);
    for (let t = 0; t < 50 && !ll.every(Number.isFinite); t++) { th = cm.initial(rng); cm.loglik(th, null, ll); }
    if (samplerFor(spec) === "nuts") { const ns = nutsSettings(nIter, burn, thin); return runNuts(cm, th, rng, ns.warm, ns.keep, ns.depth, onProgress); }
    let llSum = ll.reduce((a, b) => a + b, 0);
    const nb = cm.blocks.length; const dims = cm.blocks.map((b) => b.idx.length);
    const logScale = dims.map((d) => Math.log(2.38 / Math.sqrt(d)));
    const chol = dims.map((d) => { const L = new Float64Array(d * d); for (let i = 0; i < d; i++) L[i * d + i] = 0.1; return L; });
    const wN = new Float64Array(nb), wMean = dims.map((d) => new Float64Array(d)), wM2 = dims.map((d) => new Float64Array(d * d));
    const adaptStart = Math.floor(burn / 4);
    const acc = new Float64Array(nb), tried = new Float64Array(nb);
    const nKeep = Math.floor((nIter - burn) / thin); const D = cm.D;
    const draws = new Float64Array(nKeep * D); let keep = 0;
    const prop = new Float64Array(D); const llNew = new Float64Array(cm.N); const llSub = new Float64Array(cm.N);
    const z = new Float64Array(Math.max(...dims)); const dl = new Float64Array(Math.max(...dims));
    const lvlScale = cm.levelGroups.map((lg) => new Float64Array(lg.L)); const lvlAcc = new Float64Array(cm.levelGroups.length), lvlTried = new Float64Array(cm.levelGroups.length);
    for (let it = 0; it < nIter; it++) {
      const adapting = it < burn;
      for (let bi = 0; bi < nb; bi++) {
        const { idx, rows } = cm.blocks[bi]; const d = dims[bi]; const L = chol[bi];
        prop.set(th);
        for (let a = 0; a < d; a++) z[a] = rng.normal();
        const sc = Math.exp(logScale[bi]);
        for (let a = 0; a < d; a++) { let s = 0; for (let b = 0; b <= a; b++) s += L[a * d + b] * z[b]; prop[idx[a]] = th[idx[a]] + sc * s; }
        const dprior = cm.blockPrior(bi, prop) - cm.blockPrior(bi, th);
        let delta, newSum = 0;
        if (rows === null) { cm.loglik(prop, null, llNew); for (let i = 0; i < cm.N; i++) newSum += llNew[i]; delta = newSum - llSum; }
        else { cm.loglik(prop, rows, llSub); delta = 0; for (let r = 0; r < rows.length; r++) delta += llSub[r] - ll[rows[r]]; }
        const logR = dprior + delta; let accept = false, a = 0;
        if (Number.isFinite(logR)) { accept = Math.log(rng() + 1e-300) < logR; a = Math.exp(Math.min(0, logR)); }
        if (accept) {
          th.set(prop);
          if (rows === null) { ll.set(llNew); llSum = newSum; } else { for (let r = 0; r < rows.length; r++) ll[rows[r]] = llSub[r]; llSum = ll.reduce((x, y) => x + y, 0); }
        }
        tried[bi]++; acc[bi] += accept ? 1 : 0;
        if (adapting) {
          const target = d === 1 ? 0.44 : 0.234; const gamma = 1 / Math.max(1, Math.pow(it + 1, 0.6));
          logScale[bi] += gamma * (a - target) * 2;
          if (it >= adaptStart) {
            wN[bi]++; const mu = wMean[bi], M2 = wM2[bi];
            for (let q = 0; q < d; q++) { dl[q] = th[idx[q]] - mu[q]; mu[q] += dl[q] / wN[bi]; }
            for (let q = 0; q < d; q++) { const post = th[idx[q]] - mu[q]; for (let r = 0; r < d; r++) M2[r * d + q] += dl[r] * post; }
            if ((it - adaptStart) % 100 === 99 && wN[bi] > 2 * d + 10) {
              const cov = new Float64Array(d * d); let tr = 0;
              for (let q = 0; q < d * d; q++) cov[q] = M2[q] / (wN[bi] - 1);
              for (let q = 0; q < d; q++) tr += cov[q * d + q];
              for (let q = 0; q < d; q++) cov[q * d + q] += 1e-6 + 1e-3 * tr / d;
              const nl = cholesky(cov, d); if (nl) chol[bi] = nl;
            }
          }
        }
      }
      // Levels of one random factor touch disjoint rows, so all of them take an
      // independent Metropolis step from one full log-likelihood evaluation.
      cm.levelGroups.forEach((lg, gi) => {
        const { fi, z0, L } = lg; const K1 = cm.K1; const index = cm.spec.factors[fi].index; const sc = lvlScale[gi];
        prop.set(th);
        for (let l = 0; l < L; l++) { const e = Math.exp(sc[l]); for (let j = 0; j < K1; j++) prop[z0 + l * K1 + j] = th[z0 + l * K1 + j] + e * rng.normal(); }
        cm.loglik(prop, null, llNew);
        const dll = new Float64Array(L); for (let i = 0; i < cm.N; i++) dll[index[i]] += llNew[i] - ll[i];
        const ok = new Uint8Array(L); let nAcc = 0;
        for (let l = 0; l < L; l++) {
          let dp = 0; for (let j = 0; j < K1; j++) { const a = prop[z0 + l * K1 + j], b = th[z0 + l * K1 + j]; dp -= 0.5 * (a * a - b * b); }
          const logR = dll[l] + dp;
          if (Number.isFinite(logR) && Math.log(rng() + 1e-300) < logR) { ok[l] = 1; nAcc++; for (let j = 0; j < K1; j++) th[z0 + l * K1 + j] = prop[z0 + l * K1 + j]; }
          if (adapting) sc[l] += (1 / Math.max(1, Math.pow(it + 1, 0.6))) * ((Number.isFinite(logR) ? Math.exp(Math.min(0, logR)) : 0) - 0.3) * 2;
        }
        for (let i = 0; i < cm.N; i++) if (ok[index[i]]) ll[i] = llNew[i];
        llSum = ll.reduce((x, y) => x + y, 0);
        lvlAcc[gi] += nAcc / L; lvlTried[gi]++;
      });
      if (!adapting && (it - burn) % thin === thin - 1 && keep < nKeep) { draws.set(th, keep * D); keep++; }
      if (onProgress && it % 500 === 0) onProgress(it / nIter);
    }
    return { draws, nKeep: keep, D, acceptance: Array.from(acc, (v, i) => v / Math.max(1, tried[i])).concat(Array.from(lvlAcc, (v, i) => v / Math.max(1, lvlTried[i]))) };
  }

  // ------------------------------------------------------------ posterior
  /** chains: [{draws, nKeep, D}] -> posterior helper */
  function posterior(spec, chains) {
    const cm = compile(spec); const C = chains.length; const S = Math.min(...chains.map((c) => c.nKeep)); const D = cm.D;
    const all = new Float64Array(C * S * D);
    chains.forEach((c, ci) => all.set(c.draws.subarray(0, S * D), ci * S * D));
    const T = C * S; const K1 = cm.K1, K = cm.K;
    const getIlr = (t, extra) => { const o = new Float64Array(K1); for (let j = 0; j < K1; j++) o[j] = all[t * D + cm.sl.g[0] + j] + (extra ? extra(t, j) : 0); return o; };
    const eff = (fi, t, lev, j) => {
      const f = spec.factors[fi];
      if (f.random) return all[t * D + cm.sl["z" + fi][0] + lev * K1 + j] * UMAX * logistic(all[t * D + cm.sl["sig" + fi][0] + j]);
      return lev === 0 ? 0 : all[t * D + cm.sl["beta" + fi][0] + (lev - 1) * K1 + j];
    };
    const draw = (extra) => { const out = []; for (let t = 0; t < T; t++) out.push(ilrToP(getIlr(t, extra), cm.V)); return out; }; // array of Float64Array(K)
    const P = {
      C, S, T, cm, all,
      global: () => draw(null),
      level: (fi) => {
        const f = spec.factors[fi]; const out = {};
        f.labels.forEach((lab, lev) => { out[lab] = draw((t, j) => eff(fi, t, lev, j) + (fi === 1 && f.parent ? eff(0, t, f.parent[lev], j) : 0)); });
        return out;
      },
      combos: () => {
        if (spec.factors.length < 2) return null; const [f1, f2] = spec.factors; const seen = new Set(); const out = {};
        f1.index.forEach((a, i) => { const b = f2.index[i]; const key = a + "|" + b; if (seen.has(key)) return; seen.add(key); out[`${f1.labels[a]} × ${f2.labels[b]}`] = draw((t, j) => eff(0, t, a, j) + eff(1, t, b, j)); });
        const sorted = {}; for (const k of Object.keys(out).sort(cmpStr)) sorted[k] = out[k]; return sorted;
      },
      atX: (value) => { const xs = (value - spec.continuous.center) / spec.continuous.scale; return draw((t, j) => all[t * D + cm.sl.b[0] + j] * xs); },
      curve: (n = 60) => {
        const v = spec.continuous.values; const lo = Math.min(...v), hi = Math.max(...v);
        const grid = Array.from({ length: n }, (_, i) => lo + (hi - lo) * i / (n - 1));
        const bands = grid.map((g) => { const dr = P.atX(g); return spec.sources.map((_, k) => { const col = Float64Array.from(dr, (p) => p[k]).sort(); return [quantile(col, 0.025), quantile(col, 0.5), quantile(col, 0.975)]; }); });
        return { grid, bands };
      },
      levelSummary: (fi) => { // {label: [K][lo, med, hi]} without keeping every level's draws (many-level factors)
        const f = spec.factors[fi]; const out = {}; const colk = new Float64Array(T);
        f.labels.forEach((lab, lev) => {
          const dr = draw((t, j) => eff(fi, t, lev, j) + (fi === 1 && f.parent ? eff(0, t, f.parent[lev], j) : 0));
          out[lab] = spec.sources.map((_, k) => { for (let t = 0; t < T; t++) colk[t] = dr[t][k]; colk.sort(); return [quantile(colk, 0.025), quantile(colk, 0.5), quantile(colk, 0.975)]; });
        });
        return out;
      },
      individual: () => { // [N][K] quantiles
        const out = [];
        for (let i = 0; i < cm.N; i++) {
          const dr = draw((t, j) => { let s = 0; spec.factors.forEach((f, fi) => { s += eff(fi, t, f.index[i], j); }); if (cm.x) s += cm.x[i] * all[t * D + cm.sl.b[0] + j]; return s; });
          out.push(spec.sources.map((_, k) => { const col = Float64Array.from(dr, (p) => p[k]).sort(); return [quantile(col, 0.025), quantile(col, 0.5), quantile(col, 0.975)]; }));
        }
        return out;
      },
      param: (name, j) => { const o = new Float64Array(T); const [a] = cm.sl[name]; for (let t = 0; t < T; t++) o[t] = all[t * D + a + j]; return o; },
      pointwiseLoglik: () => {
        const out = []; const tmp = new Float64Array(cm.N); const jac = cm.scale.reduce((a, s) => a + Math.log(s), 0);
        for (let t = 0; t < T; t++) { cm.loglik(all.subarray(t * D, (t + 1) * D), null, tmp); out.push(Float64Array.from(tmp, (v) => v - jac)); }
        return out; // [T][N]
      },
    };
    return P;
  }
  const col = (draws, k) => Float64Array.from(draws, (p) => p[k]);
  function summaryRows(named, sources, levelName) {
    const rows = [];
    for (const [lab, dr] of Object.entries(named)) sources.forEach((s, k) => { const m = summarize(col(dr, k)); rows.push({ [levelName]: lab, "식이원": s, "평균": m.mean, "SD": m.sd, "2.5%": m.q2_5, "25%": m.q25, "50%": m.q50, "75%": m.q75, "97.5%": m.q97_5 }); });
    return rows;
  }
  function contrasts(named, sources) {
    const labs = Object.keys(named); const rows = [];
    for (let a = 0; a < labs.length; a++) for (let b = a + 1; b < labs.length; b++) sources.forEach((s, k) => {
      const A = named[labs[a]], B = named[labs[b]]; const d = Float64Array.from(A, (p, t) => p[k] - B[t][k]); const m = summarize(d);
      rows.push({ "수준 A": labs[a], "수준 B": labs[b], "식이원": s, "차이(A−B) 중앙값": m.q50, "95% 하한": m.q2_5, "95% 상한": m.q97_5, "P(A>B)": d.filter((v) => v > 0).length / d.length });
    });
    return rows;
  }
  function combineDraws(draws, sources, groups) {
    const names = Object.keys(groups);
    return { names, draws: draws.map((p) => Float64Array.from(names, (g) => groups[g].reduce((s, src) => s + p[sources.indexOf(src)], 0))) };
  }

  // ---------------------------------------------------------- diagnostics
  function splitRhat(ch) { // ch: array of Float64Array (C)
    const half = Math.floor(ch[0].length / 2); if (half < 2) return NaN;
    const sp = []; for (const c of ch) { sp.push(c.subarray(0, half)); sp.push(c.subarray(half, 2 * half)); }
    const n = half; const means = sp.map((c) => mean(Array.from(c))); const W = mean(sp.map((c) => { const a = Array.from(c); return sd(a) ** 2; }));
    const B = n * sd(means) ** 2; if (W <= 0) return B <= 0 ? 1 : Infinity;
    return Math.sqrt(((n - 1) / n * W + B / n) / W);
  }
  function autocov(x) { // direct O(n * maxLag) — adequate for a few thousand draws
    const n = x.length; const m = mean(Array.from(x)); const out = new Float64Array(n);
    const maxLag = Math.min(n - 1, 1000);
    for (let lag = 0; lag <= maxLag; lag++) { let s = 0; for (let i = 0; i + lag < n; i++) s += (x[i] - m) * (x[i + lag] - m); out[lag] = s / n; }
    return out;
  }
  function ess(ch) {
    const C = ch.length, S = ch[0].length; if (S < 4) return NaN;
    const ac = ch.map(autocov); const chainVar = ac.map((a) => a[0] * S / (S - 1)); const W = mean(chainVar);
    const means = ch.map((c) => mean(Array.from(c))); const Bn = C > 1 ? sd(means) ** 2 : 0;
    const vp = W * (S - 1) / S + Bn; if (vp <= 0) return C * S;
    const rho = (t) => 1 - (W - mean(ac.map((a) => a[t]))) / vp;
    let t = 0, total = 0, prev = Infinity; const maxLag = Math.min(S - 1, 1000);
    while (t + 1 < maxLag) { let pr = (t === 0 ? 1 : rho(t)) + rho(t + 1); if (pr < 0) break; pr = Math.min(pr, prev); total += pr; prev = pr; t += 2; }
    const tau = Math.max(-1 + 2 * total, 1 / Math.log10(C * S + 10));
    return C * S / tau;
  }
  function geweke(c) {
    const n = c.length; const a = c.subarray(0, Math.floor(0.1 * n)), b = c.subarray(Math.floor(0.5 * n));
    const vm = (x) => { const arr = Array.from(x); if (arr.length < 4) return sd(arr) ** 2 / Math.max(arr.length, 1); const e = ess([x]); return sd(arr) ** 2 / Math.max(Math.min(e, arr.length), 1); };
    const va = vm(a), vb = vm(b); if (va + vb <= 0) return 0;
    return (mean(Array.from(a)) - mean(Array.from(b))) / Math.sqrt(va + vb);
  }
  function diagnose(named, C, S) { // named: {label: Float64Array(C*S)}
    return Object.entries(named).map(([name, v]) => {
      const ch = Array.from({ length: C }, (_, c) => v.subarray(c * S, (c + 1) * S)); const zs = ch.map(geweke);
      return { parameter: name, rhat: splitRhat(ch), ess: ess(ch), geweke_max_abs_z: Math.max(...zs.map(Math.abs)), geweke_fail_chains: zs.filter((z) => Math.abs(z) > 1.96).length };
    });
  }
  function lse(a) { let m = -Infinity; for (const v of a) if (v > m) m = v; let s = 0; for (const v of a) s += Math.exp(v - m); return m + Math.log(s); }
  function gpdfit(x) {
    const n = x.length, prior = 3, M = 30 + Math.floor(Math.sqrt(n));
    let q = x[Math.floor(n / 4 + 0.5) - 1]; if (!(q > 0)) q = Math.min(...x.filter((v) => v > 0)) || 1;
    const theta = Array.from({ length: M }, (_, i) => 1 / x[n - 1] + (1 - Math.sqrt(M / (i + 1 - 0.5))) / prior / q);
    const lik = theta.map((th) => { const a = -th; let k = 0; for (const v of x) k += Math.log1p(a * v); k /= n; return n * (Math.log(a / k) - k - 1); });
    let w = lik.map((l, i) => 1 / lik.reduce((s, l2) => s + Math.exp(l2 - l), 0));
    const keepI = w.map((v, i) => (v >= 10 * 2.220446049250313e-16 ? i : -1)).filter((i) => i >= 0);
    const ws = keepI.reduce((s, i) => s + w[i], 0);
    const th = keepI.reduce((s, i) => s + theta[i] * w[i] / ws, 0);
    let k = 0; for (const v of x) k += Math.log1p(-th * v); k /= n;
    const sigma = -k / th; k = (k * n + 10 * 0.5) / (n + 10);
    return [k, sigma];
  }
  function psisLoo(ll) { // ll: [S][N]
    const S = ll.length, N = ll[0].length; const elpd = new Float64Array(N), khat = new Float64Array(N);
    const M = Math.ceil(Math.min(0.2 * S, 3 * Math.sqrt(S)));
    for (let i = 0; i < N; i++) {
      const lr = ll.map((r) => -r[i]); const mx = Math.max(...lr); const lw = lr.map((v) => v - mx);
      let k = NaN;
      if (M >= 5) {
        const order = lw.map((v, s) => s).sort((a, b) => lw[a] - lw[b]);
        const cutoff = lw[order[S - M - 1]]; const tail = order.slice(S - M);
        const exc = tail.map((s) => Math.exp(lw[s]) - Math.exp(cutoff));
        if (exc.some((v) => v > 0) && Math.max(...exc) > Math.min(...exc)) {
          const fit = gpdfit(exc.slice().sort((a, b) => a - b)); k = fit[0]; const sigma = fit[1];
          tail.forEach((s, r) => {
            const p = (r + 1 - 0.5) / M;
            const qv = Math.abs(k) < 1e-12 ? -sigma * Math.log1p(-p) : sigma * Math.expm1(-k * Math.log1p(-p)) / k;
            lw[s] = Math.min(Math.log(Math.exp(cutoff) + qv), 0);
          });
        }
      }
      khat[i] = k;
      elpd[i] = lse(lw.map((v, s) => v + ll[s][i])) - lse(lw);
    }
    const pw = Array.from(elpd, (v) => -2 * v);
    const looic = pw.reduce((a, b) => a + b, 0);
    return { looic, se_looic: N > 1 ? Math.sqrt(N * sd(pw) ** 2) : NaN, pointwise: pw, khat: Array.from(khat), n_k_gt_0_7: Array.from(khat).filter((k) => k > 0.7).length };
  }
  function compareModels(results) { // {name: loo}
    const names = Object.keys(results); let best = names[0];
    for (const n of names) if (results[n].looic < results[best].looic) best = n;
    const rel = names.map((n) => results[n].looic - results[best].looic); const w = rel.map((d) => Math.exp(-0.5 * d)); const ws = w.reduce((a, b) => a + b, 0);
    return names.map((n, i) => {
      const diff = results[n].pointwise.map((v, j) => v - results[best].pointwise[j]);
      return { "모형": n, LOOic: results[n].looic, SE: results[n].se_looic, "ΔLOOic": rel[i], "SE(Δ)": n === best ? 0 : Math.sqrt(diff.length * sd(diff) ** 2), "가중치": w[i] / ws };
    }).sort((a, b) => a.LOOic - b.LOOic);
  }

  // ---------------------------------------------------------- radiocarbon
  function parseCurve(text) { // "calbp,age,sigma;..."
    const g = [], m = [], s = [];
    for (const row of text.split(";")) { if (!row) continue; const [a, b, c] = row.split(","); g.push(+a); m.push(+b); s.push(+c); }
    const order = g.map((_, i) => i).sort((a, b) => g[a] - g[b]);
    const G = order.map((i) => g[i]), Mu = order.map((i) => m[i]), Sg = order.map((i) => s[i]);
    const lo = G[0], hi = G[G.length - 1]; const n = hi - lo + 1;
    const grid = new Float64Array(n), mu = new Float64Array(n), sig = new Float64Array(n);
    let p = 0;
    for (let t = 0; t < n; t++) {
      const y = lo + t; while (p < G.length - 2 && G[p + 1] < y) p++;
      const f = G[p + 1] === G[p] ? 0 : (y - G[p]) / (G[p + 1] - G[p]);
      grid[t] = y; mu[t] = Mu[p] + f * (Mu[p + 1] - Mu[p]); sig[t] = Sg[p] + f * (Sg[p + 1] - Sg[p]);
    }
    return { grid, mu, sig };
  }
  function hpd(grid, prob, level) {
    const order = Array.from(prob.keys()).sort((a, b) => prob[b] - prob[a]); let cum = 0; const sel = new Uint8Array(prob.length);
    for (const i of order) { sel[i] = 1; cum += prob[i]; if (cum >= level) break; }
    const out = []; let start = -1;
    for (let i = 0; i < sel.length; i++) {
      if (sel[i] && start < 0) start = i;
      if ((!sel[i] || i === sel.length - 1) && start >= 0) { const end = sel[i] ? i : i - 1; out.push([Math.max(grid[start], grid[end]), Math.min(grid[start], grid[end])]); start = -1; }
    }
    out.sort((a, b) => b[0] - a[0]);
    const merged = []; for (const r of out) { if (merged.length && merged[merged.length - 1][1] - r[0] <= 5) merged[merged.length - 1][1] = r[1]; else merged.push(r.slice()); }
    return merged;
  }
  function calibrate(curves, age, error, id, o = {}) {
    let a = age, e = error; const note = [];
    if (o.fw_fraction && o.fw_offset) { a -= o.fw_fraction * o.fw_offset; note.push(`freshwater offset ${o.fw_fraction.toFixed(2)} x ${o.fw_offset} 14C yr subtracted`); }
    let { grid, mu, sig } = curves.intcal20;
    if (o.marine_fraction > 0 && curves.marine20) {
      const M = curves.marine20; const f = o.marine_fraction;
      const lo = Math.max(grid[0], M.grid[0]), hi = Math.min(grid[grid.length - 1], M.grid[M.grid.length - 1]);
      const n = hi - lo + 1; const g2 = new Float64Array(n), m2 = new Float64Array(n), s2 = new Float64Array(n);
      for (let t = 0; t < n; t++) {
        const i = lo + t - grid[0], j = lo + t - M.grid[0];
        g2[t] = lo + t; m2[t] = (1 - f) * mu[i] + f * (M.mu[j] + (o.delta_r || 0));
        s2[t] = Math.sqrt(((1 - f) * sig[i]) ** 2 + (f * M.sig[j]) ** 2 + (f * (o.delta_r_err || 0)) ** 2);
      }
      grid = g2; mu = m2; sig = s2; note.push(`mixed curve: ${Math.round(f * 100)}% Marine20 (Delta-R ${o.delta_r || 0}+/-${o.delta_r_err || 0})`);
    }
    const ll = new Float64Array(grid.length); let mx = -Infinity;
    for (let t = 0; t < grid.length; t++) { const v = e * e + sig[t] * sig[t]; ll[t] = -0.5 * (a - mu[t]) ** 2 / v - 0.5 * Math.log(v); if (ll[t] > mx) mx = ll[t]; }
    let prob = Float64Array.from(ll, (v) => Math.exp(v - mx)); let tot = prob.reduce((s, v) => s + v, 0);
    if (!(tot > 0)) throw new Error(`${id}: 14C age ${age}±${error} is outside the calibration curve`);
    const pmax = Math.max(...prob); let i0 = 0, i1 = prob.length - 1;
    while (prob[i0] <= pmax * 1e-4) i0++; while (prob[i1] <= pmax * 1e-4) i1--;
    const g = grid.slice(i0, i1 + 1); prob = prob.slice(i0, i1 + 1); tot = prob.reduce((s, v) => s + v, 0); prob = prob.map((v) => v / tot);
    let c = 0, median = g[0]; for (let t = 0; t < prob.length; t++) { c += prob[t]; if (c >= 0.5) { median = g[t]; break; } }
    const meanBp = g.reduce((s, v, t) => s + v * prob[t], 0);
    return { sample_id: id, age, error, grid: Array.from(g), prob: Array.from(prob), median, mean: meanBp, hpd68: hpd(g, prob, 0.6827), hpd95: hpd(g, prob, 0.9545), note: note.join("; ") };
  }
  function probBetween(c, a, b) { const lo = Math.min(a, b), hi = Math.max(a, b); let s = 0; c.grid.forEach((g, i) => { if (g >= lo && g <= hi) s += c.prob[i]; }); return s; }
  function bpToCal(bp) { const y = 1950 - bp; return y <= 0 ? `BCE ${Math.round(1 - y)}` : `CE ${Math.round(y)}`; }
  function formatRanges(r) {
    return r.map(([a, b]) => { const [ea, ya] = bpToCal(a).split(" "), [eb, yb] = bpToCal(b).split(" "); return ea === eb ? `${ea} ${ya}–${yb}` : `${ea} ${ya}–${eb} ${yb}`; }).join("; ");
  }

  // -------------------------------------------------------- mixing polygon
  function hull(pts) {
    const p = pts.slice().sort((a, b) => a[0] - b[0] || a[1] - b[1]); if (p.length < 3) return p;
    const cr = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
    const lo = [], up = [];
    for (const q of p) { while (lo.length >= 2 && cr(lo[lo.length - 2], lo[lo.length - 1], q) <= 0) lo.pop(); lo.push(q); }
    for (const q of p.slice().reverse()) { while (up.length >= 2 && cr(up[up.length - 2], up[up.length - 1], q) <= 0) up.pop(); up.push(q); }
    return lo.slice(0, -1).concat(up.slice(0, -1));
  }
  function mixingPolygon(wb, nIter = 1500, seed = 1) {
    const tr = wb.tracers; if (tr.length < 2) return null;
    const cons = wb.samples.filter((r) => r._role === "consumer" && r._use); if (!cons.length) return null;
    const rng = makeRng(seed); const names = Object.keys(wb.sources);
    const mu = names.map((n) => [0, 1].map((j) => wb.sources[n].mean[tr[j]] + wb.tdf[n][tr[j]][0]));
    const s = names.map((n) => [0, 1].map((j) => Math.hypot(wb.sources[n].sd[tr[j]], wb.tdf[n][tr[j]][1])));
    const hits = new Float64Array(cons.length);
    for (let it = 0; it < nIter; it++) {
      const h = hull(mu.map((m, k) => [m[0] + s[k][0] * rng.normal(), m[1] + s[k][1] * rng.normal()]));
      if (h.length < 3) continue;
      cons.forEach((r, i) => {
        const x = r[tr[0]], y = r[tr[1]]; let inside = true;
        for (let q = 0; q < h.length && inside; q++) { const a = h[q], b = h[(q + 1) % h.length]; if ((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0]) < 0) inside = false; }
        if (inside) hits[i]++;
      });
    }
    return cons.map((r, i) => { const p = hits[i] / nIter; return { "시료ID": r.sample_id, "다각형 내부 비율": p, "판정": p < 0.05 ? "밖(재검토)" : p < 0.5 ? "경계" : "내부" }; });
  }

  function resolveRun(run) {
    if (typeof run === "string") { const p = RUN_PRESETS[run]; if (!p) throw new Error("알 수 없는 실행길이: " + run); return { name: run, chainLength: p[0], burn: p[1], thin: p[2], chains: p[3] }; }
    return Object.assign({ name: "custom" }, run);
  }

  return { VERSION, RUN_PRESETS, makeRng, summarize, quantile, ilrBasis, ilrToP, pToIlr, loadWorkbook, buildSpec, compile, runChain, posterior,
    summaryRows, contrasts, combineDraws, diagnose, psisLoo, compareModels, parseCurve, calibrate, bpToCal, formatRanges, mixingPolygon,
    resolveRun, label, cmpStr, resolveSource, parseFilter, logpostGrad, nutsSettings, samplerFor, poolStats, selectConsumers, col, mean, sd, splitRhat, ess, geweke, gpdfit, hull };
});
