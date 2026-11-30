"""Gradient of the log posterior and a No-U-Turn sampler for the mixing model.

With more sources than tracers + 1 the posterior of the proportions is a thin,
curved ridge (the proportions are only identified up to the mixing equations).
Random-walk Metropolis cannot move along such a ridge when there are many
consumers, so models without concentration dependence are fitted with NUTS
(Hoffman & Gelman 2014; multinomial trajectory sampling and windowed diagonal
mass-matrix adaptation as in Stan).  The model and priors are unchanged.
"""

from __future__ import annotations

import math
from typing import Tuple

import numpy as np

from .model import SLOPE_PREC, chol_from_theta, chol_grad, wishart_logprior

UMAX = 20.0
LOG_2PI = math.log(2.0 * math.pi)


def _sig(u):
    return 1.0 / (1.0 + np.exp(-u))


def logpost_grad(cm, theta: np.ndarray) -> Tuple[float, np.ndarray]:
    """Log posterior (up to a constant) and its gradient for one parameter vector.

    Matches CompiledModel.log_prior + loglik_fast, including concentration dependence
    (concentration-weighted mixture mean, process variance with p^2 as in MixSIAR).
    """
    sl = cm.slices
    K, J, N = cm.K, cm.J, cm.N
    K1 = K - 1
    V = cm.V
    grad = np.zeros_like(theta)
    # ---- linear predictor --------------------------------------------------
    ilr = np.broadcast_to(theta[sl["g"]], (N, K1)).copy()
    effs = []
    for fi, f in enumerate(cm.spec.factors):
        L = len(f.labels)
        if f.random:
            s = UMAX * _sig(theta[sl[f"sig{fi}"]])
            z = theta[sl[f"z{fi}"]].reshape(L, K1)
            eff = z * s
            effs.append((z, s))
        elif L > 1:
            eff = np.vstack([np.zeros((1, K1)), theta[sl[f"beta{fi}"]].reshape(L - 1, K1)])
            effs.append(None)
        else:
            effs.append(None)
            continue
        ilr += eff[f.index]
    if "b" in sl:
        ilr += cm.x[:, None] * theta[sl["b"]]
    c = ilr @ V.T
    c = np.exp(c - c.max(axis=1, keepdims=True))
    p = c / c.sum(axis=1, keepdims=True)  # (N, K)
    t = theta[sl["t"]].reshape(K, J)
    mu_src = theta[sl["mu"]].reshape(K, J) + cm.d
    evar = np.exp(-t)
    var_src = evar + cm.dv
    conc = cm.conc
    if conc is None:
        mean = p @ mu_src
    else:
        den = p @ conc  # (N, J): sum_k p_k c_kj
        mean = (p @ (conc * mu_src)) / den
    pvar = (p * p) @ var_src
    err = cm.spec.error
    r = cm.Xn - mean
    if err == "resid":
        # Residual only: multivariate normal with precision Lambda = L L' (MixSIAR dwish).
        L = chol_from_theta(theta[sl["rch"]], J)
        rl = r @ L
        rv = rl @ L.T  # d ll / d mean = Lambda r
        ll = float(N * (-0.5 * J * LOG_2PI + np.log(np.diag(L)).sum()) - 0.5 * (rl * rl).sum())
        dL = -(r.T @ rl)
        dL[np.diag_indices(J)] += N / np.diag(L)
        grad[sl["rch"]] += chol_grad(dL, L, J)
        Bp = np.zeros_like(r)
    else:
        if err == "resid*process":
            E = UMAX * _sig(theta[sl["eps"]])
            var = pvar * E
        else:
            var = pvar
        rv = r / var
        ll = float((-0.5 * (LOG_2PI + np.log(var) + r * rv)).sum())
        A = 0.5 * (rv * rv - 1.0 / var)  # d ll / d var
        # ---- backprop --------------------------------------------------------
        if err == "resid*process":
            Bp = A * E
            dE = (A * pvar).sum(axis=0)
            e = theta[sl["eps"]]
            grad[sl["eps"]] += dE * UMAX * _sig(e) * (1 - _sig(e))
        else:
            Bp = A
    if conc is None:
        Gp = rv @ mu_src.T + 2.0 * p * (Bp @ var_src.T)  # (N, K)
        grad[sl["mu"]] += (p.T @ rv).ravel()
    else:
        # d mean_ij / d p_ik = c_kj (mu_kj - mean_ij) / den_ij ; d mean_ij / d mu_kj = p_ik c_kj / den_ij
        q = rv / den
        Gp = (q @ (conc * mu_src).T) - ((q * mean) @ conc.T) + 2.0 * p * (Bp @ var_src.T)
        grad[sl["mu"]] += ((p.T @ q) * conc).ravel()
    grad[sl["t"]] += (-(evar) * ((p * p).T @ Bp)).ravel()
    Gc = p * (Gp - (p * Gp).sum(axis=1, keepdims=True))
    Gi = Gc @ V  # (N, K1)
    grad[sl["g"]] += Gi.sum(axis=0)
    for fi, f in enumerate(cm.spec.factors):
        L = len(f.labels)
        if L < 2 and not f.random:
            continue
        Gl = np.zeros((L, K1))
        np.add.at(Gl, f.index, Gi)
        if f.random:
            z, s = effs[fi]
            grad[sl[f"z{fi}"]] += (Gl * s).ravel()
            u = theta[sl[f"sig{fi}"]]
            grad[sl[f"sig{fi}"]] += (Gl * z).sum(axis=0) * UMAX * _sig(u) * (1 - _sig(u))
        else:
            grad[sl[f"beta{fi}"]] += Gl[1:].ravel()
    if "b" in sl:
        grad[sl["b"]] += cm.x @ Gi
    # ---- priors ---------------------------------------------------------------
    g = theta[sl["g"]]
    cg = V @ g
    mx = cg.max()
    lse = mx + math.log(np.exp(cg - mx).sum())
    pg = np.exp(cg - lse)
    lp = float(cm.alpha @ (cg - lse))
    grad[sl["g"]] += V.T @ (cm.alpha - cm.alpha.sum() * pg)
    for fi, f in enumerate(cm.spec.factors):
        if f.random:
            z = theta[sl[f"z{fi}"]]
            lp -= 0.5 * float(z @ z)
            grad[sl[f"z{fi}"]] -= z
            u = theta[sl[f"sig{fi}"]]
            lp += float((-np.logaddexp(0, -u) - np.logaddexp(0, u)).sum())
            grad[sl[f"sig{fi}"]] += 1.0 - 2.0 * _sig(u)
        elif len(f.labels) > 1:
            b = theta[sl[f"beta{fi}"]]
            lp -= 0.5 * float(b @ b)
            grad[sl[f"beta{fi}"]] -= b
    if "b" in sl:
        b = theta[sl["b"]]
        lp -= 0.5 * SLOPE_PREC * float(b @ b)
        grad[sl["b"]] -= SLOPE_PREC * b
    mu = theta[sl["mu"]].reshape(K, J)
    prec = cm.n[:, None] / cm.s2
    lp += float((-0.5 * prec * (mu - cm.m) ** 2).sum())
    grad[sl["mu"]] += (-prec * (mu - cm.m)).ravel()
    shape = cm.n[:, None] / 2.0
    rate = cm.s2 * (cm.n[:, None] - 1.0) / 2.0
    lp += float((shape * t - rate * np.exp(t)).sum())
    grad[sl["t"]] += (shape - rate * np.exp(t)).ravel()
    if "eps" in sl:
        u = theta[sl["eps"]]
        lp += float((-np.logaddexp(0, -u) - np.logaddexp(0, u)).sum())
        grad[sl["eps"]] += 1.0 - 2.0 * _sig(u)
    if "rch" in sl:
        wl, wg = wishart_logprior(theta[sl["rch"]], J, 1.0 / cm.scale ** 2)
        lp += wl
        grad[sl["rch"]] += wg
    val = ll + lp
    if not math.isfinite(val) or not np.all(np.isfinite(grad)):
        return -math.inf, np.zeros_like(theta)
    return val, grad


class Metric:
    """Inverse mass matrix: diagonal (vector) or dense (matrix, small models)."""

    def __init__(self, inv):
        self.inv = inv
        self.dense = inv.ndim == 2
        if self.dense:
            self.L = np.linalg.cholesky(inv)  # inv = L L^T, so the mass matrix is inv^-1

    def sample(self, rng, D):
        z = rng.standard_normal(D)
        if self.dense:
            return np.linalg.solve(self.L.T, z)  # r ~ N(0, inv^-1)
        return z / np.sqrt(self.inv)

    def vel(self, r):
        return self.inv @ r if self.dense else self.inv * r

    def kin(self, r):
        return 0.5 * float(r @ self.vel(r))


DENSE_MAX = 250  # dense mass matrix up to this many parameters


def nuts_settings(n_iter: int, burn: int, thin: int) -> Tuple[int, int, int]:
    """(warmup, draws, max_treedepth) from a MixSIAR run preset.

    The number of kept draws matches the preset ((chainLength - burn) / thin);
    warmup uses the same number (at least 150) and longer presets allow deeper trees.
    """
    keep = max(1, (n_iter - burn) // thin)
    warm = max(150, min(2000, burn // thin))
    depth = 7 if n_iter <= 1000 else 10
    return warm, keep, depth


def run_nuts(cm, theta0, rng, warmup, n_draws, max_depth=10, target=0.8):
    """One NUTS chain. Returns (draws (n_draws, D), stats dict)."""
    D = len(theta0)
    f = lambda th: logpost_grad(cm, th)  # noqa: E731
    theta = theta0.copy()
    lp, gr = f(theta)
    M = Metric(np.ones(D))
    use_dense = D <= DENSE_MAX
    # step size initialisation (Hoffman & Gelman 2014, Alg. 4)
    eps = _init_step(f, theta, lp, gr, M, rng)
    mu_da = math.log(10 * eps)
    hbar, log_eb, gamma, t0, kappa = 0.0, 0.0, 0.05, 10.0, 0.75
    # windowed adaptation (Stan defaults, scaled for short warmups)
    init_buf = max(15, int(0.15 * warmup))
    term_buf = max(25, int(0.1 * warmup))
    windows = []
    start, w = init_buf, 25
    while start < warmup - term_buf:
        end = start + w
        if end + 2 * w > warmup - term_buf:
            end = warmup - term_buf
        windows.append((start, end))
        start, w = end, w * 2
    wn, wmean, wm2 = 0, np.zeros(D), (np.zeros((D, D)) if use_dense else np.zeros(D))
    draws = np.empty((n_draws, D))
    accept_sum, n_div, depth_sum = 0.0, 0, 0
    m_adapt = 0
    for it in range(warmup + n_draws):
        theta, lp, gr, a_stat, div, depth = _nuts_step(f, theta, lp, gr, eps, M, rng, max_depth)
        if it < warmup:
            m_adapt += 1
            hbar = (1 - 1 / (m_adapt + t0)) * hbar + (target - a_stat) / (m_adapt + t0)
            log_e = mu_da - math.sqrt(m_adapt) / gamma * hbar
            eta = m_adapt ** (-kappa)
            log_eb = eta * log_e + (1 - eta) * log_eb
            eps = math.exp(log_e)
            for (a, b) in windows:
                if a <= it < b:
                    wn += 1
                    dl = theta - wmean
                    wmean += dl / wn
                    wm2 += np.outer(dl, theta - wmean) if use_dense else dl * (theta - wmean)
                    if it == b - 1:
                        var = wm2 / max(1, wn - 1)
                        shrink = wn / (wn + 5.0)
                        if use_dense:
                            new = shrink * var + 1e-3 * (5.0 / (wn + 5.0)) * np.eye(D)
                            try:
                                M = Metric(new)
                            except np.linalg.LinAlgError:
                                M = Metric(np.diag(new).copy())
                        else:
                            M = Metric(shrink * var + 1e-3 * (5.0 / (wn + 5.0)))
                        wn, wmean, wm2 = 0, np.zeros(D), np.zeros_like(wm2)
                        eps = _init_step(f, theta, lp, gr, M, rng)
                        mu_da = math.log(10 * eps)
                        hbar, log_eb, m_adapt = 0.0, 0.0, 0
                    break
            if it == warmup - 1:
                eps = math.exp(log_eb) if log_eb != 0.0 else eps
        else:
            draws[it - warmup] = theta
            accept_sum += a_stat
            n_div += div
            depth_sum += depth
    stats = {"accept": accept_sum / max(1, n_draws), "divergent": int(n_div),
             "mean_treedepth": depth_sum / max(1, n_draws), "step_size": eps}
    return draws, stats


def _leapfrog(f, theta, r, gr, eps, M):
    r = r + 0.5 * eps * gr
    theta = theta + eps * M.vel(r)
    lp, gr = f(theta)
    r = r + 0.5 * eps * gr
    return theta, r, lp, gr


def _init_step(f, theta, lp, gr, M, rng):
    eps = 0.1
    r = M.sample(rng, len(theta))
    h0 = lp - M.kin(r)
    _, r1, lp1, _ = _leapfrog(f, theta, r, gr, eps, M)
    h1 = lp1 - M.kin(r1) if math.isfinite(lp1) else -math.inf
    a = 1.0 if (h1 - h0) > math.log(0.5) else -1.0
    for _ in range(60):
        eps2 = eps * (2.0 ** a)
        _, r1, lp1, _ = _leapfrog(f, theta, r, gr, eps2, M)
        h1 = lp1 - M.kin(r1) if math.isfinite(lp1) else -math.inf
        if a * (h1 - h0) <= a * math.log(0.5):
            break
        eps = eps2
    return max(eps, 1e-6)


def _nuts_step(f, theta, lp, gr, eps, M, rng, max_depth):
    """One multinomial NUTS transition (Betancourt 2017 style, iterative doubling)."""
    D = len(theta)
    r0 = M.sample(rng, D)
    H0 = lp - M.kin(r0)
    # left and right ends
    tl, rl, gl = theta, r0, gr
    tr, rr, grr = theta, r0, gr
    prop, prop_lp, prop_gr = theta, lp, gr
    log_w = 0.0  # log sum of weights of the current tree (H0 - H0 = 0)
    rho = r0.copy()
    depth, div = 0, 0
    sum_a, n_a = 0.0, 0
    for depth in range(max_depth):
        direction = 1 if rng.random() < 0.5 else -1
        if direction == 1:
            res = _build(f, tr, rr, grr, direction, depth, eps, M, H0, rng)
            tr, rr, grr = res["t_out"], res["r_out"], res["g_out"]
        else:
            res = _build(f, tl, rl, gl, direction, depth, eps, M, H0, rng)
            tl, rl, gl = res["t_out"], res["r_out"], res["g_out"]
        sum_a += res["sum_a"]
        n_a += res["n_a"]
        if res["div"]:
            div = 1
        if res["stop"]:
            break
        # biased progressive sampling toward the new subtree
        if math.log(rng.random() + 1e-300) < res["log_w"] - log_w:
            prop, prop_lp, prop_gr = res["prop"], res["prop_lp"], res["prop_gr"]
        log_w = np.logaddexp(log_w, res["log_w"])
        rho = rho + res["rho"]
        # U-turn across the whole trajectory
        if not _no_uturn(rho, rl, rr, M):
            break
    return prop, prop_lp, prop_gr, sum_a / max(1, n_a), div, depth + 1


def _no_uturn(rho, rl, rr, M):
    return float(M.vel(rl) @ rho) > 0 and float(M.vel(rr) @ rho) > 0


def _build(f, theta, r, gr, direction, depth, eps, M, H0, rng):
    """Build a subtree of 2**depth leapfrog steps starting from (theta, r)."""
    if depth == 0:
        t1, r1, lp1, g1 = _leapfrog(f, theta, r, gr, direction * eps, M)
        H1 = lp1 - M.kin(r1) if math.isfinite(lp1) else -math.inf
        dH = H1 - H0
        div = not (dH > -1000.0)
        a = math.exp(min(0.0, dH)) if math.isfinite(dH) else 0.0
        return {"t_out": t1, "r_out": r1, "g_out": g1, "prop": t1, "prop_lp": lp1, "prop_gr": g1,
                "log_w": dH if math.isfinite(dH) else -math.inf, "rho": r1.copy(), "stop": div, "div": div,
                "sum_a": a, "n_a": 1, "r_first": r1}
    a = _build(f, theta, r, gr, direction, depth - 1, eps, M, H0, rng)
    if a["stop"]:
        return a
    b = _build(f, a["t_out"], a["r_out"], a["g_out"], direction, depth - 1, eps, M, H0, rng)
    out = {"t_out": b["t_out"], "r_out": b["r_out"], "g_out": b["g_out"],
           "sum_a": a["sum_a"] + b["sum_a"], "n_a": a["n_a"] + b["n_a"], "div": a["div"] or b["div"],
           "r_first": a["r_first"]}
    if b["stop"]:
        out.update(prop=a["prop"], prop_lp=a["prop_lp"], prop_gr=a["prop_gr"], log_w=a["log_w"],
                   rho=a["rho"], stop=True)
        return out
    log_w = np.logaddexp(a["log_w"], b["log_w"])
    if math.log(rng.random() + 1e-300) < b["log_w"] - log_w:
        prop, plp, pgr = b["prop"], b["prop_lp"], b["prop_gr"]
    else:
        prop, plp, pgr = a["prop"], a["prop_lp"], a["prop_gr"]
    rho = a["rho"] + b["rho"]
    # U-turn checks: whole subtree, plus the two extra checks across the merge
    r_start, r_end = (a["r_first"], b["r_out"])
    stop = not _no_uturn(rho, r_start, r_end, M)
    if not stop:
        stop = (not _no_uturn(a["rho"] + b["r_first"], r_start, b["r_first"], M)
                or not _no_uturn(a["r_out"] + b["rho"], a["r_out"], r_end, M))
    out.update(prop=prop, prop_lp=plp, prop_gr=pgr, log_w=log_w, rho=rho, stop=stop)
    return out
