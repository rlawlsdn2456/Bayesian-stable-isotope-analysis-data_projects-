// node js_run.js <case_dir> <out.csv>  -- the browser engine (same file as the app / zip) in Node
const fs = require("fs");
const D = require(require("path").join(__dirname, "..", "engine", "dietmix-engine.js"));
const [, , dir, out] = process.argv;
const cfg = JSON.parse(fs.readFileSync(dir + "/case.json", "utf8"));
const sheets = JSON.parse(fs.readFileSync(dir + "/sheets.json", "utf8"));
const wb = D.loadWorkbook(sheets, null, "dietmix_input.xlsx");
const plan = wb.plans[0]; const spec = D.buildSpec(wb, plan).spec; const run = D.resolveRun(cfg.run);
const t0 = Date.now();
const chains = Array.from({ length: run.chains }, (_, c) => D.runChain(spec, run, 1 * 1000 + c + 1));
const secs = (Date.now() - t0) / 1000;
const P = D.posterior(spec, chains); const src = spec.sources; const C = P.C, S = P.S;
const q = (a, p) => D.quantile(Float64Array.from(a).sort(), p);
const rows = []; const rh = [];
function add(qty, lev, draws) {
  src.forEach((s, k) => {
    const col = D.col(draws, k); const m = D.summarize(col);
    rows.push([qty, lev, s, m.mean, m.sd, q(col, .025), q(col, .5), q(col, .975)]);
    rh.push(D.splitRhat(Array.from({ length: C }, (_, c) => col.slice(c * S, (c + 1) * S))));
  });
}
if (spec.factors.length) for (const [lab, dr] of Object.entries(P.level(0))) add("level", lab, dr);
else if (spec.continuous) spec.continuous.values.forEach((v, i) => add("individual", String(i + 1), P.atX(v))); else add("global", "global", P.global());
const head = "quantity,level,source,mean,sd,q025,q50,q975,max_rhat_p,seconds,draws\n";
const mr = Math.max(...rh);
fs.writeFileSync(out, head + rows.map((r) => r.concat([mr, secs, C * S]).map((v) => (typeof v === "string" && /[,"]/.test(v) ? `"${v}"` : v)).join(",")).join("\n") + "\n");
console.log("done", dir, Math.round(secs), "s maxRhat", mr.toFixed(3));
