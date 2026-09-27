"""Radiocarbon calibration (IntCal20 / Marine20) for use as model covariates.

Calibration follows the standard probability method: for every calendar year t
on a 1-year grid, L(t) = N(age | mu(t), sqrt(err^2 + sigma(t)^2)).  Mixed
terrestrial-marine calibration uses the linear curve mixture of OxCal's
Mix_Curves with a user-supplied marine fraction and Delta-R.  A freshwater
reservoir offset (14C years) can be scaled by a freshwater fraction and
subtracted before calibration.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from functools import lru_cache
from typing import List, Optional, Tuple

import numpy as np

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")


@lru_cache(maxsize=4)
def load_curve(name: str = "intcal20"):
    path = os.path.join(DATA_DIR, f"{name}.14c")
    rows = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("#") or not line.strip():
                continue
            parts = line.split(",")
            rows.append((float(parts[0]), float(parts[1]), float(parts[2])))
    arr = np.array(rows)
    arr = arr[np.argsort(arr[:, 0])]
    grid = np.arange(arr[0, 0], arr[-1, 0] + 1)
    mu = np.interp(grid, arr[:, 0], arr[:, 1])
    sig = np.interp(grid, arr[:, 0], arr[:, 2])
    return grid, mu, sig


@dataclass
class CalDate:
    sample_id: str
    age: float
    error: float
    grid: np.ndarray  # cal BP
    prob: np.ndarray
    median: float
    mean: float
    hpd68: List[Tuple[float, float]]
    hpd95: List[Tuple[float, float]]
    note: str = ""

    def prob_between(self, older_bp: float, younger_bp: float) -> float:
        lo, hi = min(older_bp, younger_bp), max(older_bp, younger_bp)
        m = (self.grid >= lo) & (self.grid <= hi)
        return float(self.prob[m].sum())


def _hpd(grid, prob, level):
    order = np.argsort(prob)[::-1]
    cum = np.cumsum(prob[order])
    n = int(np.searchsorted(cum, level)) + 1
    sel = np.zeros(len(prob), bool)
    sel[order[:n]] = True
    ranges = []
    start = None
    for i, s in enumerate(sel):
        if s and start is None:
            start = i
        if (not s or i == len(sel) - 1) and start is not None:
            end = i if s else i - 1
            ranges.append((float(grid[end]), float(grid[start])))
            start = None
    # Return as (older BP, younger BP) sorted from oldest.
    out = sorted(((max(a, b), min(a, b)) for a, b in ranges), key=lambda r: -r[0])
    merged = []
    for rng in out:  # join ranges separated by a gap of a few years
        if merged and merged[-1][1] - rng[0] <= 5:
            merged[-1] = (merged[-1][0], rng[1])
        else:
            merged.append(rng)
    return merged


def calibrate(age: float, error: float, sample_id: str = "", curve: str = "intcal20",
              marine_fraction: float = 0.0, delta_r: float = 0.0, delta_r_err: float = 0.0,
              fw_fraction: float = 0.0, fw_offset: float = 0.0, fw_offset_err: float = 0.0) -> CalDate:
    """Calibrate a conventional 14C age (BP +/- 1 sigma)."""
    note = []
    age_c, err_c = float(age), float(error)
    if fw_fraction and fw_offset:
        age_c -= fw_fraction * fw_offset
        err_c = math.sqrt(err_c ** 2 + (fw_fraction * fw_offset_err) ** 2)
        note.append(f"freshwater offset {fw_fraction:.2f} x {fw_offset:g} 14C yr subtracted")
    grid, mu, sig = load_curve(curve)
    if marine_fraction and marine_fraction > 0:
        mg, mmu, msig = load_curve("marine20")
        lo, hi = max(grid[0], mg[0]), min(grid[-1], mg[-1])
        a = (grid >= lo) & (grid <= hi)
        b = (mg >= lo) & (mg <= hi)
        grid, mu, sig = grid[a], mu[a], sig[a]
        f = float(marine_fraction)
        mu = (1 - f) * mu + f * (mmu[b] + delta_r)
        sig = np.sqrt(((1 - f) * sig) ** 2 + (f * msig[b]) ** 2 + (f * delta_r_err) ** 2)
        note.append(f"mixed curve: {f * 100:.0f}% Marine20 (Delta-R {delta_r:g}+/-{delta_r_err:g})")
    s2 = err_c ** 2 + sig ** 2
    ll = -0.5 * (age_c - mu) ** 2 / s2 - 0.5 * np.log(s2)
    prob = np.exp(ll - ll.max())
    total = prob.sum()
    if not np.isfinite(total) or total <= 0:
        raise ValueError(f"{sample_id}: 14C age {age}+/-{error} is outside the calibration curve")
    prob = prob / total
    # Trim negligible tails for compact storage.
    m = prob > prob.max() * 1e-4
    idx = np.flatnonzero(m)
    grid, prob = grid[idx[0]: idx[-1] + 1], prob[idx[0]: idx[-1] + 1]
    prob = prob / prob.sum()
    cdf = np.cumsum(prob)
    median = float(grid[np.searchsorted(cdf, 0.5)])
    mean = float((grid * prob).sum())
    return CalDate(sample_id=sample_id, age=float(age), error=float(error), grid=grid, prob=prob,
                   median=median, mean=mean, hpd68=_hpd(grid, prob, 0.6827),
                   hpd95=_hpd(grid, prob, 0.9545), note="; ".join(note))


def bp_to_calendar(bp: float) -> str:
    """cal BP -> 'BCE n' / 'CE n' label (no year 0)."""
    year = 1950 - bp
    if year <= 0:
        return f"BCE {int(round(1 - year))}"
    return f"CE {int(round(year))}"


def format_ranges(ranges) -> str:
    """[(older BP, younger BP)] -> 'BCE 1210–1050; BCE 20–CE 60'."""
    parts = []
    for a, b in ranges:
        ea, ya = bp_to_calendar(a).split(" ")
        eb, yb = bp_to_calendar(b).split(" ")
        parts.append(f"{ea} {ya}–{yb}" if ea == eb else f"{ea} {ya}–{eb} {yb}")
    return "; ".join(parts)


def format_ranges_bp(ranges) -> str:
    return "; ".join(f"{int(a)}–{int(b)}" for a, b in ranges)
