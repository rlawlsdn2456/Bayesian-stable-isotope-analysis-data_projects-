"""Scatter of dietmix vs MixSIAR posterior means (validation/results/all_estimates.csv)."""
import os, sys
import numpy as np, pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
HERE = os.path.dirname(os.path.abspath(__file__))
for f in ("Noto Sans CJK KR", "Noto Sans KR", "NanumGothic", "Malgun Gothic", "AppleGothic"):
    if any(f == x.name for x in font_manager.fontManager.ttflist):
        plt.rcParams["font.family"] = f; break
plt.rcParams["axes.unicode_minus"] = False
L = pd.read_csv(os.path.join(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "results"), "all_estimates.csv"))
# Converged runs only: lake and geese mix slowly in both programs and are shown at the long run length.
CASES = ["primorye_A", "killerwhale", "palmyra", "lake_long", "geese_long"]
COL = {"primorye_A": "#2a78d6", "killerwhale": "#eb6834", "palmyra": "#1baf7a", "lake": "#7a4fa3", "lake_long": "#4b2c6b", "geese": "#c9a400", "geese_long": "#8a6d00"}
PANELS = [("MixSIAR(seed 2)", "MixSIAR re-run (seed 2)"), ("dietmix Python", "dietmix Python engine"), ("dietmix 브라우저(JS)", "dietmix browser (JS) engine")]
fig, axes = plt.subplots(1, 3, figsize=(13.5, 4.9), sharex=True, sharey=True)
for ax, (key, title) in zip(axes, PANELS):
    d = L[(L["비교"] == key) & L["사례"].isin(CASES)]
    ax.plot([0, 1], [0, 1], color="#8a8984", lw=1, ls=(0, (4, 3)), zorder=0)
    for c in CASES:
        s = d[d["사례"] == c]
        if s.empty: continue
        ax.scatter(s["R_중심"], s["X_중심"], s=16, color=COL[c], alpha=0.85, label=c, linewidths=0)
    diff = (d["X_중심"] - d["R_중심"]).abs() * 100
    ax.set_title(f"{title}\nmean |diff| {diff.mean():.2f} pp, max {diff.max():.2f} pp (n={len(d)})", fontsize=10, loc="left")
    ax.set_xlim(-0.02, 1.02); ax.set_ylim(-0.02, 1.02); ax.set_aspect("equal")
    ax.set_xlabel("R MixSIAR 3.1.12 (seed 1), posterior mean"); ax.grid(color="#e6e5e0", lw=0.7)
    for sp in ("top", "right"): ax.spines[sp].set_visible(False)
axes[0].set_ylabel("posterior mean, compared run")
axes[0].legend(fontsize=8, frameon=False, loc="upper left")
fig.suptitle("Diet proportions: dietmix vs R MixSIAR on identical inputs (posterior means; normal run length, lake and geese at long)", x=0.01, ha="left", fontsize=11, fontweight="bold")
fig.tight_layout(rect=(0, 0, 1, 0.93))
out = os.path.join(HERE, "results", "dietmix_vs_mixsiar.png"); fig.savefig(out, dpi=160); print(out)
