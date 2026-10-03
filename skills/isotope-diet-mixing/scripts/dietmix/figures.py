"""Figures (SVG for the HTML report, PNG for papers) built with Matplotlib.

SVG text is kept as text (``svg.fonttype = none``) so Korean labels render with
the reader's browser fonts even where Matplotlib has no CJK font.  PNG output
uses the first installed CJK font; without one, Korean glyphs may be missing
and the report says so.
"""

from __future__ import annotations

import io
import os
import warnings
from typing import Dict, List, Optional

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from scipy import stats  # noqa: E402

# Validated categorical palette (dataviz reference palette, light mode).
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#4a3aa7", "#e34948"]
INK, INK2, MUTED, GRID, AXIS, SURFACE = "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7", "#fcfcfb"
CJK_CANDIDATES = ["Noto Sans KR", "Noto Sans CJK KR", "NanumGothic", "Nanum Gothic", "Malgun Gothic",
                  "AppleGothic", "Apple SD Gothic Neo", "Noto Sans CJK JP", "Source Han Sans KR", "UnDotum"]


def cjk_font() -> Optional[str]:
    def find():
        names = {f.name for f in font_manager.fontManager.ttflist}
        return next((c for c in CJK_CANDIDATES if c in names), None)

    found = find()
    if found is None:  # fonts installed after Matplotlib built its cache
        try:
            font_manager.fontManager = font_manager._load_fontmanager(try_read_cache=False)
            found = find()
        except Exception:  # pragma: no cover
            found = None
    return found


FONT = cjk_font()
warnings.filterwarnings("ignore", message=r"Glyph .* missing from font")


def _style():
    plt.rcParams.update({
        "font.family": [FONT, "DejaVu Sans"] if FONT else ["DejaVu Sans"],
        "font.size": 9,
        "axes.edgecolor": AXIS, "axes.labelcolor": INK2, "axes.titlecolor": INK, "axes.titlesize": 10,
        "axes.titleweight": "bold", "axes.titlelocation": "left",
        "xtick.color": MUTED, "ytick.color": MUTED, "xtick.labelcolor": INK2, "ytick.labelcolor": INK2,
        "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
        "axes.spines.top": False, "axes.spines.right": False,
        "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
        "legend.frameon": False, "legend.fontsize": 8.5, "svg.fonttype": "none",
        "axes.unicode_minus": False,
    })


_style()


def color_map(labels: List[str]) -> Dict[str, str]:
    return {lab: SERIES[i % len(SERIES)] for i, lab in enumerate(labels)}


def iso_label(t: str) -> str:
    return {"d13C": "δ¹³C (‰)", "d15N": "δ¹⁵N (‰)", "d34S": "δ³⁴S (‰)", "d18O": "δ¹⁸O (‰)", "d2H": "δ²H (‰)"}.get(t, t)


def label_sources(ax, pts: Dict[str, tuple], fontsize=9, bold=True):
    """Place source labels away from the source centroid; flip labels of near-coincident sources."""
    xy = np.array(list(pts.values()), float)
    cx, cy = xy.mean(axis=0)
    span = np.ptp(xy, axis=0)
    span[span == 0] = 1.0
    placed = []
    for name, (x, y) in pts.items():
        dx = 1 if x >= cx else -1
        dy = 1 if y >= cy else -1
        for px, py, pdy in placed:
            if abs(px - x) / span[0] < 0.12 and abs(py - y) / span[1] < 0.12 and pdy == dy:
                dy = -dy
        placed.append((x, y, dy))
        ax.annotate(name, (x, y), xytext=(8 * dx, 8 * dy), textcoords="offset points", color=INK,
                    fontsize=fontsize, fontweight="bold" if bold else "normal",
                    ha="left" if dx > 0 else "right", va="bottom" if dy > 0 else "top")
    ax.margins(0.14)


class FigureSet:
    """Collects figures; writes PNGs to a folder and keeps SVG strings for HTML."""

    def __init__(self, out_dir: Optional[str]):
        self.out_dir = out_dir
        self.items: List[dict] = []
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)

    def add(self, fig, key: str, title: str, caption: str = "", raster: bool = False) -> dict:
        if raster:  # dense plots (traces) are embedded as PNG to keep the HTML small
            import base64
            b = io.BytesIO()
            fig.savefig(b, format="png", dpi=80, bbox_inches="tight")
            svg = f"<img alt='{title}' src='data:image/png;base64,{base64.b64encode(b.getvalue()).decode()}'>"
        else:
            buf = io.StringIO()
            fig.savefig(buf, format="svg", bbox_inches="tight")
            svg = buf.getvalue()
            svg = svg[svg.index("<svg"):]
        png = None
        if self.out_dir:
            png = os.path.join(self.out_dir, f"{key}.png")
            fig.savefig(png, dpi=300, bbox_inches="tight")
        plt.close(fig)
        item = {"key": key, "title": title, "caption": caption, "svg": svg, "png": png}
        self.items.append(item)
        return item


# ---------------------------------------------------------------------------
# Data figures
# ---------------------------------------------------------------------------


def isospace(wb, consumers, color_by: Optional[str] = None, title="동위원소 공간(TDF 보정 식이원)"):
    tr = wb.tracers
    pairs = [(0, 1)] if len(tr) == 2 else ([(0, 1), (0, 2), (1, 2)] if len(tr) >= 3 else [])
    if not pairs:  # one tracer: strip plot
        fig, ax = plt.subplots(figsize=(7, 3.2))
        t = tr[0]
        for k, (name, s) in enumerate(wb.sources.items()):
            m = s.mean[t] + wb.tdf[name][t][0]
            sd = np.hypot(s.sd[t], wb.tdf[name][t][1])
            ax.errorbar(m, -1 - k * 0.4, xerr=sd, fmt="s", color=INK2, ms=6, capsize=0, lw=1.5)
            ax.annotate(name, (m, -1 - k * 0.4), xytext=(6, 4), textcoords="offset points", color=INK, fontsize=8.5)
        y = np.random.default_rng(0).uniform(-0.3, 0.3, len(consumers))
        ax.scatter(consumers[t], y, s=28, color=SERIES[0], edgecolor=SURFACE, linewidth=1.2, zorder=3)
        ax.set_yticks([])
        ax.set_xlabel(iso_label(t))
        ax.set_title(title)
        return fig
    fig, axes = plt.subplots(1, len(pairs), figsize=(6.4 * len(pairs), 5.2), squeeze=False)
    groups = None
    if color_by and color_by in consumers and consumers[color_by].astype(str).str.strip().ne("").any():
        vals = consumers[color_by].astype(str).str.strip().replace("", "(미기재)")
        groups = sorted(vals.unique().tolist())[:8]
        cmap = color_map(groups)
    for ax, (a, b) in zip(axes[0], pairs):
        ta, tb = tr[a], tr[b]
        pts = {}
        for name, s in wb.sources.items():
            mx = s.mean[ta] + wb.tdf[name][ta][0]
            my = s.mean[tb] + wb.tdf[name][tb][0]
            sx = np.hypot(s.sd[ta], wb.tdf[name][ta][1])
            sy = np.hypot(s.sd[tb], wb.tdf[name][tb][1])
            ax.errorbar(mx, my, xerr=sx, yerr=sy, fmt="s", color=INK2, ms=7, lw=1.5, capsize=0, zorder=2)
            pts[name] = (mx, my)
        label_sources(ax, pts)
        if groups:
            vals = consumers[color_by].astype(str).str.strip().replace("", "(미기재)")
            for g in groups:
                m = vals == g
                ax.scatter(consumers.loc[m, ta], consumers.loc[m, tb], s=34, color=cmap[g], edgecolor=SURFACE,
                           linewidth=1.2, zorder=3, label=f"{g} (n={int(m.sum())})")
            ax.legend(title=wb.label(color_by), loc="best")
        else:
            ax.scatter(consumers[ta], consumers[tb], s=34, color=SERIES[0], edgecolor=SURFACE, linewidth=1.2,
                       zorder=3, label=f"소비자 (n={len(consumers)})")
            ax.legend(loc="best")
        ax.set_xlabel(iso_label(ta))
        ax.set_ylabel(iso_label(tb))
    axes[0][0].set_title(title)
    fig.text(0.01, -0.02, "사각형: 식이원 평균+TDF, 오차막대: ±1 SD (√(SD²식이원+SD²TDF)). MixSIAR plot_data와 같은 표현.",
             color=MUTED, fontsize=8)
    return fig


def calibrated_dates(cal: dict, max_n: int = 40):
    from .radiocarbon import bp_to_calendar
    items = sorted(cal.values(), key=lambda c: -c.median)[:max_n]
    if not items:
        return None
    h = max(2.5, 0.28 * len(items) + 1.0)
    fig, ax = plt.subplots(figsize=(7.2, h))
    for i, c in enumerate(items):
        y = len(items) - i
        step = max(1, len(c.grid) // 70)  # thin the 1-year grid for compact SVG
        gx = c.grid[::step]
        p = c.prob[::step] / c.prob.max() * 0.8
        ax.fill_between(gx, y, y + p, color=SERIES[0], alpha=0.25, linewidth=0)
        ax.plot(gx, y + p, color=SERIES[0], lw=1)
        for a, b in c.hpd95:
            ax.plot([a, b], [y - 0.08, y - 0.08], color=INK2, lw=2, solid_capstyle="butt")
        ax.text(1.0, y + 0.1, f"{c.sample_id}  {c.age:.0f}±{c.error:.0f}", transform=ax.get_yaxis_transform(),
                fontsize=7.5, color=INK2, ha="left", va="bottom")
    ax.set_yticks([])
    ax.invert_xaxis()
    ticks = ax.get_xticks()
    ax.set_xticks(ticks)
    ax.set_xticklabels([bp_to_calendar(t).replace("BCE ", "BCE\n").replace("CE ", "CE\n") for t in ticks], fontsize=7.5)
    lo = min(c.grid[0] for c in items)
    hi = max(c.grid[-1] for c in items)
    ax.set_xlim(hi + 20, lo - 20)
    ax.set_title("방사성탄소연대 보정 확률분포 (IntCal20)")
    ax.set_xlabel("보정연대 (막대: 95.4% 최고밀도구간)")
    ax.grid(axis="y", visible=False)
    return fig


def mixing_polygon_fig(wb, consumers, poly):
    tr = wb.tracers
    if len(tr) < 2 or poly is None:
        return None
    fig, ax = plt.subplots(figsize=(6.4, 5.0))
    ta, tb = tr[0], tr[1]
    pts = {}
    for name, s in wb.sources.items():
        mx = s.mean[ta] + wb.tdf[name][ta][0]
        my = s.mean[tb] + wb.tdf[name][tb][0]
        ax.scatter([mx], [my], marker="s", s=50, color=INK2, zorder=2)
        pts[name] = (mx, my)
    label_sources(ax, pts)
    pr = poly.set_index("시료ID")["다각형 내부 비율"]
    c = consumers.set_index("sample_id")
    common = [i for i in c.index if i in pr.index]
    val = pr.loc[common].to_numpy()
    sc = ax.scatter(c.loc[common, ta], c.loc[common, tb], c=val, cmap="Blues", vmin=0, vmax=1, s=36,
                    edgecolor=INK2, linewidth=0.6, zorder=3)
    cb = fig.colorbar(sc, ax=ax, shrink=0.8)
    cb.set_label("혼합다각형 안에 든 비율")
    bad = val < 0.05
    if bad.any():
        for sid, x, y in zip(np.array(common)[bad], c.loc[common, ta][bad], c.loc[common, tb][bad]):
            ax.annotate(sid, (x, y), xytext=(4, -10), textcoords="offset points", fontsize=7.5, color=INK)
    ax.set_xlabel(iso_label(ta))
    ax.set_ylabel(iso_label(tb))
    ax.set_title("혼합다각형 모의실험 (Smith et al. 2013)")
    return fig


# ---------------------------------------------------------------------------
# Posterior figures
# ---------------------------------------------------------------------------


def _kde(x, grid):
    x = x[np.isfinite(x)]
    if np.ptp(x) == 0:
        return np.zeros_like(grid)
    k = stats.gaussian_kde(x, bw_method="scott")
    # Reflect at 0 and 1 so densities are not biased at the simplex edges.
    return k(grid) + k(-grid) + k(2 - grid)


def posterior_density(p: np.ndarray, sources: List[str], alpha: np.ndarray, title: str):
    grid = np.linspace(0, 1, 301)
    cm = color_map(sources)
    fig, ax = plt.subplots(figsize=(7.2, 3.8))
    a0 = float(np.sum(alpha))
    for k, s in enumerate(sources):
        d = _kde(p[:, k], grid)
        ax.plot(grid, d, color=cm[s], lw=2, label=s)
        ax.fill_between(grid, 0, d, color=cm[s], alpha=0.10, linewidth=0)
    prior = stats.beta(alpha[0], a0 - alpha[0]).pdf(grid[1:-1]) if np.allclose(alpha, alpha[0]) else None
    if prior is not None:
        ax.plot(grid[1:-1], prior, color=MUTED, lw=1.2, ls=(0, (4, 3)), label=f"사전분포 (α={alpha[0]:g})")
    ax.set_xlim(0, 1)
    ax.set_ylim(bottom=0)
    ax.set_xlabel("식단 기여도 (비율)")
    ax.set_ylabel("사후 밀도")
    ax.set_title(title)
    ax.legend(ncol=min(5, len(sources) + 1), loc="upper right")
    return fig


def interval_plot(named: Dict[str, np.ndarray], sources: List[str], title: str, level_name: str = "수준"):
    """Median dot, 50% thick bar, 95% thin bar; sources as panels, levels as rows."""
    labels = list(named)
    cm = color_map(labels)
    K = len(sources)
    fig, axes = plt.subplots(1, K, figsize=(min(2.3 * K + 1.2, 13), 0.45 * len(labels) + 1.6), sharey=True,
                             squeeze=False)
    for k, (ax, s) in enumerate(zip(axes[0], sources)):
        for i, lab in enumerate(labels):
            x = named[lab][:, k]
            q = np.quantile(x, [0.025, 0.25, 0.5, 0.75, 0.975])
            y = len(labels) - 1 - i
            ax.plot([q[0], q[4]], [y, y], color=cm[lab], lw=1.2, solid_capstyle="round")
            ax.plot([q[1], q[3]], [y, y], color=cm[lab], lw=5, solid_capstyle="round")
            ax.scatter([q[2]], [y], s=34, color=cm[lab], edgecolor=SURFACE, linewidth=1.6, zorder=3)
        ax.set_xlim(0, 1)
        ax.set_xticks([0, 0.5, 1])
        ax.set_title(s, fontsize=9.5)
        ax.grid(axis="y", visible=False)
    axes[0][0].set_yticks(range(len(labels)))
    axes[0][0].set_yticklabels(labels[::-1])
    fig.suptitle(title, x=0.01, ha="left", fontsize=10, fontweight="bold", color=INK)
    fig.supxlabel("식단 기여도 (점: 중앙값, 굵은 막대: 50%, 가는 막대: 95% 신용구간)", fontsize=8.5, color=INK2)
    fig.tight_layout()
    return fig


def contrast_plot(table, title: str):
    """Forest plot of A−B differences with the zero line."""
    if table is None or table.empty:
        return None
    rows = table.copy()
    rows["label"] = rows["수준 A"].astype(str) + " − " + rows["수준 B"].astype(str) + " · " + rows["식이원"].astype(str)
    n = len(rows)
    fig, ax = plt.subplots(figsize=(7.2, 0.32 * n + 1.3))
    y = np.arange(n)[::-1]
    for yi, (_, r) in zip(y, rows.iterrows()):
        strong = r["P(A>B)"] >= 0.95 or r["P(A>B)"] <= 0.05
        col = SERIES[0] if strong else MUTED
        ax.plot([r["95% 하한"], r["95% 상한"]], [yi, yi], color=col, lw=1.6, solid_capstyle="round")
        ax.scatter([r["차이(A−B) 중앙값"]], [yi], s=30, color=col, edgecolor=SURFACE, linewidth=1.4, zorder=3)
        ax.text(1.01, yi, f"P(A>B)={r['P(A>B)']:.2f}", transform=ax.get_yaxis_transform(), fontsize=7.5,
                color=INK2, va="center")
    ax.axvline(0, color=INK2, lw=1)
    ax.set_yticks(y)
    ax.set_yticklabels(rows["label"], fontsize=8)
    ax.set_xlabel("기여도 차이 (A − B), 95% 신용구간")
    ax.set_title(title)
    ax.grid(axis="y", visible=False)
    lim = max(abs(rows["95% 하한"].min()), abs(rows["95% 상한"].max()), 0.1)
    ax.set_xlim(-lim * 1.05, lim * 1.05)
    return fig


def continuous_plot(grid, curve, sources, xlabel, title, is_calbp=False, observed=None):
    from .radiocarbon import bp_to_calendar
    K = len(sources)
    cm = color_map(sources)
    cols = min(K, 4)
    rows = int(np.ceil(K / cols))
    fig, axes = plt.subplots(rows, cols, figsize=(2.9 * cols + 0.6, 2.6 * rows + 0.8), sharey=True, squeeze=False)
    for k, s in enumerate(sources):
        ax = axes[k // cols][k % cols]
        q = np.quantile(curve[:, :, k], [0.025, 0.5, 0.975], axis=0)
        ax.fill_between(grid, q[0], q[2], color=cm[s], alpha=0.15, linewidth=0)
        ax.plot(grid, q[1], color=cm[s], lw=2)
        if observed is not None:
            ax.plot(observed, np.full(len(observed), -0.02), "|", color=MUTED, ms=5)
        ax.set_title(s, fontsize=9.5)
        ax.set_ylim(-0.04, 1)
        if is_calbp:
            ax.invert_xaxis()
            t = ax.get_xticks()
            ax.set_xticks(t)
            ax.set_xticklabels([bp_to_calendar(v).replace(" ", "\n") for v in t], fontsize=7)
            ax.set_xlim(grid.max(), grid.min())
    for k in range(K, rows * cols):
        axes[k // cols][k % cols].set_visible(False)
    fig.suptitle(title, x=0.01, ha="left", fontsize=10, fontweight="bold", color=INK)
    fig.supxlabel(xlabel + " (선: 사후 중앙값, 음영: 95% 신용구간, 눈금: 관측값)", fontsize=8.5, color=INK2)
    fig.supylabel("식단 기여도", fontsize=8.5, color=INK2)
    fig.tight_layout()
    return fig


def trace_plot(chains: Dict[str, np.ndarray], title="MCMC 추적 그림"):
    names = list(chains)[:6]
    fig, axes = plt.subplots(len(names), 1, figsize=(7.2, 1.1 * len(names) + 0.6), sharex=True, squeeze=False)
    for ax, n in zip(axes[:, 0], names):
        ch = chains[n]
        ch = ch[:, :: max(1, ch.shape[1] // 200)]
        for c in range(ch.shape[0]):
            ax.plot(ch[c], lw=0.6, color=SERIES[c % len(SERIES)], alpha=0.8)
        ax.set_ylabel(n, rotation=0, ha="right", va="center", fontsize=7.5)
        ax.grid(axis="x", visible=False)
    axes[0, 0].set_title(title)
    axes[-1, 0].set_xlabel("저장된 반복 (체인별 색)")
    fig.tight_layout()
    return fig


def individual_plot(ind: np.ndarray, ids: List[str], sources: List[str], title: str, max_n: int = 60):
    """Stacked bars of each consumer's posterior median diet (renormalised)."""
    med = np.median(ind, axis=0)
    med = med / med.sum(axis=1, keepdims=True)
    order = np.argsort(-med[:, 0])[:max_n]
    cm = color_map(sources)
    fig, ax = plt.subplots(figsize=(7.2, 0.18 * len(order) + 1.4))
    left = np.zeros(len(order))
    y = np.arange(len(order))[::-1]
    for k, s in enumerate(sources):
        ax.barh(y, med[order, k], left=left, color=cm[s], height=0.72, edgecolor=SURFACE, linewidth=1, label=s)
        left += med[order, k]
    ax.set_yticks(y)
    ax.set_yticklabels([ids[i] for i in order], fontsize=6.5)
    ax.set_xlim(0, 1)
    ax.set_xlabel("개체별 기대 식단 구성 (사후 중앙값, 합=1로 재척도)")
    ax.set_title(title)
    ax.legend(ncol=min(len(sources), 5), loc="lower center", bbox_to_anchor=(0.5, 1.0 + 0.6 / (0.18 * len(order) + 1.4)))
    ax.grid(axis="y", visible=False)
    return fig


# ---------------------------------------------------------------------------
# Prior / posterior, pair plot, individuals, maps (0.3.0)
# ---------------------------------------------------------------------------


DENS_GRID = 0.002 + 0.996 * np.arange(121) / 120


def density_table(p: np.ndarray, sources: List[str], alpha: np.ndarray, level: str = "",
                  grid: np.ndarray = DENS_GRID) -> pd.DataFrame:
    """Values behind prior_posterior: Dirichlet-marginal Beta prior pdf and reflected-KDE posterior density."""
    a0 = float(np.sum(alpha))
    rows = []
    for k, s in enumerate(sources):
        prior = stats.beta(alpha[k], a0 - alpha[k]).pdf(grid)
        post = _kde(p[:, k], grid)
        rows.append(pd.DataFrame({"수준": level, "식이원": s, "기여도 x": np.round(grid, 4),
                                  "사전밀도": prior, "사후밀도": post}))
    return pd.concat(rows, ignore_index=True)


def prior_posterior(p: np.ndarray, sources: List[str], alpha: np.ndarray, title: str):
    """Small multiples: Dirichlet prior marginal (grey) vs posterior density per source."""
    K = len(sources)
    cols = min(K, 3)
    rows = int(np.ceil(K / cols))
    fig, axes = plt.subplots(rows, cols, figsize=(3.1 * cols + 0.4, 2.3 * rows + 0.7), squeeze=False)
    grid = np.linspace(0.0005, 0.9995, 400)
    a0 = float(np.sum(alpha))
    cm = color_map(sources)
    for k, s in enumerate(sources):
        ax = axes[k // cols][k % cols]
        prior = stats.beta(alpha[k], a0 - alpha[k]).pdf(grid)
        ax.fill_between(grid, 0, prior, color=MUTED, alpha=0.18, linewidth=0, label="사전분포")
        ax.plot(grid, prior, color=MUTED, lw=1, ls=(0, (4, 3)))
        post = _kde(p[:, k], grid)
        ax.fill_between(grid, 0, post, color=cm[s], alpha=0.15, linewidth=0)
        ax.plot(grid, post, color=cm[s], lw=2, label="사후분포")
        ax.axvline(float(np.median(p[:, k])), color=cm[s], lw=1)
        ax.set_title(f"{s}  (중앙값 {np.median(p[:, k]):.2f})", fontsize=9.5)
        ax.set_xlim(0, 1)
        ax.set_ylim(bottom=0, top=max(post.max(), min(prior.max(), post.max() * 3)) * 1.08)
        ax.tick_params(axis="y", labelsize=8)
        ax.grid(axis="y", visible=False)
        if k % cols == 0:
            ax.set_ylabel("확률밀도", fontsize=8.5)
    for k in range(K, rows * cols):
        axes[k // cols][k % cols].set_visible(False)
    axes[0][0].legend(loc="upper right", fontsize=8)
    fig.suptitle(title, x=0.01, ha="left", fontsize=10, fontweight="bold", color=INK)
    fig.supxlabel(f"식단 기여도 · 회색 점선: Dirichlet 사전분포(α={', '.join(f'{a:g}' for a in alpha)})의 주변분포",
                  fontsize=8.5, color=INK2)
    fig.tight_layout()
    return fig


def pair_plot(p: np.ndarray, sources: List[str], title: str, max_points: int = 600):
    """MixSIAR-style pairs plot: densities on the diagonal, draws below, correlations above."""
    K = len(sources)
    cm = color_map(sources)
    idx = np.random.default_rng(0).choice(len(p), size=min(max_points, len(p)), replace=False)
    fig, axes = plt.subplots(K, K, figsize=(1.55 * K + 0.8, 1.55 * K + 0.8))
    grid = np.linspace(0, 1, 200)
    for i in range(K):
        for j in range(K):
            ax = axes[i][j]
            ax.set_xticks([])
            ax.set_yticks([])
            ax.grid(False)
            for sp in ax.spines.values():
                sp.set_visible(True)
                sp.set_color(GRID)
            if i == j:
                d = _kde(p[:, i], grid)
                ax.fill_between(grid, 0, d, color=cm[sources[i]], alpha=0.25, linewidth=0)
                ax.plot(grid, d, color=cm[sources[i]], lw=1.5)
                ax.set_xlim(0, 1)
            elif i > j:
                ax.scatter(p[idx, j], p[idx, i], s=3, color=INK2, alpha=0.35, linewidths=0)
                ax.set_xlim(0, 1)
                ax.set_ylim(0, 1)
            else:
                r = float(np.corrcoef(p[:, j], p[:, i])[0, 1])
                ax.text(0.5, 0.5, f"{r:+.2f}", ha="center", va="center", fontsize=8 + 6 * abs(r),
                        color=INK if abs(r) >= 0.5 else INK2, transform=ax.transAxes)
            if i == K - 1:
                ax.set_xlabel(sources[j], fontsize=8)
            if j == 0:
                ax.set_ylabel(sources[i], fontsize=8)
    fig.suptitle(title + " (아래: 사후 표본, 위: 상관계수)", x=0.01, ha="left", fontsize=10, fontweight="bold", color=INK)
    fig.tight_layout()
    return fig


def individual_columns(ind: np.ndarray, ids: List[str], sources: List[str], groups: Optional[List[str]], title: str):
    """Vertical stacked bars for many individuals, grouped (e.g. by site) and sorted within groups."""
    med = np.median(ind, axis=0)
    med = med / med.sum(axis=1, keepdims=True)
    n = len(ids)
    groups = groups or [""] * n
    order = sorted(range(n), key=lambda i: (str(groups[i]), -med[i, 0]))
    cm = color_map(sources)
    fig, ax = plt.subplots(figsize=(min(16, max(7.2, 0.035 * n + 2)), 3.8))
    x = np.arange(n)
    bottom = np.zeros(n)
    for k, s in enumerate(sources):
        vals = med[order, k]
        ax.bar(x, vals, bottom=bottom, width=1.0, color=cm[s], linewidth=0, label=s)
        bottom += vals
    prev = None
    for pos, i in enumerate(order):
        if groups[i] != prev and pos > 0:
            ax.axvline(pos - 0.5, color=SURFACE, lw=1.2)
        prev = groups[i]
    if any(groups):
        starts = {}
        for pos, i in enumerate(order):
            starts.setdefault(groups[i], []).append(pos)
        for g, poss in starts.items():
            if len(poss) >= max(3, n // 60):
                ax.text(np.mean(poss), 1.01, str(g), rotation=60, fontsize=6.5, color=INK2, ha="left", va="bottom")
    ax.set_xlim(-0.5, n - 0.5)
    ax.set_ylim(0, 1)
    ax.set_xticks([])
    ax.set_ylabel("사후 중앙값(합=1)")
    ax.set_xlabel(f"개체 {n}명 (구간별로 묶고 첫 식이원 비율 순)")
    ax.legend(ncol=min(len(sources), 6), loc="upper center", bbox_to_anchor=(0.5, -0.12), fontsize=8)
    ax.set_title(title, pad=38 if any(groups) else 6)
    ax.grid(axis="x", visible=False)
    return fig


_BASEMAP = None


def basemap():
    global _BASEMAP
    if _BASEMAP is None:
        import json
        with open(os.path.join(os.path.dirname(__file__), "data", "basemap_neasia.json"), encoding="utf-8") as fh:
            _BASEMAP = json.load(fh)
    return _BASEMAP


def _map_axes(lats, lons, figsize=(7.4, 6.0)):
    lat0 = float(np.mean(lats)) if len(lats) else 42.0
    k = np.cos(np.radians(lat0))
    fig, ax = plt.subplots(figsize=figsize)
    for c in basemap()["countries"]:
        for ring in c["rings"]:
            xy = np.array(ring)
            ax.fill(xy[:, 0] * k, xy[:, 1], color="#ecebe6", ec="#c4c1b7", lw=0.6, zorder=0)
    ax.set_facecolor("#f4f7fa")
    ax.grid(False)
    return fig, ax, k


def _finish_map(ax, k, lats, lons, pad):
    ax.set_xlim((min(lons) - pad) * k, (max(lons) + pad) * k)
    ax.set_ylim(min(lats) - pad, max(lats) + pad)
    ax.set_aspect("equal")
    ax.set_axis_on()
    xt = [v for v in range(int(min(lons) - pad), int(max(lons) + pad) + 1) if v % 5 == 0]
    yt = [v for v in range(int(min(lats) - pad), int(max(lats) + pad) + 1) if v % 5 == 0]
    ax.set_xticks([v * k for v in xt])
    ax.set_xticklabels([f"{v}°E" for v in xt], fontsize=7.5)
    ax.set_yticks(yt)
    ax.set_yticklabels([f"{v}°N" for v in yt], fontsize=7.5)


def isotope_map(points: List[dict], tracer: str, title: str):
    """points: dicts with name, lat, lon, n, value (mean isotope)."""
    pts = [p for p in points if np.isfinite(p["lat"]) and np.isfinite(p["lon"])]
    if not pts:
        return None
    fig, ax, k = _map_axes([p["lat"] for p in pts], [p["lon"] for p in pts])
    vals = np.array([p["value"] for p in pts])
    sizes = np.array([p["n"] for p in pts])
    sc = ax.scatter([p["lon"] * k for p in pts], [p["lat"] for p in pts], c=vals, cmap="Blues", s=20 + 12 * np.sqrt(sizes),
                    edgecolor=INK2, linewidth=0.6, zorder=3)
    _finish_map(ax, k, [p["lat"] for p in pts], [p["lon"] for p in pts], 2.0)
    cb = fig.colorbar(sc, ax=ax, shrink=0.7)
    cb.set_label(f"평균 {iso_label(tracer)}")
    for p in pts:
        if p.get("approx"):
            ax.annotate(p["name"] + "(대략)", (p["lon"] * k, p["lat"]), xytext=(5, 4), textcoords="offset points", fontsize=7)
    ax.set_title(title)
    fig.text(0.01, 0.01, "원 크기: 시료 수 · 바탕지도: Natural Earth", fontsize=7.5, color=MUTED)
    return fig


def diet_pie_map(points: List[dict], sources: List[str], title: str):
    """points: dicts with name, lat, lon, n, props (K,). Pies drawn at projected coordinates."""
    pts = [p for p in points if np.isfinite(p["lat"]) and np.isfinite(p["lon"])]
    if not pts:
        return None
    fig, ax, k = _map_axes([p["lat"] for p in pts], [p["lon"] for p in pts])
    cm = color_map(sources)
    lats = [p["lat"] for p in pts]
    lons = [p["lon"] for p in pts]
    span = (max(lons) - min(lons) + 6) * k
    nmax = max(p["n"] for p in pts)
    for p in sorted(pts, key=lambda q: -q["n"]):
        r = span * (0.012 + 0.03 * np.sqrt(p["n"] / nmax))
        props = np.clip(np.asarray(p["props"], float), 0, None)
        props = props / props.sum() if props.sum() > 0 else props
        ax.pie(props, colors=[cm[s] for s in sources], center=(p["lon"] * k, p["lat"]), radius=r, frame=True,
               wedgeprops={"linewidth": 0.6, "edgecolor": SURFACE})
        if len(pts) <= 12 or p["n"] >= nmax * 0.3:
            ax.annotate(p["name"] + (" (대략)" if p.get("approx") else ""), (p["lon"] * k, p["lat"] - r * 1.1),
                        ha="center", va="top", fontsize=7.5, color=INK)
    from matplotlib.patches import Patch
    ax.legend(handles=[Patch(color=cm[s], label=s) for s in sources], loc="lower left", fontsize=7.5, framealpha=0.85)
    _finish_map(ax, k, lats, lons, 3.0)
    ax.set_title(title)
    fig.text(0.01, 0.01, "원 크기: 개체 수 · 조각: 사후 중앙값(합=1) · 바탕지도: Natural Earth", fontsize=7.5, color=MUTED)
    return fig
