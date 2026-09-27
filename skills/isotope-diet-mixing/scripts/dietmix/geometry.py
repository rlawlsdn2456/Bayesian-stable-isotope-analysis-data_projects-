"""Mixing-polygon simulation (Smith et al. 2013, Methods Ecol Evol 4:612-618).

Source means (+TDF) are drawn from N(mu_src + mu_tdf, sqrt(sd_src^2 + sd_tdf^2));
for each iteration we test whether every consumer lies inside the convex hull.
Consumers inside < 5 % of iterations fall outside the plausible mixing space and
should not be forced through the mixing model without re-examining sources/TDF.
"""

from __future__ import annotations

import numpy as np


def convex_hull(points: np.ndarray) -> np.ndarray:
    """Andrew's monotone chain; returns hull vertices counter-clockwise."""
    pts = np.unique(points, axis=0)
    if len(pts) < 3:
        return pts
    pts = pts[np.lexsort((pts[:, 1], pts[:, 0]))]

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(tuple(p))
    for p in pts[::-1]:
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(tuple(p))
    return np.array(lower[:-1] + upper[:-1])


def inside_hull(hull: np.ndarray, pts: np.ndarray) -> np.ndarray:
    if len(hull) < 3:
        return np.zeros(len(pts), bool)
    inside = np.ones(len(pts), bool)
    for i in range(len(hull)):
        a, b = hull[i], hull[(i + 1) % len(hull)]
        cr = (b[0] - a[0]) * (pts[:, 1] - a[1]) - (b[1] - a[1]) * (pts[:, 0] - a[0])
        inside &= cr >= 0
    return inside


def mixing_polygon(consumers: np.ndarray, src_mean: np.ndarray, src_sd: np.ndarray,
                   tdf_mean: np.ndarray, tdf_sd: np.ndarray, n_iter: int = 1500, seed: int = 1) -> np.ndarray:
    """Return, for each consumer, the proportion of simulated polygons containing it.
    Arrays are (K, 2) for sources and (N, 2) for consumers."""
    rng = np.random.default_rng(seed)
    mu = src_mean + tdf_mean
    sd = np.sqrt(src_sd ** 2 + tdf_sd ** 2)
    hits = np.zeros(len(consumers))
    for _ in range(n_iter):
        verts = rng.normal(mu, sd)
        hits += inside_hull(convex_hull(verts), consumers)
    return hits / n_iter


def range_check(consumers: np.ndarray, src_mean, src_sd, tdf_mean, tdf_sd, n_iter=1500, seed=1):
    """One-tracer analogue: proportion of draws where min(source) <= x <= max(source)."""
    rng = np.random.default_rng(seed)
    mu = (src_mean + tdf_mean).ravel()
    sd = np.sqrt(src_sd ** 2 + tdf_sd ** 2).ravel()
    x = consumers.ravel()
    hits = np.zeros(len(x))
    for _ in range(n_iter):
        v = rng.normal(mu, sd)
        hits += (x >= v.min()) & (x <= v.max())
    return hits / n_iter
