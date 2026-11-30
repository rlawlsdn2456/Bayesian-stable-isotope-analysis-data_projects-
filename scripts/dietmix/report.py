"""HTML report, Excel tables and JSON summary for a pipeline RunOutput."""

from __future__ import annotations

import datetime as _dt
import html
import json
import math
import os
import platform
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from . import __version__
from . import figures as F
from . import radiocarbon as rc

ESC = html.escape


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _fmt(v, nd=3):
    if isinstance(v, (float, np.floating)):
        if not math.isfinite(v):
            return "–"
        return f"{v:.{nd}f}"
    return ESC(str(v))


def table_html(df: Optional[pd.DataFrame], nd=3, cls="") -> str:
    if df is None or df.empty:
        return "<p class='muted'>표시할 값이 없습니다.</p>"
    head = "".join(f"<th>{ESC(str(c))}</th>" for c in df.columns)
    body = []
    for _, r in df.iterrows():
        cells = []
        for c in df.columns:
            v = r[c]
            num = isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, bool)
            cells.append(f"<td class='{'num' if num else ''}'>{_fmt(v, nd) if num else ESC(str(v))}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return f"<div class='tw'><table class='{cls}'><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table></div>"


def fig_html(item: Optional[dict], num: List[int]) -> str:
    if not item:
        return ""
    num[0] += 1
    return (f"<figure id='{ESC(item['key'])}'><div class='plate'>{item['svg']}</div>"
            f"<figcaption><b>그림 {num[0]}.</b> {ESC(item['title'])}"
            f"{(' — ' + ESC(item['caption'])) if item['caption'] else ''}</figcaption></figure>")


def _slug(s: str) -> str:
    keep = "".join(ch if ch.isalnum() else "_" for ch in s)
    return keep.strip("_")[:40] or "x"


# ---------------------------------------------------------------------------
# Findings
# ---------------------------------------------------------------------------


def key_findings(out) -> List[str]:
    lines = []
    comp_by_subset = {c["subset"]: c["table"] for c in out.comparisons}
    for r in out.results:
        if not r.ok or r.plan.baseline_for:
            continue
        spec = r.spec
        max_r = float(r.tables["diagnostics"]["rhat"].max())
        if max_r > 1.1:
            lines.append(f"<b>{ESC(r.plan.name)}</b> (n={len(r.ids)}): 체인이 수렴하지 않아(R̂ 최대 {max_r:.2f}) 해석을 보류합니다. "
                         "분석 결과의 체인별 중앙값 표와 결합 식이원 결과(R̂ 열)를 확인하세요.")
            continue
        if not spec.factors and spec.continuous is None:
            t = r.tables["global"]
            top = t.sort_values("50%", ascending=False).head(2)
            parts = [f"{row['식이원']} {row['50%']:.2f} (95% {row['2.5%']:.2f}–{row['97.5%']:.2f})" for _, row in top.iterrows()]
            lines.append(f"<b>{ESC(r.plan.name)}</b> (n={len(r.ids)}): 기여도 중앙값이 큰 식이원은 " + ", ".join(parts) + ".")
            continue
        comp = comp_by_subset.get(r.subset_key)
        loo_txt = ""
        if comp is not None:
            base = comp[comp["모형"].str.startswith("기본모형") | comp["모형"].str.endswith("기본모형")]
            me = comp[comp["모형"] == r.plan.name]
            if len(base) and len(me):
                d = float(me["LOOic"].iloc[0] - base["LOOic"].iloc[0])
                se = float(max(me["SE(Δ)"].iloc[0], base["SE(Δ)"].iloc[0]))
                if d < 0 and abs(d) > 2 * se:
                    loo_txt = f" LOOic가 기본모형보다 {abs(d):.1f} 낮아(SE {se:.1f}) 예측 성능이 분명히 좋습니다."
                elif d < 0:
                    loo_txt = f" LOOic 차이 {d:.1f} (SE {se:.1f})로 기본모형 대비 예측 개선은 불확실합니다."
                else:
                    loo_txt = f" LOOic가 기본모형보다 {d:.1f} 높아(SE {se:.1f}) 기본모형 대비 예측 개선 근거가 없습니다."
        strong = []
        for fi, f in enumerate(spec.factors):
            ct = r.tables.get(f"contrasts{fi}")
            if ct is None:
                continue
            for _, row in ct.iterrows():
                p = row["P(A>B)"]
                if p >= 0.95 or p <= 0.05:
                    hi, lo = (row["수준 A"], row["수준 B"]) if p >= 0.5 else (row["수준 B"], row["수준 A"])
                    pp = p if p >= 0.5 else 1 - p
                    d = abs(row["차이(A−B) 중앙값"])
                    strong.append(f"{row['식이원']}: {hi} > {lo} (차이 중앙값 {d:.2f}, 사후확률 {pp:.2f})")
        if spec.continuous is not None:
            ch = r.tables["cont_change"]
            pcol = [c for c in ch.columns if c.startswith("P(")][0]
            dcol = [c for c in ch.columns if c.endswith("중앙값")][0]
            for _, row in ch.iterrows():
                if row[pcol] >= 0.95 or row[pcol] <= 0.05:
                    way = "증가" if row[pcol] >= 0.95 else "감소"
                    strong.append(f"{row['식이원']} {way} ({dcol.split(' 중앙값')[0]} {row[dcol]:+.2f}, "
                                  f"사후확률 {max(row[pcol], 1 - row[pcol]):.2f})")
        txt = f"<b>{ESC(r.plan.name)}</b> (n={len(r.ids)}): "
        txt += ("사후확률 0.95 이상으로 지지되는 차이 — " + "; ".join(ESC(s) for s in strong[:6]) + "."
                if strong else "사후확률 0.95 이상으로 지지되는 식이원 기여도 차이는 없습니다.")
        txt += ESC(loo_txt)
        lines.append(txt)
    return lines


# ---------------------------------------------------------------------------
# Methods text and references
# ---------------------------------------------------------------------------

REFERENCES = [
    "Stock BC, Semmens BX (2016) MixSIAR GUI User Manual. Version 3.1. https://github.com/brianstock/MixSIAR",
    "Stock BC, Jackson AL, Ward EJ, Parnell AC, Phillips DL, Semmens BX (2018) Analyzing mixing systems using a new generation of Bayesian tracer mixing models. PeerJ 6:e5096.",
    "Stock BC, Semmens BX (2016) Unifying error structures in commonly used biotracer mixing models. Ecology 97:2562–2569.",
    "Parnell AC, Phillips DL, Bearhop S, et al. (2013) Bayesian stable isotope mixing models. Environmetrics 24:387–399.",
    "Phillips DL, Inger R, Bearhop S, et al. (2014) Best practices for use of stable isotope mixing models in food-web studies. Can J Zool 92:823–835.",
    "Smith JA, Mazumder D, Suthers IM, Taylor MD (2013) To fit or not to fit: evaluating stable isotope mixing models using simulated mixing polygons. Methods Ecol Evol 4:612–618.",
    "Hoffman MD, Gelman A (2014) The No-U-Turn sampler: adaptively setting path lengths in Hamiltonian Monte Carlo. J Mach Learn Res 15:1593–1623.",
    "Betancourt M (2017) A conceptual introduction to Hamiltonian Monte Carlo. arXiv:1701.02434.",
    "Vehtari A, Gelman A, Gabry J (2017) Practical Bayesian model evaluation using leave-one-out cross-validation and WAIC. Stat Comput 27:1413–1432.",
    "Gelman A, Carlin JB, Stern HS, et al. (2013) Bayesian Data Analysis, 3rd ed. CRC Press.",
    "Reimer PJ, Austin WEN, Bard E, et al. (2020) The IntCal20 Northern Hemisphere radiocarbon age calibration curve (0–55 cal kBP). Radiocarbon 62:725–757.",
    "Heaton TJ, Köhler P, Butzin M, et al. (2020) Marine20 — the marine radiocarbon age calibration curve (0–55,000 cal BP). Radiocarbon 62:779–820.",
    "DeNiro MJ (1985) Postmortem preservation and alteration of in vivo bone collagen isotope ratios in relation to palaeodietary reconstruction. Nature 317:806–809.",
    "van Klinken GJ (1999) Bone collagen quality indicators for palaeodietary and radiocarbon measurements. J Archaeol Sci 26:687–695.",
    "Bocherens H, Drucker D (2003) Trophic level isotopic enrichment of carbon and nitrogen in bone collagen: case studies from recent and ancient terrestrial ecosystems. Int J Osteoarchaeol 13:46–53.",
    "Fernandes R, Millard AR, Brabec M, Nadeau M-J, Grootes P (2014) Food Reconstruction Using Isotopic Transferred Signals (FRUITS): a Bayesian model for diet reconstruction. PLoS ONE 9:e87436.",
    "Fraser RA, Bogaard A, Charles M, et al. (2013) Assessing natural variation and the effects of charring, burial and pre-treatment on the stable carbon and nitrogen isotope values of archaeobotanical cereals and pulses. J Archaeol Sci 40:4754–4766.",
]


def methods_text(out) -> str:
    wb = out.wb
    r0 = next((r for r in out.results if r.ok), None)
    run = r0.posterior.fit.run if r0 else {}
    tr = ", ".join(F.iso_label(t).split(" ")[0] for t in wb.tracers)
    src = ", ".join(wb.sources)
    err = {"resid*process": "잔차×과정 오차(multiplicative residual × process error; Stock & Semmens 2016)",
           "process": "과정 오차만 사용하는 MixSIR형 오차", "resid": "잔차 오차만(동위원소 간 공분산을 포함한 다변량정규 오차, 정밀도행렬 ~ Wishart(I, 동위원소 수+1))"}[wb.settings["error"]]
    s = wb.settings
    tdf_txt = "; ".join(f"{k}: " + ", ".join(f"{F.iso_label(t).split(' ')[0]} {m:+.1f}±{sd:.1f}‰" for t, (m, sd) in v.items())
                        for k, v in wb.tdf.items())
    txt = (
        f"소비자 시료의 {tr} 값을 이용해 베이지안 동위원소 혼합모형으로 식이원({src})의 식단 기여도를 추정하였다. "
        f"모형 구조는 MixSIAR(Stock et al. 2018)를 따랐다: 전체 식단비율에 Dirichlet 사전분포(α={_alpha_txt(out)})를 두고, "
        "집단 요인(고정효과는 첫 수준을 기준으로 한 N(0,1) 편차, 무작위효과는 N(0,σ²), σ~U(0,20))과 연속 공변량(표준화한 값에 대한 기울기, N(0, 분산 1000))의 효과를 "
        "등거리 로그비(ILR) 공간에서 더하였다. 식이원 평균과 분산은 식이원 자료(평균·SD·n)를 사전정보로 함께 추정하였고, "
        f"영양단계 분별값(TDF)은 {tdf_txt}을 적용하였다. 오차 구조는 {err}이다. "
        f"사후분포는 {_sampler_txt(run)}으로 얻었으며, 수렴은 분할 Gelman–Rubin R̂(<1.1), "
        "유효표본크기(ESS) 및 Geweke 진단으로 확인하였다. 집단 간 차이는 사후 표본별 기여도 차이의 중앙값과 95% 신용구간, "
        "사후확률 P(A>B)로 요약하였다. 모형 간 예측 성능은 같은 개체를 대상으로 한 PSIS-LOO 정보기준(LOOic; Vehtari et al. 2017)으로 비교하였다. "
        f"콜라겐 품질은 C:N {s['qc_cn_min']}–{s['qc_cn_max']}, 수율 {s['qc_yield_min']}% 이상을 기준으로 하였다"
        f"{'(기준 밖 시료 제외)' if s['qc_action'] == 'exclude' else '(기준 밖 시료는 표시 후 포함)'}. "
    )
    if out.wb.cal:
        txt += "방사성탄소연대는 IntCal20(Reimer et al. 2020)으로 보정하였고, 보정연대 분포의 중앙값을 연속 공변량으로 사용하였다(연대 불확실성은 모형에 전파하지 않음). "
    if len(wb.sources) > len(wb.tracers) + 1:
        txt += (f"식이원 수({len(wb.sources)})가 동위원소 수+1({len(wb.tracers) + 1})보다 많아 해가 유일하지 않으므로, "
                "개별 식이원 추정치보다 결합 식이원과 집단 간 상대적 차이를 중심으로 해석하였다. ")
    txt += f"분석에는 dietmix {__version__}(MixSIAR 모형 구조의 NumPy 재구현)을 사용하였다."
    return txt


def _sampler_txt(run) -> str:
    from .hmc import nuts_settings
    if os.environ.get("DIETMIX_SAMPLER", "").lower() == "rwm":
        return (f"적응형 블록 메트로폴리스-깁스 표본추출(MCMC; 체인 {run.get('chains', '–')}개, 반복 {run.get('chainLength', 0):,}회, "
                f"번인 {run.get('burn', 0):,}회, 솎음 {run.get('thin', '–')})")
    w, k, d = nuts_settings(int(run.get("chainLength", 1000)), int(run.get("burn", 500)), int(run.get("thin", 1)))
    return (f"기울기 기반 No-U-Turn 표본추출(NUTS; Hoffman & Gelman 2014; 체인 {run.get('chains', '–')}개, 체인마다 적응 {w:,}회 뒤 "
            f"표본 {k:,}개, 최대 트리 깊이 {d}, 대각/밀집 질량행렬 적응)")


def _alpha_txt(out):
    r = next((r for r in out.results if r.ok), None)
    if r is None:
        return "1"
    a = r.spec.alpha
    return f"{a[0]:g}" if np.allclose(a, a[0]) else ", ".join(f"{s}={v:g}" for s, v in zip(r.spec.sources.names, a))


CAVEATS = [
    "혼합모형의 결과는 식이원 선정과 TDF에 강하게 의존합니다. 식이원 값·TDF의 근거를 보고하고 필요하면 TDF 민감도 분석을 하세요.",
    "뼈 콜라겐의 δ13C·δ15N은 주로 단백질을 반영합니다(식단 경로 routing). 단백질 함량이 낮은 식물의 기여는 과소추정될 수 있으며, "
    "농도 의존(식이원요약의 Conc 열) 또는 FRUITS 같은 거대영양소 모형을 함께 검토하세요.",
    "식이원 수가 동위원소 수+1보다 많으면 해가 유일하지 않습니다. 결과는 가능한 조합의 범위이며 개별 식이원 값보다 결합 식이원과 상대 비교가 안정적입니다.",
    "고정효과 수준별 결과는 다른 요인을 기준수준(또는 무작위효과 평균)에 둔 값입니다. 2요인 모형의 조합표로 교차 결과를 확인하세요.",
    "사후확률 P(A>B)는 빈도주의 p값이 아닙니다. 0.95 이상은 '주어진 모형과 사전분포 아래 A가 클 확률이 95% 이상'이라는 뜻입니다.",
    "연속 공변량(보정연대 등)은 보정 중앙값을 사용하므로 연대 불확실성이 기울기에 반영되지 않습니다. 보정 범위가 넓은 시료가 많으면 연대구간(범주) 모형과 비교하세요.",
    "해양·담수 자원 비중이 큰 개체의 방사성탄소연대에는 저장고 효과가 있을 수 있습니다. 해양식이비율·ΔR 열로 혼합곡선 보정을 적용하거나 결과 해석 시 명시하세요.",
    "성별·연령·병리와 식단의 연관은 인과관계를 의미하지 않습니다. 표본 수, 매장 맥락, 보존 편향을 함께 고려하세요.",
]


# ---------------------------------------------------------------------------
# Report assembly
# ---------------------------------------------------------------------------

CSS = """
:root{--surface:#fcfcfb;--page:#f9f9f7;--ink:#0b0b0b;--ink2:#52514e;--muted:#898781;--grid:#e1e0d9;--axis:#c3c2b7;
--accent:#2a78d6;--warn:#b86e00;--bad:#d03b3b;--good:#006300;--ring:rgba(11,11,11,.10);--plate:#fcfcfb}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--surface:#1a1a19;--page:#0d0d0d;--ink:#fff;--ink2:#c3c2b7;
--muted:#898781;--grid:#2c2c2a;--axis:#383835;--accent:#3987e5;--warn:#fab219;--bad:#e66767;--good:#0ca30c;--ring:rgba(255,255,255,.10)}}
:root[data-theme="dark"]{--surface:#1a1a19;--page:#0d0d0d;--ink:#fff;--ink2:#c3c2b7;--muted:#898781;--grid:#2c2c2a;--axis:#383835;
--accent:#3987e5;--warn:#fab219;--bad:#e66767;--good:#0ca30c;--ring:rgba(255,255,255,.10)}
*{box-sizing:border-box}html{background:var(--page)}
body{margin:0;background:var(--page);color:var(--ink);font:15px/1.65 system-ui,-apple-system,"Segoe UI","Noto Sans KR","Malgun Gothic",sans-serif}
main{max-width:1080px;margin:0 auto;padding:32px 16px 80px}
header.top{border-bottom:1px solid var(--grid);padding-bottom:18px;margin-bottom:8px}
h1{font-size:28px;line-height:1.25;margin:0 0 6px;letter-spacing:-.01em}h2{font-size:21px;margin:44px 0 10px;padding-top:6px;border-top:1px solid var(--grid)}
h3{font-size:17px;margin:28px 0 8px}h4{font-size:15px;margin:18px 0 6px;color:var(--ink2)}
p{margin:6px 0 10px}.muted{color:var(--muted)}.meta{color:var(--ink2);font-size:13.5px}
nav.toc{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:13.5px;margin:12px 0 0}nav.toc a{color:var(--accent);text-decoration:none}
.tw{overflow-x:auto;margin:8px 0 14px;border:1px solid var(--ring);border-radius:8px;background:var(--surface)}
table{border-collapse:collapse;width:100%;font-size:13px}th,td{padding:6px 10px;border-bottom:1px solid var(--grid);text-align:left;white-space:nowrap}
th{background:var(--surface);color:var(--ink2);font-weight:600;position:sticky;top:0}td.num{text-align:right;font-variant-numeric:tabular-nums}
tbody tr:last-child td{border-bottom:none}
figure{margin:14px 0 22px}.plate{background:var(--plate);border:1px solid var(--ring);border-radius:10px;padding:10px;overflow-x:auto}
.plate svg,.plate img{max-width:100%;height:auto;display:block}figcaption{font-size:13px;color:var(--ink2);margin-top:6px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin:14px 0}
.card{background:var(--surface);border:1px solid var(--ring);border-radius:10px;padding:12px 14px}
.card .v{font-size:26px;font-weight:600}.card .l{font-size:12.5px;color:var(--ink2)}
.note{border-left:3px solid var(--warn);background:var(--surface);padding:8px 12px;margin:8px 0;border-radius:0 8px 8px 0;font-size:14px}
.note.err{border-color:var(--bad)}.note.ok{border-color:var(--good)}
ul.find li{margin:4px 0}details{margin:8px 0}summary{cursor:pointer;color:var(--accent)}
.methods{background:var(--surface);border:1px solid var(--ring);border-radius:10px;padding:14px 16px}
.pill{display:inline-block;border:1px solid var(--ring);border-radius:999px;padding:1px 9px;font-size:12px;color:var(--ink2);margin-right:4px}
@media print{nav.toc{display:none}h2{break-before:page}.plate{break-inside:avoid}}
"""


def build(out, out_dir: str, title: Optional[str] = None) -> Dict[str, str]:
    os.makedirs(out_dir, exist_ok=True)
    fig_dir = os.path.join(out_dir, "figures")
    figs = F.FigureSet(fig_dir)
    wb = out.wb
    df = wb.samples
    consumers = df[(df["_role"] == "consumer") & df["_use"]]
    title = title or f"동위원소 식단 기여도 베이지안 분석 보고서 — {os.path.basename(wb.path)}"
    now = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    num = [0]
    H: List[str] = []
    toc: List[tuple] = []

    def sec(id_, name):
        toc.append((id_, name))
        H.append(f"<h2 id='{id_}'>{ESC(name)}</h2>")

    # ---------------- Summary ----------------
    sec("summary", "1. 요약")
    n_cons = len(consumers)
    n_src = int((df["_role"] == "source").sum())
    ok = [r for r in out.results if r.ok]
    H.append("<div class='cards'>"
             f"<div class='card'><div class='v'>{n_cons}</div><div class='l'>분석 소비자 (품질관리 통과)</div></div>"
             f"<div class='card'><div class='v'>{len(wb.sources)}</div><div class='l'>식이원 ({n_src}개 시료 + 요약값)</div></div>"
             f"<div class='card'><div class='v'>{len(ok)}</div><div class='l'>적합한 모형</div></div>"
             f"<div class='card'><div class='v'>{len(wb.cal)}</div><div class='l'>보정한 방사성탄소연대</div></div></div>")
    H.append("<ul class='find'>" + "".join(f"<li>{t}</li>" for t in key_findings(out)) + "</ul>")
    errs = [i for i in wb.issues if i.level == "error"]
    for i in errs:
        H.append(f"<div class='note err'>{ESC(i.sample_id + ': ' if i.sample_id else '')}{ESC(i.message)}</div>")
    under = [i for i in wb.issues if "underdetermined" in i.message]
    for i in under:
        H.append(f"<div class='note'>{ESC(i.message)}</div>")

    # ---------------- Data ----------------
    sec("data", "2. 자료와 품질관리")
    counts = df.groupby(["_role", df.get("sample_type", pd.Series([""] * len(df)))], dropna=False).size()
    ctab = counts.reset_index()
    ctab.columns = ["역할", "시료유형", "n"]
    ctab["역할"] = ctab["역할"].map({"consumer": "소비자", "source": "식이원", "exclude": "제외"})
    H.append(table_html(ctab, 0))
    qc = df[(df["_qc"] != "") | (df["_correction"] != "")][["sample_id", "_role", "_qc", "_correction", "_use"]].copy()
    qc.columns = ["시료ID", "역할", "품질관리", "보정", "분석 사용"]
    qc["역할"] = qc["역할"].map({"consumer": "소비자", "source": "식이원", "exclude": "제외"})
    qc["분석 사용"] = qc["분석 사용"].map({True: "예", False: "아니오"})
    H.append("<h4>품질관리·보정 기록</h4>")
    H.append(f"<p class='meta'>기준: C:N {wb.settings['qc_cn_min']}–{wb.settings['qc_cn_max']}, 콜라겐 수율 ≥ {wb.settings['qc_yield_min']}% "
             f"(식물 시료 제외) · 처리: {'제외' if wb.settings['qc_action'] == 'exclude' else '표시만'}</p>")
    H.append(table_html(qc) if len(qc) else "<p class='muted'>품질관리 기준을 벗어난 시료가 없습니다.</p>")
    desc = _descriptives(wb, consumers)
    H.append("<h4>소비자 동위원소 기술통계</h4>")
    H.append(table_html(desc, 2))

    # ---------------- Dates ----------------
    if wb.cal:
        sec("dates", "3. 방사성탄소연대 보정")
        rows = []
        for sid, c in wb.cal.items():
            r = df[df["sample_id"] == sid].iloc[0]
            rows.append({"시료ID": sid, "측정번호": r.get("lab_code", ""), "14C BP": f"{c.age:.0f} ± {c.error:.0f}",
                         "보정 중앙값": rc.bp_to_calendar(c.median), "cal BP 중앙값": int(c.median),
                         "95.4% 범위": rc.format_ranges(c.hpd95), "68.3% 범위": rc.format_ranges(c.hpd68),
                         "연대구간": r.get("date_bin", "") if "date_bin" in df else "",
                         "구간 확률": r.get("date_bin_prob", np.nan) if "date_bin_prob" in df else np.nan,
                         "비고": c.note})
        H.append(table_html(pd.DataFrame(rows).sort_values("cal BP 중앙값", ascending=False), 2))
        H.append(fig_html(figs.add(F.calibrated_dates(wb.cal), "calibrated_dates", "방사성탄소연대 보정 확률분포",
                                   "IntCal20 보정. 막대는 95.4% 최고밀도구간."), num))
        if wb.date_bins:
            H.append("<p class='meta'>연대구간: " + "; ".join(
                f"{ESC(b[0])} ({rc.bp_to_calendar(b[1])}–{rc.bp_to_calendar(b[2])})" for b in wb.date_bins) +
                ". 각 시료는 보정 확률이 가장 큰 구간에 배정되며, 구간 확률 < 0.80이면 배정이 불확실합니다.</p>")

    # ---------------- Sources ----------------
    sec("sources", "4. 식이원과 TDF")
    srows = []
    for name, s in wb.sources.items():
        row = {"식이원": name, "유형": "식물" if s.kind == "plant" else "동물", "n": s.n, "출처": s.origin}
        for t in wb.tracers:
            row[f"{t} 평균±SD"] = f"{s.mean[t]:.2f} ± {s.sd[t]:.2f}"
            row[f"TDF {t}"] = f"{wb.tdf[name][t][0]:+.2f} ± {wb.tdf[name][t][1]:.2f}"
        row["TDF 출처"] = wb.tdf_origin[name]
        if any(m != [k] for k, m in wb.source_members.items()):
            row["구성"] = " + ".join(wb.source_members.get(name, [name]))
        srows.append(row)
    H.append(table_html(pd.DataFrame(srows), 2))
    dropped = [k for k in wb.raw_sources if not any(k in m for m in wb.source_members.values())]
    if dropped:
        H.append(f"<p class='meta'>식이원분류 시트에서 제외한 식이원: {ESC(', '.join(dropped))}</p>")
    H.extend(_isotope_maps(wb, consumers, figs, num))
    color_by = next((k for k in ("region", "sample_type", "period", "date_bin", "sex") if k in consumers and
                     consumers[k].astype(str).str.strip().ne("").any()), None)
    H.append(fig_html(figs.add(F.isospace(wb, consumers, color_by), "isospace", "동위원소 공간 그림",
                               "식이원은 TDF를 더한 평균 ±1 SD. 소비자가 식이원 다각형 안에 있어야 혼합모형이 성립합니다."), num))
    if out.polygon is not None:
        pv = out.polygon
        n_out = int((pv["판정"] == "밖(재검토)").sum())
        H.append(f"<p>혼합다각형 모의실험(1,500회)에서 다각형 안에 든 비율이 5% 미만인 소비자는 <b>{n_out}명</b>입니다"
                 f"{' — 식이원 누락이나 TDF 부적합을 재검토하세요.' if n_out else '.'}</p>")
        f = F.mixing_polygon_fig(wb, consumers, pv)
        if f is not None:
            H.append(fig_html(figs.add(f, "mixing_polygon", "혼합다각형 모의실험", "색이 옅을수록 다각형 밖에 자주 놓임"), num))
        H.append("<details><summary>소비자별 혼합다각형 결과</summary>" + table_html(pv, 3) + "</details>")

    # ---------------- Analyses ----------------
    sec("models", "5. 분석별 결과")
    H.extend(_region_base_comparison(out, wb, figs, num))
    for r in out.results:
        H.append(_analysis_html(r, figs, num, toc, wb))

    # ---------------- Comparison ----------------
    sec("compare", "6. 모형 비교 (PSIS-LOO)")
    H.append("<p>LOOic가 낮을수록 새 자료에 대한 예측 성능이 좋습니다. 비교는 <b>같은 개체</b>에 적합한 모형끼리만 합니다. "
             "ΔLOOic가 SE(Δ)의 약 2배보다 작으면 두 모형의 차이는 불확실하다고 봅니다. 가중치는 MixSIAR compare_models와 같은 "
             "Akaike형 가중치입니다.</p>")
    if not out.comparisons:
        H.append("<p class='muted'>같은 개체를 공유하는 모형 쌍이 없습니다.</p>")
    for c in out.comparisons:
        H.append(f"<h4>표본 {ESC(c['subset'])} (n={c['n']})</h4>" + table_html(c["table"], 2))

    if out.sensitivity is not None:
        sec("sensitivity", "7. TDF 민감도")
        H.append("<p>기본모형의 δ15N TDF를 모든 식이원에서 ±1‰ 이동해 다시 적합한 결과입니다. 중앙값이 크게 바뀌는 식이원은 TDF 선택에 민감합니다.</p>")
        H.append(table_html(out.sensitivity, 3))

    sec("methods", "8. 방법 서술(논문용 초안)과 해석상 유의점")
    H.append(f"<div class='methods'><p>{ESC(methods_text(out))}</p></div>")
    H.append("<h4>해석상 유의점</h4><ul>" + "".join(f"<li>{ESC(c)}</li>" for c in CAVEATS) + "</ul>")
    H.append("<h4>참고문헌</h4><ol class='meta'>" + "".join(f"<li>{ESC(x)}</li>" for x in REFERENCES) + "</ol>")

    sec("repro", "9. 재현 정보")
    info = pd.DataFrame([
        {"항목": "입력 파일", "값": os.path.basename(wb.path)},
        {"항목": "실행 시각", "값": now},
        {"항목": "MCMC", "값": json.dumps(next((r.posterior.fit.run for r in ok), {}), ensure_ascii=False)},
        {"항목": "난수 seed", "값": out.run["seed"]},
        {"항목": "오차 구조 기본값", "값": wb.settings["error"]},
        {"항목": "총 소요 시간", "값": f"{out.seconds:.0f}초"},
        {"항목": "소프트웨어", "값": f"dietmix {__version__}; Python {platform.python_version()}; NumPy {np.__version__}; pandas {pd.__version__}"},
        {"항목": "그림 글꼴", "값": F.FONT or "CJK 글꼴 없음(PNG의 한글이 깨질 수 있음; HTML 그림은 정상)"},
    ])
    H.append(table_html(info))
    other = [i for i in wb.issues if i.level != "error" and "underdetermined" not in i.message]
    if other:
        H.append("<details><summary>자료 점검 메시지 " + str(len(other)) + "건</summary><ul class='meta'>" +
                 "".join(f"<li>[{ESC(i.level)}] {ESC(i.sample_id + ': ' if i.sample_id else '')}{ESC(i.message)}</li>" for i in other)
                 + "</ul></details>")

    toc_html = "<nav class='toc'>" + "".join(f"<a href='#{a}'>{ESC(b)}</a>" for a, b in toc if not a.startswith("m_")) + "</nav>"
    doc = (f"<!doctype html><html lang='ko'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
           f"<title>식단 기여도 분석 보고서</title><style>{CSS}</style></head><body><main>"
           f"<header class='top'><h1>{ESC(title)}</h1><div class='meta'>생성 {now} · 실행길이 {ESC(str(out.run['run'] if isinstance(out.run['run'], str) else 'custom'))} · seed {out.run['seed']} · "
           f"MixSIAR 모형 구조 기반 베이지안 혼합모형 (dietmix {__version__})</div>{toc_html}</header>"
           + "".join(H) + "</main></body></html>")
    paths = {}
    paths["html"] = os.path.join(out_dir, "report.html")
    with open(paths["html"], "w", encoding="utf-8") as fh:
        fh.write(doc)
    paths["xlsx"] = write_excel(out, os.path.join(out_dir, "results.xlsx"), desc)
    paths["json"] = write_json(out, os.path.join(out_dir, "summary.json"))
    paths["figures"] = fig_dir
    return paths


def _isotope_maps(wb, consumers, figs, num) -> List[str]:
    if not {"lat", "lon"} <= set(consumers.columns) and not getattr(wb, "region_centres", {}):
        return []
    c = consumers.copy()
    for col in ("lat", "lon"):
        if col not in c:
            c[col] = np.nan
    c["lat"] = pd.to_numeric(c["lat"], errors="coerce")
    c["lon"] = pd.to_numeric(c["lon"], errors="coerce")
    out = []
    for t in wb.tracers[:2]:
        pts = []
        withc = c[np.isfinite(c["lat"]) & np.isfinite(c["lon"])]
        key = "site" if "site" in withc else None
        if key:
            for site, g in withc.groupby(key):
                pts.append({"name": str(site), "lat": g["lat"].mean(), "lon": g["lon"].mean(), "n": len(g), "value": g[t].mean()})
        if "region" in c:
            for reg, g in c[~(np.isfinite(c["lat"]) & np.isfinite(c["lon"]))].groupby("region"):
                if reg in wb.region_centres:
                    la, lo = wb.region_centres[reg]
                    pts.append({"name": str(reg), "lat": la, "lon": lo, "n": len(g), "value": g[t].mean(), "approx": True})
        f = F.isotope_map(pts, t, f"소비자 평균 {F.iso_label(t)} 지도")
        if f is not None:
            out.append(fig_html(figs.add(f, f"map_{t}", f"유적별 평균 {t}",
                                         "좌표 없는 유적은 지역 중심(대략)에 합쳐 표시"), num))
    return out


def _descriptives(wb, consumers) -> pd.DataFrame:
    rows = []
    keys = [k for k in ("sample_type", "sex", "age_class", "pathology", "period", "date_bin", "taxon", "burial")
            if k in consumers and consumers[k].astype(str).str.strip().ne("").any()]
    for k in keys:
        for lev, g in consumers.groupby(consumers[k].astype(str).str.strip().replace("", "(미기재)")):
            row = {"구분": wb.label(k), "수준": lev, "n": len(g)}
            for t in wb.tracers:
                row[f"{t} 평균"] = g[t].mean()
                row[f"{t} SD"] = g[t].std(ddof=1) if len(g) > 1 else np.nan
            rows.append(row)
    return pd.DataFrame(rows)


def _level_points(rows_df, key, levels, src, wb, medians=False):
    """Map points for factor levels: mean coordinates of their consumers (or approximate region centres)."""
    pts = []
    centres = getattr(wb, "region_centres", {}) if wb is not None else {}
    has = "lat" in rows_df and "lon" in rows_df
    for lab, draws in levels.items():
        sub = rows_df[rows_df[key].astype(str) == str(lab)] if key in rows_df else rows_df.iloc[0:0]
        lat = lon = float("nan")
        approx = False
        if has:
            ok = sub[np.isfinite(pd.to_numeric(sub["lat"], errors="coerce")) & np.isfinite(pd.to_numeric(sub["lon"], errors="coerce"))]
            if len(ok):
                lat, lon = float(ok["lat"].astype(float).mean()), float(ok["lon"].astype(float).mean())
        if not np.isfinite(lat):
            reg = str(lab) if key == "region" else (str(sub["region"].iloc[0]) if "region" in sub and len(sub) else "")
            if key == "region" and reg in centres:
                lat, lon = centres[reg]
                approx = True
        props = np.mean(draws, axis=0) if medians else np.median(draws, axis=0)
        pts.append({"name": str(lab), "lat": lat, "lon": lon, "n": max(1, len(sub)), "props": props, "approx": approx})
    return pts


def _single_region(plan):
    vals = (plan.consumer_filter or {}).get("region")
    return vals[0] if vals and len(vals) == 1 else None


def _region_base_comparison(out, wb, figs, num) -> List[str]:
    """Map and table of the per-region base models (each region fitted with its own sources)."""
    rs = [r for r in out.results if r.ok and not r.plan.baseline_for and not r.spec.factors
          and r.spec.continuous is None and _single_region(r.plan)]
    if len(rs) < 2:
        return []
    names = []
    for r in rs:
        names += [s for s in r.spec.sources.names if s not in names]
    rows, levels, frames = [], {}, []
    for r in rs:
        reg = _single_region(r.plan)
        g = r.arrays["global"]
        full = np.zeros((g.shape[0], len(names)))
        for k, s in enumerate(r.spec.sources.names):
            full[:, names.index(s)] = g[:, k]
        levels[reg] = full
        frames.append(r.arrays.get("rows"))
        max_r = float(r.tables["diagnostics"]["rhat"].max())
        for k, s in enumerate(names):
            used = s in r.spec.sources.names
            rows.append({"지역": reg, "식이원": s, "n": len(r.ids),
                         "50%": float(np.median(full[:, k])) if used else np.nan,
                         "2.5%": float(np.quantile(full[:, k], 0.025)) if used else np.nan,
                         "97.5%": float(np.quantile(full[:, k], 0.975)) if used else np.nan,
                         "모형 식이원": "예" if used else "아니오(이 지역 모형에 없음)", "R̂ 최대": max_r})
    H = ["<h3 id='m_region_compare'>지역별 기본모형 비교</h3>",
         "<p class='meta'>지역마다 따로 적합한 기본모형(그 지역에 맞는 식이원 구성)의 사후 식단비율입니다. "
         "지역마다 식이원 구성이 다를 수 있으므로 지역 간 차이는 같은 식이원끼리만 비교하세요.</p>"]
    frames = [f for f in frames if f is not None]
    if frames:
        rows_df = pd.concat(frames, ignore_index=True)
        pts = _level_points(rows_df, "region", levels, names, wb)
        fm = F.diet_pie_map(pts, names, "지역별 기본모형 식단 구성 지도")
        if fm is not None:
            H.append(fig_html(figs.add(fm, "region_compare_map", "지역별 기본모형 식단 구성 지도",
                                       "지역마다 따로 적합한 기본모형의 사후 중앙값. 원 크기는 개체 수."), num))
    H.append(fig_html(figs.add(F.interval_plot(levels, names, "지역별 기본모형 식단 기여도"), "region_compare_int",
                               "지역별 기본모형 식단 기여도", "지역 모형에 없는 식이원은 0으로 표시"), num))
    H.append(table_html(pd.DataFrame(rows)))
    return H


def _analysis_html(r, figs, num, toc, wb=None) -> str:
    H = []
    aid = "m_" + _slug(r.plan.name)
    H.append(f"<h3 id='{aid}'>{ESC(r.plan.name)}</h3>")
    if not r.ok:
        H.append(f"<div class='note err'>실행하지 못했습니다: {ESC(r.error)}</div>")
        return "".join(H)
    spec = r.spec
    src = spec.sources.names
    run = r.posterior.fit.run
    parts = [f"소비자 n={len(r.ids)}", "동위원소 " + ", ".join(spec.tracers), "식이원 " + ", ".join(src)]
    for f in spec.factors:
        parts.append(f"{f.name}({'무작위' if f.random else '고정'}효과, {len(f.labels)}수준)")
    if spec.continuous is not None:
        parts.append(f"연속효과: {spec.continuous.name}")
    parts.append(f"오차: {spec.error}")
    parts.append("사전분포 α=" + ("1(무정보)" if np.allclose(spec.alpha, 1) else ", ".join(f"{a:g}" for a in spec.alpha)))
    if r.posterior.fit.sampler == "nuts":
        from .hmc import nuts_settings
        w, k, dmax = nuts_settings(int(run["chainLength"]), int(run["burn"]), int(run["thin"]))
        acc = r.posterior.fit.acceptance
        parts.append(f"NUTS {run['chains']}체인 × (적응 {w:,} + 표본 {k:,})")
        parts.append(f"발산 전이 {r.posterior.fit.divergent}회 · 평균 트리 깊이 {np.mean([a['mean_treedepth'] for a in acc]):.1f}/{dmax}")
    else:
        parts.append(f"MCMC {run['chains']}×{run['chainLength']:,} (번인 {run['burn']:,}, 솎음 {run['thin']})")
    H.append("<p>" + "".join(f"<span class='pill'>{ESC(p)}</span>" for p in parts) + "</p>")
    if r.plan.baseline_for:
        H.append("<p class='meta'>이 모형은 위 공변량 모형과 같은 개체로 LOO 비교를 하기 위해 자동으로 적합한 기본모형입니다.</p>")
    if r.excluded:
        ex = pd.DataFrame(r.excluded, columns=["시료ID", "제외 사유"])
        H.append(f"<details><summary>이 분석에서 제외된 소비자 {len(ex)}명</summary>{table_html(ex)}</details>")
    diag = r.tables["diagnostics"]
    n_bad = int((diag["rhat"] > 1.1).sum())
    gw = diag["geweke_fail_chains"].sum() / max(1, len(diag) * r.posterior.C)
    cls = "ok" if n_bad == 0 and diag["ess"].min() >= 400 else ""
    H.append(f"<div class='note {cls}'>수렴 진단: R̂ 최댓값 {diag['rhat'].max():.3f} (기준 &lt;1.1, 초과 {n_bad}개) · "
             f"ESS 최솟값 {diag['ess'].min():.0f} · Geweke |z|>1.96 비율 {gw:.0%} (우연히 약 5%) · "
             f"LOOic {r.loo['looic']:.1f} (SE {r.loo['se_looic']:.1f}) · 적합 {r.seconds:.0f}초</div>")
    for n in r.notes:
        H.append(f"<div class='note'>{ESC(n)}</div>")

    key = _slug(r.plan.name)
    g = r.arrays["global"]
    gl = r.tables["global"]["수준"].iloc[0]
    H.append("<h4>사전분포와 사후분포 (" + ESC(gl) + ")</h4>")
    H.append(fig_html(figs.add(F.prior_posterior(g, src, spec.alpha, f"{r.plan.name}: 사전·사후분포 ({gl})"),
                               f"{key}_priorpost", "사전분포 대비 사후분포",
                               "회색 점선은 Dirichlet 사전분포의 주변분포, 색 선은 사후분포(세로선: 중앙값), y축은 확률밀도. 밀도 값은 results.xlsx의 사전사후_밀도 시트"), num))
    H.append(fig_html(figs.add(F.pair_plot(g, src, f"{r.plan.name}: 사후 식단비율 쌍 그림"), f"{key}_pairs",
                               "사후 식단비율 쌍 그림(pairs plot)",
                               "강한 음의 상관은 동위원소로 구별이 어려운 식이원 쌍을 뜻합니다", raster=True), num))
    H.append("<h4>식단 기여도 (" + ESC(gl) + ")</h4>" + table_html(r.tables["global"]))
    rows_df = r.arrays.get("rows")
    for fi, f in enumerate(spec.factors):
        lv = r.arrays[f"levels{fi}"]
        fkey = r.plan.factors[fi][0]
        if fkey == "sample_id":
            continue  # individual effects are shown in the individual section
        H.append(f"<h4>{ESC(f.name)}별 식단 기여도</h4>")
        if len(f.labels) <= 30:
            H.append(fig_html(figs.add(F.interval_plot(lv, src, f"{r.plan.name}: {f.name}별 식단 기여도", f.name),
                                       f"{key}_levels{fi}", f"{f.name}별 식단 기여도",
                                       ("다른 요인은 기준수준/평균에서의 값" if len(spec.factors) > 1 else "")), num))
        if fkey in ("region", "site") and rows_df is not None:
            pts = _level_points(rows_df, fkey, lv, src, wb)
            fm = F.diet_pie_map(pts, src, f"{r.plan.name}: {f.name}별 식단 구성 지도")
            if fm is not None:
                H.append(fig_html(figs.add(fm, f"{key}_map{fi}", f"{f.name}별 식단 구성 지도",
                                           "좌표가 없는 지역은 '유적좌표' 시트의 대략적 지역 중심에 표시"), num))
        H.append(table_html(r.tables[f"levels{fi}"]) if len(f.labels) <= 30 else
                 "<details><summary>수준별 표</summary>" + table_html(r.tables[f"levels{fi}"]) + "</details>")
        ct = r.tables.get(f"contrasts{fi}")
        if ct is None:
            H.append(f"<p class='meta'>{ESC(f.name)} 수준이 {len(f.labels)}개라 수준 쌍별 차이표는 만들지 않았습니다.</p>")
            continue
        H.append(f"<h4>{ESC(f.name)} 수준 간 차이</h4>")
        fc = F.contrast_plot(ct, f"{r.plan.name}: {f.name} 수준 간 기여도 차이")
        if fc is not None:
            H.append(fig_html(figs.add(fc, f"{key}_contrast{fi}", f"{f.name} 수준 간 차이",
                                       "파란색: 사후확률 ≥0.95 또는 ≤0.05, 회색: 불확실"), num))
        H.append(table_html(ct))
    if "combos" in r.tables:
        H.append("<h4>요인 조합별 식단 기여도</h4>")
        H.append(fig_html(figs.add(F.interval_plot(r.arrays["combos"], src, f"{r.plan.name}: 조합별 식단 기여도"),
                                   f"{key}_combos", "요인 조합별 식단 기여도"), num))
        H.append(table_html(r.tables["combos"]))
    if spec.continuous is not None:
        grid, curve = r.arrays["curve"]
        is_bp = r.plan.continuous == "cal_bp"
        H.append(f"<h4>{ESC(spec.continuous.name)}에 따른 변화</h4>")
        H.append(fig_html(figs.add(F.continuous_plot(grid, curve, src, spec.continuous.name,
                                                     f"{r.plan.name}: {spec.continuous.name}에 따른 식단 기여도", is_bp,
                                                     spec.continuous.values),
                                   f"{key}_continuous", f"{spec.continuous.name}에 따른 식단 기여도 변화",
                                   "ILR 공간의 선형 효과를 비율로 되돌린 곡선(MixSIAR plot_continuous_var)"), num))
        H.append(table_html(r.tables["cont_at"]))
        H.append(table_html(r.tables["cont_change"]))
    if "combined" in r.tables:
        cnames, comb = r.arrays["combined"]
        H.append("<h4>결합 식이원 (사후 결합)</h4>")
        H.append(fig_html(figs.add(F.interval_plot(comb, cnames, f"{r.plan.name}: 결합 식이원"), f"{key}_combined",
                                   "결합 식이원 기여도"), num))
        H.append(table_html(r.tables["combined"]))
        H.append(table_html(r.tables["combined_prior"]))
    if "chains" in r.tables:
        H.append("<details open><summary>체인별 사후 중앙값 (수렴 실패 진단)</summary>" + table_html(r.tables["chains"]) +
                 "<p class='meta'>체인마다 값이 크게 다르면 사후분포에 봉우리가 여러 개 있다는 뜻입니다. 이때 표의 요약값은 "
                 "봉우리들을 섞은 것이므로 해당 식이원의 개별 비율을 해석하지 마세요.</p></details>")
    if "epsilon" in r.tables:
        H.append("<details><summary>잔차 승수 ε (Stock & Semmens 2016)</summary>" + table_html(r.tables["epsilon"]) +
                 "<p class='meta'>ε≈1이면 과정오차만으로 소비자 분산이 설명됩니다. ε가 매우 크면 식이원 누락·TDF 부적합·개체 이질성을 의심하세요.</p></details>")
    ind = r.arrays["individual"]
    if r.arrays.get("individual_effect"):
        H.append("<h4>개체별 식단 기여도 (개체 무작위효과)</h4>")
        grp_key = next((k for k in ("site", "region") if rows_df is not None and k in rows_df), None)
        groups = rows_df.set_index("sample_id").loc[r.ids, grp_key].astype(str).tolist() if grp_key else None
        H.append(fig_html(figs.add(F.individual_columns(ind, r.ids, src, groups, f"{r.plan.name}: 개체별 사후 중앙값"),
                                   f"{key}_indcols", "개체별 식단 기여도",
                                   "개체마다 한 막대(사후 중앙값). 유적별로 묶었습니다."), num))
        if rows_df is not None and "site" in rows_df:
            med = np.median(ind, axis=0)
            site_lv = {}
            for i, sid in enumerate(r.ids):
                site_lv.setdefault(rows_df.set_index("sample_id").at[sid, "site"], []).append(med[i])
            pts = _level_points(rows_df, "site", {k: np.array(v) for k, v in site_lv.items()}, src, wb, medians=True)
            fm = F.diet_pie_map(pts, src, f"{r.plan.name}: 유적별 평균 개체 식단")
            if fm is not None:
                H.append(fig_html(figs.add(fm, f"{key}_indmap", "유적별 평균 개체 식단 지도",
                                           "각 유적 개체 사후 중앙값의 평균"), num))
        H.append("<details open><summary>개체별 자료와 추정값</summary>" + table_html(r.tables["individual"]) + "</details>")
    H.append("<details><summary>사후예측 점검" + ("" if r.arrays.get("individual_effect") else "과 개체별 기대 식단") +
             "</summary>" + table_html(r.tables["ppc"]) +
             "<p class='meta'>관측값의 95% 사후예측구간 포함률이 0.95보다 크게 낮으면 모형이 자료 분산을 설명하지 못합니다.</p>")
    if not r.arrays.get("individual_effect"):
        H.append(fig_html(figs.add(F.individual_plot(ind, r.ids, src, f"{r.plan.name}: 개체별 기대 식단"),
                                   f"{key}_individual", "개체별 기대 식단",
                                   "개체의 요인·공변량에 따른 모형 기대값(개체 고유의 편차는 포함하지 않음). "
                                   "개체별 추정은 개체 무작위효과 분석을 쓰세요."), num))
        H.append(table_html(r.tables["individual"]))
    H.append("</details>")
    chains = {n: r.posterior.global_p()[:, k].reshape(r.posterior.C, r.posterior.S) for k, n in enumerate(src)}
    H.append("<details><summary>MCMC 진단 표와 추적 그림</summary>")
    H.append(fig_html(figs.add(F.trace_plot({f"p[{k}]": v for k, v in chains.items()}), f"{key}_trace",
                               "전체 식단비율 추적 그림", raster=True), num))
    H.append(table_html(diag, 3) + "</details>")
    return "".join(H)


# ---------------------------------------------------------------------------
# Excel / JSON
# ---------------------------------------------------------------------------


def _sheet_name(name: str, used: set) -> str:
    bad = '[]:*?/\\'
    base = "".join("_" if ch in bad else ch for ch in name)[:28] or "sheet"
    s, i = base, 2
    while s in used:
        s = f"{base[:25]}_{i}"
        i += 1
    used.add(s)
    return s


def write_excel(out, path: str, desc: pd.DataFrame) -> str:
    wb = out.wb
    used = set()
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        rows = [{"요약": re_strip(t)} for t in key_findings(out)]
        pd.DataFrame(rows or [{"요약": "-"}]).to_excel(xw, sheet_name=_sheet_name("요약", used), index=False)
        cols = [c for c in wb.samples.columns if not c.startswith("_")] + ["_role", "_use", "_qc", "_correction"]
        wb.samples[cols].rename(columns={"_role": "역할(판정)", "_use": "분석사용", "_qc": "품질관리", "_correction": "보정"}) \
            .to_excel(xw, sheet_name=_sheet_name("자료_QC", used), index=False)
        desc.to_excel(xw, sheet_name=_sheet_name("기술통계", used), index=False)
        if wb.cal:
            pd.DataFrame([{"시료ID": k, "14C BP": c.age, "오차": c.error, "cal BP 중앙값": c.median, "cal BP 평균": c.mean,
                           "95.4% (BCE/CE)": rc.format_ranges(c.hpd95), "95.4% (cal BP)": rc.format_ranges_bp(c.hpd95),
                           "68.3% (BCE/CE)": rc.format_ranges(c.hpd68), "비고": c.note} for k, c in wb.cal.items()]) \
                .to_excel(xw, sheet_name=_sheet_name("연대보정", used), index=False)
        src = []
        for name, s in wb.sources.items():
            row = {"식이원": name, "유형": s.kind, "n": s.n, "출처": s.origin, "TDF 출처": wb.tdf_origin[name]}
            for t in wb.tracers:
                row.update({f"Mean_{t}": s.mean[t], f"SD_{t}": s.sd[t], f"TDF_Mean_{t}": wb.tdf[name][t][0],
                            f"TDF_SD_{t}": wb.tdf[name][t][1]})
            src.append(row)
        pd.DataFrame(src).to_excel(xw, sheet_name=_sheet_name("식이원_TDF", used), index=False)
        if out.polygon is not None:
            out.polygon.to_excel(xw, sheet_name=_sheet_name("혼합다각형", used), index=False)
        if out.comparisons:
            pd.concat([c["table"].assign(표본=c["subset"], n=c["n"]) for c in out.comparisons]) \
                .to_excel(xw, sheet_name=_sheet_name("모형비교_LOO", used), index=False)
        if out.sensitivity is not None:
            out.sensitivity.to_excel(xw, sheet_name=_sheet_name("TDF민감도", used), index=False)
        for r in out.results:
            if not r.ok:
                continue
            sh = _sheet_name(r.plan.name, used)
            row = 0
            for key, t in r.tables.items():
                label = pd.DataFrame([[f"[{key}]"]])
                label.to_excel(xw, sheet_name=sh, index=False, header=False, startrow=row)
                t.to_excel(xw, sheet_name=sh, index=False, startrow=row + 1)
                row += len(t) + 3
        dens = [F.density_table(r.arrays["global"], r.spec.sources.names, r.spec.alpha,
                                r.tables["global"]["수준"].iloc[0]).assign(분석=r.plan.name)
                for r in out.results if r.ok]
        if dens:
            d = pd.concat(dens, ignore_index=True)
            d[["분석"] + [c for c in d.columns if c != "분석"]].to_excel(
                xw, sheet_name=_sheet_name("사전사후_밀도", used), index=False)
        pd.DataFrame({"방법 서술": [methods_text(out)]}).to_excel(xw, sheet_name=_sheet_name("방법", used), index=False)
    return path


def re_strip(s: str) -> str:
    import re
    return html.unescape(re.sub(r"<[^>]+>", "", s))


def write_json(out, path: str) -> str:
    wb = out.wb
    data = {
        "input": os.path.basename(wb.path), "tracers": wb.tracers, "sources": list(wb.sources),
        "settings": {k: (list(v) if isinstance(v, tuple) else v) for k, v in wb.settings.items()},
        "issues": [{"level": i.level, "sample": i.sample_id, "message": i.message} for i in wb.issues],
        "findings": [re_strip(t) for t in key_findings(out)],
        "methods": methods_text(out),
        "comparisons": [{"subset": c["subset"], "n": c["n"], "table": c["table"].to_dict("records")} for c in out.comparisons],
        "analyses": [],
    }
    for r in out.results:
        a = {"name": r.plan.name, "ok": r.ok, "error": r.error}
        if r.ok:
            d = r.tables["diagnostics"]
            a.update({
                "n": len(r.ids), "factors": [{"name": f.name, "random": f.random, "levels": f.labels} for f in r.spec.factors],
                "continuous": r.spec.continuous.name if r.spec.continuous is not None else None,
                "baseline_for": r.plan.baseline_for, "subset": r.subset_key,
                "looic": r.loo["looic"], "se_looic": r.loo["se_looic"], "max_rhat": float(d["rhat"].max()),
                "min_ess": float(d["ess"].min()), "notes": r.notes,
                "tables": {k: v.to_dict("records") for k, v in r.tables.items()
                           if k not in ("individual", "diagnostics")},
            })
            dt = F.density_table(r.arrays["global"], r.spec.sources.names, r.spec.alpha)
            a["density"] = {"x": [float(x) for x in F.DENS_GRID], "level": r.tables["global"]["수준"].iloc[0],
                            "alpha": [float(x) for x in r.spec.alpha],
                            "prior": {s: [float(f"{v:.5g}") for v in g["사전밀도"]] for s, g in dt.groupby("식이원", sort=False)},
                            "posterior": {s: [float(f"{v:.5g}") for v in g["사후밀도"]] for s, g in dt.groupby("식이원", sort=False)}}
        data["analyses"].append(a)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1, default=lambda o: float(o) if isinstance(o, np.floating) else str(o))
    return path
