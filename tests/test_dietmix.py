"""Numerical checks for dietmix (Python engine, browser engine and workbook rules)."""

import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = ROOT
sys.path.insert(0, os.path.join(SKILL, "scripts"))

from dietmix import dataset, diagnostics as dg, pipeline, radiocarbon as rc, report  # noqa: E402
from dietmix.model import (Factor, ModelSpec, Posterior, Sources, contrasts, fit_model, ilr_basis,  # noqa: E402
                           ilr_to_p, p_to_ilr)

EXAMPLE = os.path.join(SKILL, "assets", "diet_mixing_example.xlsx")


def simulated_spec(seed=3, n=60):
    rng = np.random.default_rng(seed)
    names = ["A_plant", "B_c4", "C_fauna", "D_fish"]
    mean = np.array([[-26.0, 4.0], [-11.0, 5.0], [-21.0, 6.5], [-18.0, 11.0]])
    sd = np.array([[1.0, 1.0], [0.8, 1.0], [0.8, 1.2], [1.0, 1.5]])
    tdf_m = np.array([[4.8, 5.5]] * 2 + [[1.0, 4.0]] * 2)
    tdf_s = np.full((4, 2), 0.5)
    truth = {0: np.array([.5, .1, .3, .1]), 1: np.array([.2, .4, .2, .2])}
    grp = np.repeat([0, 1], n // 2)
    X = []
    for g in grp:
        p = truth[g]
        mu = (p[:, None] * (mean + tdf_m)).sum(0)
        var = (p[:, None] ** 2 * (sd ** 2 + tdf_s ** 2)).sum(0) * 1.5
        X.append(rng.normal(mu, np.sqrt(var)))
    spec = ModelSpec(tracers=["d13C", "d15N"], X=np.array(X), ids=[str(i) for i in range(n)],
                     sources=Sources(names, mean, sd, np.array([10, 10, 15, 12])), tdf_mean=tdf_m, tdf_sd=tdf_s,
                     factors=[Factor("grp", ["g0", "g1"], grp, random=False)])
    return spec, truth


class CompositionTests(unittest.TestCase):
    def test_ilr_basis_is_orthonormal_contrast(self):
        for K in (2, 3, 5):
            V = ilr_basis(K)
            np.testing.assert_allclose(V.T @ V, np.eye(K - 1), atol=1e-12)
            np.testing.assert_allclose(V.sum(axis=0), 0, atol=1e-12)

    def test_ilr_round_trip(self):
        p = np.array([0.1, 0.2, 0.3, 0.4])
        np.testing.assert_allclose(ilr_to_p(p_to_ilr(p, ilr_basis(4)), ilr_basis(4)), p, atol=1e-12)


class ModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec, cls.truth = simulated_spec()
        cls.fit = fit_model(cls.spec, run={"chainLength": 4000, "burn": 2000, "thin": 4, "chains": 3}, seed=1)
        cls.post = Posterior(cls.fit)

    def test_recovers_group_proportions(self):
        lv = self.post.level_p(0)
        for g, lab in enumerate(["g0", "g1"]):
            med = np.median(lv[lab], axis=0)
            self.assertLess(np.abs(med - self.truth[g]).max(), 0.15, (lab, med))
        # C4 is the best-identified source: its group difference must be clearly supported.
        rows = [r for r in contrasts(lv, self.spec.sources.names) if r["source"] == "B_c4"]
        self.assertLess(rows[0]["prob_a_gt_b"], 0.01)

    def test_block_prior_matches_full_prior(self):
        cm = self.fit.model
        th = cm.initial(np.random.default_rng(5))
        total = sum(cm.block_prior(i, th) for i in range(len(cm.blocks) - 1))  # last block = joint duplicate
        self.assertAlmostEqual(total, cm.log_prior(th), places=8)
        np.testing.assert_allclose(cm.loglik_fast(th), cm.loglik_rows(cm.unpack(th))[0], atol=1e-10)

    def test_convergence_reported(self):
        chains = {k: v.reshape(self.post.C, self.post.S) for k, v in
                  {f"p{k}": self.post.global_p()[:, k] for k in range(4)}.items()}
        rows = dg.diagnose(chains)
        self.assertTrue(all(r["rhat"] < 1.1 for r in rows), rows)


class DiagnosticTests(unittest.TestCase):
    def test_ess_matches_ar1_theory(self):
        rng = np.random.default_rng(0)
        vals = []
        for _ in range(40):
            x = np.zeros((3, 1000))
            for c in range(3):
                e = rng.normal(size=1000)
                for t in range(1, 1000):
                    x[c, t] = 0.8 * x[c, t - 1] + e[t]
            vals.append(dg.ess(x))
        self.assertAlmostEqual(np.mean(vals) / (3000 * 0.2 / 1.8), 1.0, delta=0.12)

    def test_psis_loo_matches_exact_loo(self):
        # Normal mean, known unit variance, flat prior: exact LOO predictive is
        # N(mean(y_-i), 1 + 1/(n-1)).
        rng = np.random.default_rng(1)
        y = rng.normal(0, 1, 40)
        n = len(y)
        mu = rng.normal(y.mean(), 1 / math.sqrt(n), 8000)
        ll = -0.5 * math.log(2 * math.pi) - 0.5 * (y[None, :] - mu[:, None]) ** 2
        exact = 0.0
        for i in range(n):
            m = np.delete(y, i).mean()
            v = 1 + 1 / (n - 1)
            exact += -0.5 * math.log(2 * math.pi * v) - 0.5 * (y[i] - m) ** 2 / v
        loo = dg.psis_loo(ll)
        self.assertAlmostEqual(loo["elpd"], exact, delta=0.3)
        self.assertEqual(loo["n_k_gt_0_7"], 0)

    def test_compare_models_weights(self):
        a = {"looic": 100.0, "se_looic": 5.0, "pointwise": np.full(10, 10.0)}
        b = {"looic": 104.0, "se_looic": 5.0, "pointwise": np.full(10, 10.4)}
        rows = dg.compare_models({"a": a, "b": b})
        self.assertEqual(rows[0]["model"], "a")
        self.assertAlmostEqual(rows[0]["weight"], 1 / (1 + math.exp(-2)), places=6)


class RadiocarbonTests(unittest.TestCase):
    def test_intcal20_reference_date(self):
        # OxCal 4.4 / IntCal20: 3000 ± 30 BP -> 1377–1128 cal BC (95.4 %).
        d = rc.calibrate(3000, 30)
        oldest = 1950 - d.hpd95[0][0]
        youngest = 1950 - d.hpd95[-1][1]
        self.assertTrue(-1392 <= oldest <= -1370, oldest)
        self.assertTrue(-1135 <= youngest <= -1120, youngest)
        self.assertAlmostEqual(d.prob.sum(), 1.0, places=9)

    def test_marine_mixture_shifts_older_age_younger(self):
        a = rc.calibrate(3000, 30)
        b = rc.calibrate(3000, 30, marine_fraction=0.5, delta_r=0, delta_r_err=0)
        self.assertLess(b.median, a.median)

    def test_calendar_labels(self):
        self.assertEqual(rc.bp_to_calendar(1950), "BCE 1")
        self.assertEqual(rc.bp_to_calendar(1949), "CE 1")


class WorkbookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wb = dataset.load(EXAMPLE)

    def test_sources_and_tdf(self):
        self.assertEqual(list(self.wb.sources), ["C3식물", "C4식물", "어패류", "육상동물"])
        self.assertEqual(self.wb.sources["C3식물"].kind, "plant")
        self.assertEqual(self.wb.tdf["육상동물"]["d15N"], (4.0, 1.0))

    def test_quality_control_excludes_bad_collagen(self):
        df = self.wb.samples.set_index("sample_id")
        for sid in ("H008", "H032"):
            self.assertFalse(df.loc[sid, "_use"])
            self.assertIn("C:N", df.loc[sid, "_qc"])

    def test_plans_follow_columns_and_sheet(self):
        names = [p.name for p in self.wb.plans]
        for expected in ("인골 성별×연대구간", "인골 기본모형", "인골 성별별", "인골 보정연대(cal BP) 연속효과", "동물 종별"):
            self.assertIn(expected, names)

    def test_charring_correction_applied_to_plants(self):
        s = self.wb.samples
        charred = s[(s["_role"] == "source") & s["_correction"].str.contains("탄화")]
        self.assertGreater(len(charred), 0)


def pd_num(col):
    import pandas as pd
    return pd.to_numeric(col, errors="coerce").to_numpy(dtype=float)


def grouped_workbook(path):
    """Example workbook + pooled C3/C4, excluded 어패류, a literature source and its TDF."""
    from openpyxl import load_workbook
    wb = load_workbook(EXAMPLE)
    ws = wb["식이원분류"]
    for row in (["C3식물", "식물", "예", ""], ["C4식물", "식물", "예", ""], ["어패류", "어패류", "아니오", ""]):
        ws.append(row)
    wb["식이원요약"].append(["해양포유류", "동물", 8, -13.0, 1.0, 16.5, 1.5, "", "", "test"])
    wb["TDF"].append(["해양포유류", 1.0, 0.5, 5.0, 1.0, "test"])
    wb["식이원요약"].append(["담수어"])  # placeholder row without values: skipped
    ws = wb.create_sheet("유적좌표")
    for row in (["유적", "위도", "경도"], ["가상유적", 37.5, 127.25], ["[지역중심] 가상지역", 36.0, 128.0]):
        ws.append(row)
    wb.save(path)
    return path


class SourceGroupingTests(unittest.TestCase):
    def test_pool_exclude_add(self):
        tmp = tempfile.mkdtemp()
        try:
            wb = dataset.load(grouped_workbook(os.path.join(tmp, "g.xlsx")))
        finally:
            shutil.rmtree(tmp)
        self.assertEqual(list(wb.sources), ["식물", "육상동물", "해양포유류"])
        self.assertEqual(wb.source_members["식물"], ["C3식물", "C4식물"])
        s = wb.samples
        raw = s[(s["_role"] == "source") & s["_use"] & s["source"].isin(["C3식물", "C4식물"])]
        self.assertEqual(wb.sources["식물"].n, len(raw))
        for t in ("d13C", "d15N"):  # pooling summaries equals pooling the raw samples
            self.assertAlmostEqual(wb.sources["식물"].mean[t], raw[t].mean(), places=10)
            self.assertAlmostEqual(wb.sources["식물"].sd[t], raw[t].std(ddof=1), places=10)
        self.assertEqual(wb.tdf["해양포유류"]["d15N"], (5.0, 1.0))
        self.assertTrue(any("2배" in i.message for i in wb.issues))  # C3+C4 pooled: very wide
        plan = next(p for p in wb.plans if p.name == "인골 성별×연대구간")
        spec, _, _ = pipeline.build_spec(wb, plan)
        self.assertEqual(spec.sources.names, ["식물", "육상동물", "해양포유류"])


class GradientTests(unittest.TestCase):
    def test_log_posterior_gradient_matches_finite_differences(self):
        from dietmix.hmc import logpost_grad
        from dietmix.model import CompiledModel, Continuous
        base, _ = simulated_spec(n=24)
        rng = np.random.default_rng(5)
        conc_src = Sources(base.sources.names, base.sources.mean, base.sources.sd, base.sources.n, np.abs(rng.normal(1, 0.4, (4, 2))))
        for err, src in [(e, s) for e in ("resid*process", "process", "resid") for s in (base.sources, conc_src)]:
            spec = ModelSpec(tracers=base.tracers, X=base.X, ids=base.ids, sources=src, tdf_mean=base.tdf_mean,
                             tdf_sd=base.tdf_sd, error=err, continuous=Continuous("x", rng.normal(size=24)),
                             factors=[base.factors[0], Factor("r", [str(i) for i in range(6)], np.arange(24) % 6, random=True)])
            cm = CompiledModel(spec)
            th = cm.initial(rng) + rng.normal(0, 0.2, cm.D)
            val, g = logpost_grad(cm, th)
            self.assertAlmostEqual(val, cm.log_prior(th) + cm.loglik_fast(th).sum(), places=8)
            h = 1e-6
            num = np.array([(logpost_grad(cm, th + h * e)[0] - logpost_grad(cm, th - h * e)[0]) / (2 * h)
                            for e in np.eye(cm.D)])
            np.testing.assert_allclose(g, num, rtol=1e-5, atol=1e-5)


class IndividualEffectTests(unittest.TestCase):
    def test_individual_random_effect_vectorised(self):
        """Per-individual diets (random effect on each consumer) track the individuals' true diets."""
        rng = np.random.default_rng(11)
        base, _ = simulated_spec(n=40)
        n = 40
        s = base.sources
        tdf = base.tdf_mean
        w = rng.uniform(0.05, 0.85, n)  # share of the C4 source varies by individual
        P = np.column_stack([(1 - w) * 0.6, w, (1 - w) * 0.3, (1 - w) * 0.1])
        mu = P @ (s.mean + tdf)
        X = mu + rng.normal(0, 0.35, mu.shape)
        ids = [f"i{i}" for i in range(n)]
        spec = ModelSpec(tracers=["d13C", "d15N"], X=X, ids=ids, sources=s, tdf_mean=tdf, tdf_sd=base.tdf_sd,
                         factors=[Factor("개체", ids, np.arange(n), random=True)])
        fit = fit_model(spec, run={"chainLength": 1000, "burn": 500, "thin": 1, "chains": 2}, seed=3)
        self.assertEqual(len(fit.model.level_groups), 1)  # 40 levels > VECTOR_LEVELS
        post = Posterior(fit)
        lv = post.level_p(0)
        c4 = np.array([np.median(lv[i][:, 1]) for i in ids])
        self.assertGreater(np.corrcoef(c4, w)[0, 1], 0.8)


class MixedGroupTdfTests(unittest.TestCase):
    def test_mixed_plant_animal_group_uses_member_tdf(self):
        """A group of a plant and an animal source mixes each member's own TDF (n-weighted)."""
        from openpyxl import load_workbook
        plain = dataset.load(EXAMPLE)
        tmp = tempfile.mkdtemp()
        try:
            wbx = load_workbook(EXAMPLE)
            ws = wbx["식이원분류"]
            ws.append(["C3식물", "혼합", "예", "식물"])
            ws.append(["육상동물", "혼합", "예", "동물"])
            path = os.path.join(tmp, "m.xlsx")
            wbx.save(path)
            wb = dataset.load(path)
        finally:
            shutil.rmtree(tmp)
        a, b = plain.sources["C3식물"], plain.sources["육상동물"]
        for t in plain.tracers:
            want = (a.n * plain.tdf["C3식물"][t][0] + b.n * plain.tdf["육상동물"][t][0]) / (a.n + b.n)
            self.assertAlmostEqual(wb.tdf["혼합"][t][0], want, places=9)


class PipelineTests(unittest.TestCase):
    def test_small_run_writes_report(self):
        wb = dataset.load(EXAMPLE)
        wb.plans = [p for p in wb.plans if p.name in ("인골 기본모형", "인골 성별별")]
        out = pipeline.run_all(wb, run="test", seed=2, n_jobs=1)
        self.assertTrue(all(r.ok for r in out.results))
        self.assertTrue(any(r.plan.baseline_for for r in out.results))  # same-sample baseline added
        self.assertEqual(len(out.comparisons), 1)
        tmp = tempfile.mkdtemp()
        try:
            paths = report.build(out, tmp)
            with open(paths["html"], encoding="utf-8") as fh:
                html = fh.read()
            self.assertIn("모형 비교", html)
            self.assertIn("<svg", html)
            with open(paths["json"], encoding="utf-8") as fh:
                js = json.load(fh)
            self.assertEqual(len(js["analyses"]), 3)
            self.assertTrue(os.path.exists(paths["xlsx"]))
        finally:
            shutil.rmtree(tmp)


class BrowserBuildTests(unittest.TestCase):
    def test_build_with_embedded_workbook(self):
        import build_browser
        tmp = tempfile.mkdtemp()
        try:
            out = build_browser.build(os.path.join(tmp, "app.html"), data_path=EXAMPLE)
            with open(out, encoding="utf-8") as fh:
                html = fh.read()
            self.assertIn('"initial":{"name":"diet_mixing_example.xlsx"', html)
            self.assertNotIn("</script</", html)
            frag = build_browser.build(os.path.join(tmp, "frag.html"), fragment=True)
            with open(frag, encoding="utf-8") as fh:
                self.assertFalse(fh.read().lstrip().lower().startswith("<!doctype"))
        finally:
            shutil.rmtree(tmp)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class BrowserParityTests(unittest.TestCase):
    def test_js_engine_matches_python_rules(self):
        self._parity(EXAMPLE)

    def test_js_engine_matches_python_grouping(self):
        tmp = tempfile.mkdtemp()
        try:
            self._parity(grouped_workbook(os.path.join(tmp, "g.xlsx")))
        finally:
            shutil.rmtree(tmp)

    def _parity(self, workbook):
        import build_browser
        tmp = tempfile.mkdtemp()
        try:
            data = os.path.join(tmp, "data.js")
            with open(data, "w", encoding="utf-8") as fh:
                fh.write(build_browser.data_js(workbook).replace("window.DIETMIX_DATA = ", "module.exports = "))
            rng = np.random.default_rng(4)
            ll = rng.normal(-3, 1, (400, 12)) + rng.normal(0, 0.3, (400, 1))
            np.save(os.path.join(tmp, "ll.npy"), ll)
            with open(os.path.join(tmp, "ll.json"), "w") as fh:
                json.dump(ll.tolist(), fh)
            script = os.path.join(tmp, "check.js")
            with open(script, "w", encoding="utf-8") as fh:
                fh.write(f"""
const D = require({json.dumps(os.path.join(SKILL, 'browser', 'src', 'engine.js'))});
const data = require({json.dumps(data)});
const ll = require({json.dumps(os.path.join(tmp, 'll.json'))});
const curves = {{intcal20: D.parseCurve(data.curves.intcal20), marine20: D.parseCurve(data.curves.marine20)}};
const wb = D.loadWorkbook(data.initial.sheets, curves, 'x');
const out = {{sources: Object.fromEntries(Object.values(wb.sources).map(s => [s.name, [s.n, s.mean, s.sd]])),
  tdf: wb.tdf, tdfOrigin: wb.tdfOrigin, members: wb.sourceMembers,
  plans: wb.plans.map(p => p.name), cal: Object.fromEntries(Object.entries(wb.cal).map(([k, c]) => [k, c.median])),
  use: Object.fromEntries(wb.samples.map(r => [r.sample_id, r._use])), loo: D.psisLoo(ll).looic,
  grad: (() => {{ const p = wb.plans.find(q => q.factors.length) || wb.plans[0]; const {{spec}} = D.buildSpec(wb, p); const cm = D.compile(spec);
    const rng = D.makeRng(2); const th = cm.initial(rng); const g = new Float64Array(th.length); const v = D.logpostGrad(cm, th, g);
    let e = 0; const h = 1e-6, g2 = new Float64Array(th.length);
    for (let i = 0; i < th.length; i++) {{ const a = Float64Array.from(th), b = Float64Array.from(th); a[i] += h; b[i] -= h;
      e = Math.max(e, Math.abs((D.logpostGrad(cm, a, g2) - D.logpostGrad(cm, b, g2)) / (2 * h) - g[i]) / (1 + Math.abs(g[i]))); }}
    return [Number.isFinite(v), e]; }})(),
  lat: Object.fromEntries(wb.samples.filter(r => Number.isFinite(r.lat)).map(r => [r.sample_id, [r.lat, r.lon]])), centres: wb.regionCentres}};
console.log(JSON.stringify(out));
""")
            res = json.loads(subprocess.run(["node", script], capture_output=True, text=True, check=True).stdout)
        finally:
            shutil.rmtree(tmp)
        wb = dataset.load(workbook)
        self.assertEqual(list(res["sources"]), list(wb.sources))
        self.assertEqual(res["members"], wb.source_members)
        self.assertEqual(res["tdfOrigin"], wb.tdf_origin)
        for name, v in wb.tdf.items():
            for t, (m, sd) in v.items():
                self.assertAlmostEqual(res["tdf"][name][t][0], m, places=9)
                self.assertAlmostEqual(res["tdf"][name][t][1], sd, places=9)
        for name, s in wb.sources.items():
            n, m, sd = res["sources"][name]
            self.assertEqual(n, s.n)
            for t in wb.tracers:
                self.assertAlmostEqual(m[t], s.mean[t], places=9)
                self.assertAlmostEqual(sd[t], s.sd[t], places=9)
        self.assertEqual(res["plans"], [p.name for p in wb.plans])
        for sid, c in wb.cal.items():
            self.assertEqual(res["cal"][sid], c.median)
        self.assertEqual(res["use"], dict(zip(wb.samples["sample_id"], wb.samples["_use"].astype(bool))))
        self.assertAlmostEqual(res["loo"], dg.psis_loo(ll)["looic"], places=6)
        self.assertTrue(res["grad"][0])
        self.assertLess(res["grad"][1], 1e-4)  # JS gradient vs finite differences
        s = wb.samples
        if "lat" in s and "lon" in s:
            located = s[np.isfinite(pd_num(s["lat"])) & np.isfinite(pd_num(s["lon"]))]
            self.assertEqual(sorted(res["lat"]), sorted(located["sample_id"]))
            for sid, la, lo in zip(located["sample_id"], located["lat"], located["lon"]):
                self.assertEqual(res["lat"][sid], [float(la), float(lo)])
        else:
            self.assertEqual(res["lat"], {})
        self.assertEqual({k: tuple(v) for k, v in res["centres"].items()}, dict(getattr(wb, "region_centres", {})))


class DensityExportTests(unittest.TestCase):
    def test_prior_posterior_density_table(self):
        from dietmix import figures as F
        rng = np.random.default_rng(1)
        p = rng.dirichlet([8, 3, 1], size=4000)
        t = F.density_table(p, ["a", "b", "c"], np.ones(3), "전체")
        self.assertEqual(len(t), 3 * len(F.DENS_GRID))
        self.assertEqual(list(t.columns), ["수준", "식이원", "기여도 x", "사전밀도", "사후밀도"])
        for s, g in t.groupby("식이원"):
            x = g["기여도 x"].to_numpy()
            # prior is the Dirichlet(1,1,1) marginal Beta(1, 2) = 2(1-x)
            np.testing.assert_allclose(g["사전밀도"], 2 * (1 - x), rtol=1e-6)
            area = float(np.sum(np.diff(x) * (g["사후밀도"].to_numpy()[1:] + g["사후밀도"].to_numpy()[:-1]) / 2))
            self.assertGreater(area, 0.85)
            self.assertLess(area, 1.02)


class EngineParityTests(unittest.TestCase):
    """Python and browser engines evaluate the same log posterior (all error structures,
    fixed + random factors, continuous covariate, 3 tracers, concentration dependence)."""

    def test_python_and_js_log_posterior_agree(self):
        from dietmix.hmc import logpost_grad
        from dietmix.model import CompiledModel, Continuous
        base, _ = simulated_spec(n=24)
        rng = np.random.default_rng(11)
        X3 = np.c_[base.X, rng.normal(10, 1, 24)]
        mean3 = np.c_[base.sources.mean, rng.normal(10, 1, 4)]
        sd3 = np.c_[base.sources.sd, np.ones(4)]
        tm3, ts3 = np.c_[base.tdf_mean, np.zeros(4)], np.c_[base.tdf_sd, np.full(4, 0.3)]
        xc = rng.normal(size=24)
        rand = Factor("r", [str(i) for i in range(6)], np.arange(24) % 6, random=True)
        cases = []
        for err in ("resid*process", "process", "resid"):
            for conc in (None, np.abs(rng.normal(1, 0.3, (4, 3)))):
                spec = ModelSpec(tracers=["a", "b", "c"], X=X3, ids=base.ids, sources=Sources(base.sources.names, mean3, sd3, base.sources.n, conc),
                                 tdf_mean=tm3, tdf_sd=ts3, error=err, continuous=Continuous("x", xc), factors=[base.factors[0], rand])
                cm = CompiledModel(spec)
                th = cm.initial(rng) + rng.normal(0, 0.2, cm.D)
                cases.append((spec, cm, th))
        js_specs = [{"name": "t", "tracers": s.tracers, "ids": s.ids, "X": s.X.tolist(), "sources": s.sources.names,
                     "srcMean": s.sources.mean.tolist(), "srcSd": s.sources.sd.tolist(), "srcN": s.sources.n.tolist(),
                     "conc": None if s.sources.conc is None else s.sources.conc.tolist(), "tdfMean": s.tdf_mean.tolist(), "tdfSd": s.tdf_sd.tolist(),
                     "factors": [{"key": f.name, "name": f.name, "labels": f.labels, "index": f.index.tolist(), "random": f.random, "parent": None} for f in s.factors],
                     "continuous": {"key": "x", "name": "x", "values": xc.tolist(), "center": float(xc.mean()), "scale": float(xc.std(ddof=1))},
                     "error": s.error, "alpha": [1.0] * 4, "th": th.tolist()} for s, _, th in cases]
        tmp = tempfile.mkdtemp()
        try:
            with open(os.path.join(tmp, "specs.json"), "w") as fh:
                json.dump(js_specs, fh)
            script = os.path.join(tmp, "p.js")
            with open(script, "w") as fh:
                fh.write(f"""
const D = require({json.dumps(os.path.join(SKILL, 'browser', 'src', 'engine.js'))});
const specs = require({json.dumps(os.path.join(tmp, 'specs.json'))});
console.log(JSON.stringify(specs.map((s) => {{ const cm = D.compile(s); const th = Float64Array.from(s.th); const g = new Float64Array(th.length);
  const v = D.logpostGrad(cm, th, g); const ll = Array.from(cm.loglik(th, null, new Float64Array(cm.N)));
  return {{ D: cm.D, v, g: Array.from(g), ll }}; }})));
""")
            res = json.loads(subprocess.run(["node", script], capture_output=True, text=True, check=True).stdout)
        finally:
            shutil.rmtree(tmp)
        for (spec, cm, th), r in zip(cases, res):
            self.assertEqual(r["D"], cm.D)
            np.testing.assert_allclose(r["ll"], cm.loglik_fast(th), rtol=1e-9, atol=1e-9)
            v, g = logpost_grad(cm, th)
            self.assertAlmostEqual(r["v"], v, places=7)
            np.testing.assert_allclose(r["g"], g, rtol=1e-7, atol=1e-7)


if __name__ == "__main__":
    unittest.main()
