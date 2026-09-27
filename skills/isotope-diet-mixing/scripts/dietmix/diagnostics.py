"""MCMC convergence diagnostics and PSIS-LOO / WAIC model comparison.

* R-hat: split-chain Gelman-Rubin potential scale reduction (Gelman et al. 2013).
* ESS: multi-chain effective sample size with Geyer's initial monotone sequence.
* Geweke: z-score of first 10 % vs last 50 % of each chain (ESS-based variance).
* LOO: Pareto-smoothed importance sampling (Vehtari, Gelman & Gabry 2017), as
  used by MixSIAR::compare_models through the 'loo' package.
"""

from __future__ import annotations

import math
from typing import Dict, List, Sequence

import numpy as np


def split_rhat(chains: np.ndarray) -> float:
    """chains: (C, S)."""
    C, S = chains.shape
    half = S // 2
    if half < 2:
        return float("nan")
    sp = np.concatenate([chains[:, :half], chains[:, half:2 * half]], axis=0)
    m, n = sp.shape
    means = sp.mean(axis=1)
    W = sp.var(axis=1, ddof=1).mean()
    B = n * means.var(ddof=1)
    if W <= 0:
        return 1.0 if B <= 0 else float("inf")
    var_plus = (n - 1) / n * W + B / n
    return float(math.sqrt(var_plus / W))


def _autocov(x: np.ndarray) -> np.ndarray:
    n = len(x)
    x = x - x.mean()
    f = np.fft.rfft(x, n=2 * n)
    ac = np.fft.irfft(f * np.conjugate(f))[:n]
    return ac / n


def ess(chains: np.ndarray) -> float:
    C, S = chains.shape
    if S < 4:
        return float("nan")
    acov = np.array([_autocov(c) for c in chains])
    chain_var = acov[:, 0] * S / (S - 1)
    W = chain_var.mean()
    means = chains.mean(axis=1)
    B_over_n = means.var(ddof=1) if C > 1 else 0.0
    var_plus = W * (S - 1) / S + B_over_n
    if var_plus <= 0:
        return float(C * S)
    rho = 1.0 - (W - acov.mean(axis=0)) / var_plus
    rho[0] = 1.0
    # Geyer initial positive + monotone sequence on paired sums.
    t = 0
    total = 0.0
    prev = float("inf")
    while t + 1 < S:
        pair = rho[t] + rho[t + 1]
        if pair < 0:
            break
        pair = min(pair, prev)
        total += pair
        prev = pair
        t += 2
    tau = -1.0 + 2.0 * total
    tau = max(tau, 1.0 / math.log10(C * S + 10))
    return float(C * S / tau)


def geweke(chain: np.ndarray, first: float = 0.1, last: float = 0.5) -> float:
    """Geweke z; segment variances use the autocorrelation-adjusted (ESS) spectral
    density at zero, so that thinned but autocorrelated chains are not over-flagged."""
    n = len(chain)
    a = chain[: int(first * n)]
    b = chain[int((1 - last) * n):]

    def var_mean(x):
        if len(x) < 4:
            return x.var(ddof=1) / max(len(x), 1)
        e = ess(x[None, :])
        return x.var(ddof=1) / max(min(e, len(x)), 1.0)

    va, vb = var_mean(a), var_mean(b)
    if va + vb <= 0:
        return 0.0
    return float((a.mean() - b.mean()) / math.sqrt(va + vb))


def diagnose(named_chains: Dict[str, np.ndarray]) -> List[dict]:
    """named_chains: label -> (C, S) array."""
    rows = []
    for name, ch in named_chains.items():
        zs = [geweke(c) for c in ch]
        rows.append({
            "parameter": name,
            "rhat": split_rhat(ch),
            "ess": ess(ch),
            "geweke_max_abs_z": float(np.max(np.abs(zs))),
            "geweke_fail_chains": int(sum(abs(z) > 1.96 for z in zs)),
        })
    return rows


# --------------------------------------------------------------------------
# PSIS-LOO
# --------------------------------------------------------------------------


def gpdfit(x: np.ndarray):
    """Zhang & Stephens (2009) generalized Pareto fit with the weakly informative
    shape prior used by the 'loo' package. x: sorted positive exceedances."""
    n = len(x)
    prior = 3.0
    m = 30 + int(math.sqrt(n))
    q = x[int(n / 4 + 0.5) - 1]
    if q <= 0:
        q = x[x > 0].min() if np.any(x > 0) else 1.0
    theta = 1.0 / x[-1] + (1.0 - np.sqrt(m / (np.arange(1, m + 1) - 0.5))) / prior / q
    a = -theta
    k = np.log1p(a[:, None] * x[None, :]).mean(axis=1)
    lik = n * (np.log(a / k) - k - 1.0)
    w = 1.0 / np.exp(lik[None, :] - lik[:, None]).sum(axis=1)
    keep = w >= 10 * np.finfo(float).eps
    w = w[keep] / w[keep].sum()
    th = float((theta[keep] * w).sum())
    k = float(np.log1p(-th * x).mean())
    sigma = -k / th
    k = (k * n + 10 * 0.5) / (n + 10)
    return k, sigma


def _gpd_quantile(p, k, sigma):
    if abs(k) < 1e-12:
        return -sigma * np.log1p(-p)
    return sigma * np.expm1(-k * np.log1p(-p)) / k


def psis_smooth(log_ratios: np.ndarray):
    """Return smoothed log weights (unnormalised) and Pareto k for one observation."""
    S = len(log_ratios)
    lw = log_ratios - log_ratios.max()
    M = int(math.ceil(min(0.2 * S, 3 * math.sqrt(S))))
    if M < 5:
        return lw, float("nan")
    order = np.argsort(lw)
    cutoff_idx = order[-M - 1]
    cutoff = lw[cutoff_idx]
    tail_idx = order[-M:]
    exc = np.exp(lw[tail_idx]) - math.exp(cutoff)
    if np.all(exc <= 0) or np.ptp(exc) == 0:
        return lw, float("nan")
    k, sigma = gpdfit(np.sort(exc))
    if not np.isfinite(k):
        return lw, float("inf")
    probs = (np.arange(1, M + 1) - 0.5) / M
    sm = np.log(math.exp(cutoff) + _gpd_quantile(probs, k, sigma))
    sm = np.minimum(sm, 0.0)
    lw = lw.copy()
    lw[tail_idx] = sm  # tail_idx is already in ascending order
    return lw, float(k)


def _lse(a, axis=None):
    m = np.max(a, axis=axis, keepdims=True)
    return np.squeeze(m, axis=axis) + np.log(np.exp(a - m).sum(axis=axis))


def psis_loo(loglik: np.ndarray) -> dict:
    """loglik: (S, N) pointwise log-likelihood. Returns elpd, LOOic, SE and k-hats."""
    S, N = loglik.shape
    elpd_i = np.empty(N)
    khat = np.empty(N)
    for i in range(N):
        lw, k = psis_smooth(-loglik[:, i])
        khat[i] = k
        elpd_i[i] = _lse(lw + loglik[:, i]) - _lse(lw)
    looic_i = -2.0 * elpd_i
    return {
        "elpd": float(elpd_i.sum()),
        "looic": float(looic_i.sum()),
        "se_looic": float(math.sqrt(N * looic_i.var(ddof=1))) if N > 1 else float("nan"),
        "pointwise": looic_i,
        "khat": khat,
        "n_k_gt_0_7": int(np.sum(khat > 0.7)),
    }


def waic(loglik: np.ndarray) -> dict:
    lppd = _lse(loglik, axis=0) - math.log(loglik.shape[0])
    p = loglik.var(axis=0, ddof=1)
    w_i = -2.0 * (lppd - p)
    return {"waic": float(w_i.sum()), "se_waic": float(math.sqrt(len(w_i) * w_i.var(ddof=1))),
            "p_waic": float(p.sum()), "pointwise": w_i}


def compare_models(results: Dict[str, dict], key: str = "looic") -> List[dict]:
    """MixSIAR compare_models table: IC, SE, dIC, SE(dIC), Akaike-type weight.
    results: name -> psis_loo/waic output (must share consumers)."""
    names = list(results)
    ic = {n: results[n][key] for n in names}
    best = min(ic, key=ic.get)
    se_key = "se_" + key
    rows = []
    rel = np.array([ic[n] - ic[best] for n in names])
    w = np.exp(-0.5 * rel)
    w = w / w.sum()
    for n, dv, wt in zip(names, rel, w):
        diff = results[n]["pointwise"] - results[best]["pointwise"]
        se_d = float(math.sqrt(len(diff) * diff.var(ddof=1))) if n != best else 0.0
        rows.append({"model": n, key: ic[n], se_key: results[n][se_key],
                     "d" + key: float(dv), "se_d" + key: se_d, "weight": float(wt)})
    rows.sort(key=lambda r: r[key])
    return rows
