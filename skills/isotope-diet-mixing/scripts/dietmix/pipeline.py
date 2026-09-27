"""Run every analysis plan of a workbook and collect report-ready results."""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

import numpy as np
import pandas as pd

from . import diagnostics as dg
from . import geometry
from .dataset import AnalysisPlan, Issue, Workbook, select_consumers
from .model import (Continuous, Factor, ModelSpec, Posterior, Sources, aggregated_prior_alpha, combine_draws,
                    contrasts, fit_model, summarize)


MAX_CONTRAST_LEVELS = 12
INFO_COLUMNS = [("region", "지역"), ("site", "유적"), ("period", "시기"), ("sex", "성별"), ("age_class", "연령단계"),
                ("age_years", "연령"), ("pathology", "병리"), ("taxon", "종"), ("date_ce", "연대(CE)"),
                ("cal_bp", "cal BP"), ("lat", "위도"), ("lon", "경도")]


@dataclass
class AnalysisResult:
    plan: AnalysisPlan
    spec: Optional[ModelSpec] = None
    posterior: Optional[Posterior] = None
    ids: List[str] = field(default_factory=list)
    subset_key: str = ""
    excluded: List[tuple] = field(default_factory=list)
    error: str = ""
    seconds: float = 0.0
    tables: Dict[str, pd.DataFrame] = field(default_factory=dict)
    arrays: Dict[str, object] = field(default_factory=dict)
    loo: Optional[dict] = None
    notes: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.error


@dataclass
class RunOutput:
    wb: Workbook
    results: List[AnalysisResult]
    comparisons: List[dict]
    polygon: Optional[pd.DataFrame]
    sensitivity: Optional[pd.DataFrame]
    run: dict
    seconds: float


def _factor_labels(values: pd.Series) -> List[str]:
    vals = [v for v in values.unique().tolist()]
    try:
        return sorted(vals, key=lambda x: float(x))
    except ValueError:
        return sorted(vals)


def resolve_source(wb: Workbook, name: str):
    """Source name as analysed: itself, or the group it was pooled into (식이원분류)."""
    if name in wb.sources:
        return name
    return next((g for g, members in wb.source_members.items() if name in members), None)


def build_spec(wb: Workbook, plan: AnalysisPlan):
    """Plan -> (ModelSpec, consumer rows, exclusions)."""
    df = select_consumers(wb, plan.consumer_filter)
    if plan.ids is not None:
        df = df[df["sample_id"].isin(plan.ids)]
    tracers = plan.tracers or wb.tracers
    missing_tr = [t for t in tracers if t not in df]
    if missing_tr:
        raise ValueError(f"동위원소 열 없음: {missing_tr}")
    excluded = []
    keys = [k for k, _ in plan.factors] + ([plan.continuous] if plan.continuous else [])
    for k in keys:
        if k not in df:
            raise ValueError(f"'{wb.label(k)}' 열이 자료에 없습니다.")
    for k in keys:
        if k == plan.continuous:
            vals = pd.to_numeric(df[k], errors="coerce")
            bad = ~np.isfinite(vals)
        else:
            bad = df[k].astype(str).str.strip().isin(["", "nan", "미상", "unknown", "?"])
        for sid in df.loc[bad, "sample_id"]:
            excluded.append((sid, f"{wb.label(k)} 결측/미상"))
        df = df[~bad]
    min_n = wb.settings["min_group_n"]
    for k, rnd in plan.factors:
        if rnd:
            continue
        counts = df[k].astype(str).value_counts()
        small = counts[counts < min_n].index.tolist()
        if small:
            m = df[k].astype(str).isin(small)
            for sid, lev in zip(df.loc[m, "sample_id"], df.loc[m, k]):
                excluded.append((sid, f"{wb.label(k)}='{lev}' 수준의 개체 < {min_n}"))
            df = df[~m]
    df = df[df[tracers].notna().all(axis=1)]
    if len(df) < 2:
        raise ValueError("조건을 만족하는 소비자가 2개 미만입니다.")

    src_names, unknown = [], []
    for name in plan.sources or list(wb.sources):
        final = resolve_source(wb, name)
        if final is None:
            unknown.append(name)
        elif final not in src_names:
            src_names.append(final)
    if unknown:
        raise ValueError(f"식이원 이름을 찾을 수 없습니다: {unknown}")
    src_names = sorted(src_names)
    S = [wb.sources[s] for s in src_names]
    conc = None
    if all(all(t in s.conc for t in tracers) for s in S) and any(s.conc for s in S):
        conc = np.array([[s.conc[t] for t in tracers] for s in S])
    sources = Sources(src_names, np.array([[s.mean[t] for t in tracers] for s in S]),
                      np.array([[s.sd[t] for t in tracers] for s in S]), np.array([s.n for s in S]), conc)
    tdf_m = np.array([[wb.tdf[s][t][0] for t in tracers] for s in src_names])
    tdf_s = np.array([[wb.tdf[s][t][1] for t in tracers] for s in src_names])

    factors = []
    for fi, (k, rnd) in enumerate(plan.factors):
        vals = df[k].astype(str).str.strip()
        labels = _factor_labels(vals)
        idx = np.array([labels.index(v) for v in vals])
        factors.append(Factor(name=wb.label(k), labels=labels, index=idx, random=rnd))
    if plan.nested and len(factors) == 2:
        parent = np.full(len(factors[1].labels), -1)
        for a, b in zip(factors[0].index, factors[1].index):
            if parent[b] not in (-1, a):
                raise ValueError(f"'{factors[1].name}'이(가) '{factors[0].name}' 안에 중첩되지 않습니다.")
            parent[b] = a
        factors[1].parent = parent
    cont = None
    if plan.continuous:
        cont = Continuous(wb.label(plan.continuous), pd.to_numeric(df[plan.continuous]).to_numpy(float))
    alpha = np.ones(len(src_names))
    if plan.alpha:
        for s, a in plan.alpha.items():
            if s in src_names:
                alpha[src_names.index(s)] = a
    spec = ModelSpec(tracers=list(tracers), X=df[tracers].to_numpy(float), ids=df["sample_id"].tolist(),
                     sources=sources, tdf_mean=tdf_m, tdf_sd=tdf_s, factors=factors, continuous=cont,
                     error=plan.error or wb.settings["error"], alpha=alpha, name=plan.name)
    return spec, df, excluded


def _subset_key(ids, tracers, sources) -> str:
    h = hashlib.sha1(("|".join(sorted(ids)) + "#" + ",".join(tracers) + "#" + ",".join(sources)).encode())
    return h.hexdigest()[:10]


def _summ_table(named: Dict[str, np.ndarray], sources, level_col="수준") -> pd.DataFrame:
    rows = []
    for lab, p in named.items():
        for k, s in enumerate(sources):
            sm = summarize(p[:, k])
            rows.append({level_col: lab, "식이원": s, "평균": sm["mean"], "SD": sm["sd"], "2.5%": sm["q2.5"],
                         "25%": sm["q25"], "50%": sm["q50"], "75%": sm["q75"], "97.5%": sm["q97.5"]})
    return pd.DataFrame(rows)


def _chain_medians(post, g, named, spec, src):
    """Per-chain posterior medians of the proportions (global and up to 12 levels per factor)."""
    C, S = post.C, post.S
    groups = {"전체/기준": g}
    for f in spec.factors:
        if len(f.labels) <= MAX_CONTRAST_LEVELS and f.name in named:
            for lab, p in named[f.name].items():
                groups[f"{f.name}: {lab}"] = p
    rows, spread = [], 0.0
    for lab, p in groups.items():
        med = np.median(p.reshape(C, S, -1), axis=1)  # (C, K)
        for k, s in enumerate(src):
            d = float(med[:, k].max() - med[:, k].min())
            spread = max(spread, d)
            row = {"수준": lab, "식이원": s}
            for c in range(C):
                row[f"체인 {c + 1}"] = float(med[c, k])
            row["체인 간 차이"] = d
            rows.append(row)
    return pd.DataFrame(rows), spread


def analyse(wb: Workbook, plan: AnalysisPlan, run, seed: int, n_jobs=None) -> AnalysisResult:
    res = AnalysisResult(plan=plan)
    t0 = time.time()
    try:
        spec, df, excluded = build_spec(wb, plan)
    except ValueError as exc:
        res.error = str(exc)
        return res
    res.spec, res.ids, res.excluded = spec, spec.ids, excluded
    res.subset_key = _subset_key(spec.ids, spec.tracers, spec.sources.names)
    fit = fit_model(spec, run=run, seed=seed, n_jobs=n_jobs)
    post = Posterior(fit)
    res.posterior = post
    src = spec.sources.names
    C, S = post.C, post.S

    # --- proportions -------------------------------------------------------
    named = {}
    g = post.global_p()
    if not spec.factors and spec.continuous is None:
        glabel = "전체"
    elif spec.continuous is not None and not spec.factors:
        glabel = f"{spec.continuous.name} 평균값에서"
    elif any(not f.random for f in spec.factors):
        glabel = "기준수준"
    else:
        glabel = "전체(무작위효과 평균)"
    res.arrays["global"] = g
    res.tables["global"] = _summ_table({glabel: g}, src)
    diag_chains = {f"p.global[{s}]": g[:, k].reshape(C, S) for k, s in enumerate(src)}
    for fi, f in enumerate(spec.factors):
        lv = post.level_p(fi)
        named[f.name] = lv
        res.arrays[f"levels{fi}"] = lv
        res.tables[f"levels{fi}"] = _summ_table(lv, src, level_col=f.name)
        if len(f.labels) <= MAX_CONTRAST_LEVELS:  # pairwise tables explode for site/individual effects
            res.tables[f"contrasts{fi}"] = pd.DataFrame(contrasts(lv, src)).rename(columns={
                "level_a": "수준 A", "level_b": "수준 B", "source": "식이원", "diff_median": "차이(A−B) 중앙값",
                "diff_lo": "95% 하한", "diff_hi": "95% 상한", "prob_a_gt_b": "P(A>B)"})
            for lab, p in lv.items():
                for k, s in enumerate(src):
                    diag_chains[f"p.{f.name}[{lab}, {s}]"] = p[:, k].reshape(C, S)
        if f.random:
            sig = post.P[f"sigma{fi}"]
            for j in range(sig.shape[1]):
                diag_chains[f"{f.name}.sig[ilr{j + 1}]"] = sig[:, j].reshape(C, S)
        counts = pd.Series(f.index).map(dict(enumerate(f.labels))).value_counts()
        res.tables[f"counts{fi}"] = pd.DataFrame({f.name: counts.index, "n": counts.values})
    combos = post.combo_p()
    if combos:
        lab = {f"{a} × {b}": p for (a, b), p in combos.items()}
        res.arrays["combos"] = lab
        res.tables["combos"] = _summ_table(lab, src, level_col="조합")
    if spec.continuous is not None:
        grid, curve = post.continuous_curve()
        res.arrays["curve"] = (grid, curve)
        ce = spec.continuous
        lo, mid, hi = float(ce.values.min()), float(np.median(ce.values)), float(ce.values.max())
        if plan.continuous == "cal_bp":  # read along time: oldest -> youngest
            pts = {"이른 시기": hi, "중간": mid, "늦은 시기": lo}
            change_label, up_label = "변화(늦은−이른 시기)", "P(증가: 시간이 지나며)"
        elif plan.continuous == "date_ce":
            pts = {"이른 시기": lo, "중간": mid, "늦은 시기": hi}
            change_label, up_label = "변화(늦은−이른 시기)", "P(증가: 시간이 지나며)"
        else:
            pts = {"최솟값": lo, "중앙값": mid, "최댓값": hi}
            change_label, up_label = "변화(최댓값−최솟값)", "P(증가)"
        res.arrays["cont_points"] = pts
        at = {f"{k} ({v:.0f})": post.continuous_at(v) for k, v in pts.items()}
        res.arrays["cont_at"] = at
        res.tables["cont_at"] = _summ_table(at, src, level_col=ce.name)
        keys = list(at)
        d = at[keys[-1]] - at[keys[0]]
        rows = []
        for k, s in enumerate(src):
            sm = summarize(d[:, k])
            rows.append({"식이원": s, f"{change_label} 중앙값": sm["q50"], "95% 하한": sm["q2.5"],
                         "95% 상한": sm["q97.5"], up_label: float((d[:, k] > 0).mean())})
        res.tables["cont_change"] = pd.DataFrame(rows)
        b = post.P["b"]
        for j in range(b.shape[1]):
            diag_chains[f"ilr.cont[{j + 1}]"] = b[:, j].reshape(C, S)
        for k, s in enumerate(src):
            diag_chains[f"p@{keys[0]}[{s}]"] = at[keys[0]][:, k].reshape(C, S)
            diag_chains[f"p@{keys[-1]}[{s}]"] = at[keys[-1]][:, k].reshape(C, S)
    if "eps" in post.P:
        for j, t in enumerate(spec.tracers):
            diag_chains[f"epsilon[{t}]"] = post.P["eps"][:, j].reshape(C, S)
        res.tables["epsilon"] = pd.DataFrame([{"동위원소": t, **{k: v for k, v in summarize(post.P["eps"][:, j]).items()}}
                                              for j, t in enumerate(spec.tracers)])

    # --- individuals -------------------------------------------------------
    ind = post.individual_p()
    rows = []
    info = df.set_index("sample_id")
    individual_effect = any(p[0] == "sample_id" for p in plan.factors)
    for i, sid in enumerate(spec.ids):
        r = {"시료ID": sid}
        for key, lab in INFO_COLUMNS:
            if key in info.columns:
                v = info.at[sid, key]
                if isinstance(v, str) and not v:
                    continue
                if not (isinstance(v, float) and not np.isfinite(v)):
                    r[lab] = v
        for j, t in enumerate(spec.tracers):
            r[t] = float(spec.X[i, j])
        for k, s in enumerate(src):
            q = np.quantile(ind[:, i, k], [0.025, 0.5, 0.975])
            r[f"{s} 중앙값"] = q[1]
            r[f"{s} 2.5%"] = q[0]
            r[f"{s} 97.5%"] = q[2]
        rows.append(r)
    res.tables["individual"] = pd.DataFrame(rows)
    res.arrays["individual_effect"] = individual_effect
    res.arrays["rows"] = df

    # --- combined sources --------------------------------------------------
    if plan.combine:
        groups = {}
        for k, v in plan.combine.items():
            mapped = [resolve_source(wb, x) for x in v]
            groups[k] = sorted({m for m in mapped if m in src})
        groups = {k: v for k, v in groups.items() if v}
        covered = {s for v in groups.values() for s in v}
        for s in src:
            if s not in covered:
                groups[s] = [s]
        cnames, cg = combine_draws(g, src, groups)
        comb = {glabel: cg}
        for fi, f in enumerate(spec.factors):
            if len(f.labels) > MAX_CONTRAST_LEVELS:
                continue
            for lab, p in named[f.name].items():
                comb[f"{f.name}: {lab}"] = combine_draws(p, src, groups)[1]
        res.arrays["combined"] = (cnames, comb)
        ctab = _summ_table(comb, cnames, level_col="수준")
        # Convergence of the sums: combined sources often mix even when their parts do not.
        ctab["R̂"] = [dg.split_rhat(comb[lab][:, cnames.index(s)].reshape(C, S)) for lab, s in zip(ctab["수준"], ctab["식이원"])]
        res.tables["combined"] = ctab
        res.tables["combined_prior"] = pd.DataFrame({"결합 식이원": cnames,
                                                      "구성": [" + ".join(groups[c]) for c in cnames],
                                                      "사후 결합 시 유효 사전 α": aggregated_prior_alpha(spec.alpha, src, groups)})
        res.notes.append("사후(a posteriori) 식이원 결합은 사전분포의 가중치를 바꿉니다: 결합한 식이원 수가 다르면 "
                         "'무정보' 사전분포가 정보적 사전분포가 됩니다(MixSIAR combine_sources).")

    # --- diagnostics, LOO, PPC --------------------------------------------
    diag = pd.DataFrame(dg.diagnose(diag_chains))
    res.tables["diagnostics"] = diag
    ll = post.pointwise_loglik()
    res.loo = dg.psis_loo(ll)
    res.loo["waic"] = dg.waic(ll)
    pred = post.predictive()
    inside = ((spec.X >= pred["lo"]) & (spec.X <= pred["hi"])).mean(axis=0)
    res.tables["ppc"] = pd.DataFrame({"동위원소": spec.tracers, "95% 예측구간 포함률": inside})
    res.arrays["pred"] = pred
    res.arrays["khat"] = res.loo["khat"]
    res.arrays["individual"] = ind
    res.seconds = time.time() - t0
    n_bad_r = int((diag["rhat"] > 1.1).sum())
    n_bad_e = int((diag["ess"] < 400).sum())
    if n_bad_r:
        chains_tab, spread = _chain_medians(post, g, named, spec, src)
        res.tables["chains"] = chains_tab
        if spread > 0.1:
            worst = chains_tab.groupby("식이원")["체인 간 차이"].max().sort_values(ascending=False)
            res.notes.append(
                f"R-hat > 1.1인 모수 {n_bad_r}개: 체인마다 다른 해에 머물렀습니다(다봉 사후분포; 체인별 중앙값 차이 최대 {spread:.2f}). "
                f"가장 크게 갈린 식이원: {', '.join(worst.index[:3])}. 이 식이원들은 이 자료의 동위원소로 서로 구별되지 않으므로, "
                "실행길이를 늘리기보다 식이원분류에서 묶거나 결합 식이원으로 해석하고, 가능하면 δ34S 같은 동위원소를 추가하세요.")
        else:
            res.notes.append(f"R-hat > 1.1인 모수 {n_bad_r}개: 수렴하지 않았습니다. 더 긴 실행길이(예: normal/long)로 다시 실행하세요.")
    if n_bad_e:
        res.notes.append(f"유효표본크기(ESS) < 400인 모수 {n_bad_e}개: 사후 요약의 몬테카를로 오차가 큽니다.")
    if res.loo["n_k_gt_0_7"]:
        res.notes.append(f"PSIS-LOO Pareto k > 0.7 관측 {res.loo['n_k_gt_0_7']}개: LOO 값이 불안정할 수 있습니다.")
    for f in spec.factors:
        if f.random and len(f.labels) < 5:
            res.notes.append(f"'{f.name}' 무작위효과 수준이 {len(f.labels)}개뿐이라 분산(sigma) 추정이 불안정합니다. "
                             "관심 있는 비교라면 고정효과가 더 적절할 수 있습니다.")
    return res


def run_all(wb: Workbook, run=None, seed=None, n_jobs=None,
            progress: Optional[Callable[[str], None]] = None) -> RunOutput:
    t0 = time.time()
    run = run or wb.settings["run"]
    seed = int(seed if seed is not None else wb.settings["seed"])
    say = progress or (lambda m: None)
    results: List[AnalysisResult] = []

    def run_plan(plan, i, total):
        say(f"[{i}/{total}] {plan.name}")
        r = analyse(wb, plan, run, seed + i, n_jobs)
        if r.error:
            say(f"   오류: {r.error}")
            wb.issues.append(Issue("error", f"분석 '{plan.name}' 실행 불가: {r.error}"))
        results.append(r)

    for i, plan in enumerate(wb.plans):
        run_plan(plan, i + 1, len(wb.plans))
    # Every covariate model is compared with a base model fitted to the same consumers.
    extra = []
    for r in results:
        if r.ok and (r.plan.factors or r.plan.continuous):
            has_base = any(o.ok and o.subset_key == r.subset_key and not o.plan.factors and not o.plan.continuous
                           for o in results)
            if not has_base and r.subset_key not in {p.baseline_for for p in extra}:
                extra.append(AnalysisPlan(name=f"기본모형 [{r.plan.name}과 같은 표본]", consumer_filter=r.plan.consumer_filter,
                                          sources=r.plan.sources, tracers=r.plan.tracers, error=r.plan.error,
                                          alpha=r.plan.alpha, auto=True, baseline_for=r.subset_key, ids=list(r.ids)))
    for j, plan in enumerate(extra):
        run_plan(plan, len(wb.plans) + j + 1, len(wb.plans) + len(extra))
    comparisons = _compare(results)
    polygon = _polygon(wb)
    sens = _sensitivity(wb, results, run, seed, n_jobs, say) if wb.settings.get("sensitivity_tdf") else None
    return RunOutput(wb=wb, results=results, comparisons=comparisons, polygon=polygon, sensitivity=sens,
                     run={"run": run, "seed": seed}, seconds=time.time() - t0)


def _compare(results: List[AnalysisResult]) -> List[dict]:
    groups: Dict[str, List[AnalysisResult]] = {}
    for r in results:
        if r.ok:
            groups.setdefault(r.subset_key, []).append(r)
    out = []
    for key, rs in groups.items():
        if len(rs) < 2:
            continue
        table = dg.compare_models({r.plan.name: r.loo for r in rs})
        out.append({"subset": key, "n": len(rs[0].ids), "table": pd.DataFrame(table).rename(columns={
            "model": "모형", "looic": "LOOic", "se_looic": "SE", "dlooic": "ΔLOOic", "se_dlooic": "SE(Δ)",
            "weight": "가중치"})})
    return out


def _polygon(wb: Workbook) -> Optional[pd.DataFrame]:
    tr = wb.tracers
    df = wb.samples
    c = df[(df["_role"] == "consumer") & df["_use"]]
    if not len(c):
        return None
    names = list(wb.sources)
    m = np.array([[wb.sources[s].mean[t] for t in tr] for s in names])
    s = np.array([[wb.sources[s].sd[t] for t in tr] for s in names])
    tm = np.array([[wb.tdf[n][t][0] for t in tr] for n in names])
    ts = np.array([[wb.tdf[n][t][1] for t in tr] for n in names])
    if len(tr) >= 2:
        prop = geometry.mixing_polygon(c[tr[:2]].to_numpy(float), m[:, :2], s[:, :2], tm[:, :2], ts[:, :2])
        method = f"{tr[0]}–{tr[1]} 혼합다각형(Smith et al. 2013)"
    else:
        prop = geometry.range_check(c[tr].to_numpy(float), m, s, tm, ts)
        method = f"{tr[0]} 범위"
    return pd.DataFrame({"시료ID": c["sample_id"].values, "다각형 내부 비율": prop, "판정": np.where(
        prop < 0.05, "밖(재검토)", np.where(prop < 0.5, "경계", "내부")), "방법": method})


def _sensitivity(wb, results, run, seed, n_jobs, say) -> Optional[pd.DataFrame]:
    rows = []
    for r in results:
        if not r.ok or r.plan.factors or r.plan.continuous or r.plan.baseline_for:
            continue
        for shift in (-1.0, 1.0):
            say(f"   TDF 민감도: {r.plan.name} δ15N {shift:+.0f}‰")
            spec, _, _ = build_spec(wb, r.plan)
            if "d15N" not in spec.tracers:
                continue
            j = spec.tracers.index("d15N")
            spec.tdf_mean = spec.tdf_mean.copy()
            spec.tdf_mean[:, j] += shift
            post = Posterior(fit_model(spec, run=run, seed=seed, n_jobs=n_jobs))
            g = post.global_p()
            base = r.arrays["global"]
            for k, s in enumerate(spec.sources.names):
                rows.append({"분석": r.plan.name, "TDF δ15N 이동": f"{shift:+.0f}‰", "식이원": s,
                             "기준 중앙값": float(np.median(base[:, k])), "변경 후 중앙값": float(np.median(g[:, k])),
                             "변경 후 95%": f"{np.quantile(g[:, k], .025):.2f}–{np.quantile(g[:, k], .975):.2f}"})
    return pd.DataFrame(rows) if rows else None
