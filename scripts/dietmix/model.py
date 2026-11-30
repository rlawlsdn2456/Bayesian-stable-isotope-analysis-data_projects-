"""Bayesian stable-isotope mixing model with the MixSIAR model structure.

This is an independent NumPy re-implementation of the model family described in
the MixSIAR manual (Stock & Semmens; ``write_JAGS_model``/``run_model``):

* p.global ~ Dirichlet(alpha); the diet of consumer *i* is
  ``p_i = ilr^-1(ilr.global + ilr.fac1[f1_i] + ilr.fac2[f2_i] + ilr.cont * x_i)``.
* Fixed effects: first level is the reference (offset 0), other levels ~ N(0, 1)
  per ILR coordinate.  Random effects: offsets ~ N(0, sigma^2), sigma ~ U(0, 20).
* Continuous effect: slope ~ N(0, var 1000) (JAGS dnorm(0, .001)) on the centred
  and scaled covariate.
* Source means/precisions are estimated ("means" data type): src_mu ~ N(mean,
  SD^2/n); src_tau = chisq(n) / (SD^2 (n - 1)).
* TDF means/variances are fixed.  Optional concentration dependence: the mixture
  mean is concentration-weighted, the process variance uses p^2 (as MixSIAR).
* Error structures: residual * process (resid.prop ~ U(0, 20)), process only
  (MixSIR) and residual only (full mixture precision matrix ~ Wishart(I, J + 1) on
  the per-mil scale, JAGS dwish(I, n.iso + 1)).
* Tracers are normalised with the pooled mean and SD of mixture and source means.

JAGS is replaced by the No-U-Turn sampler (NUTS, gradient-based; ``hmc.py``) or,
for concentration-dependent models, an adaptive blocked Metropolis-within-Gibbs
sampler.  The posterior is the same model; the Monte Carlo efficiency differs, so
convergence (R-hat, effective sample size, Geweke) is always reported.
"""

from __future__ import annotations

import math
import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

import numpy as np

# chainLength, burn, thin, chains -- the same presets as MixSIAR::run_model.
RUN_PRESETS: Dict[str, tuple] = {
    "test": (1000, 500, 1, 3),
    "very short": (10000, 5000, 5, 3),
    "short": (50000, 25000, 25, 3),
    "normal": (100000, 50000, 50, 3),
    "long": (300000, 200000, 100, 3),
    "very long": (1000000, 500000, 500, 3),
}

ERROR_STRUCTURES = ("resid*process", "process", "resid")
UNIFORM_MAX = 20.0
SLOPE_PREC = 0.001  # MixSIAR write_JAGS_model: ilr.cont ~ dnorm(0, .001)
VECTOR_LEVELS = 8  # random factors with more levels are updated level-wise in one vectorised step
LOG_2PI = math.log(2.0 * math.pi)


# --------------------------------------------------------------------------
# Specification
# --------------------------------------------------------------------------


@dataclass
class Sources:
    names: List[str]
    mean: np.ndarray  # (K, J)
    sd: np.ndarray  # (K, J)
    n: np.ndarray  # (K,)
    conc: Optional[np.ndarray] = None  # (K, J) elemental concentration

    def __post_init__(self):
        self.mean = np.asarray(self.mean, float)
        self.sd = np.asarray(self.sd, float)
        self.n = np.asarray(self.n, float)
        if self.conc is not None:
            self.conc = np.asarray(self.conc, float)


@dataclass
class Factor:
    name: str
    labels: List[str]
    index: np.ndarray  # (N,) integer level index
    random: bool = False
    parent: Optional[np.ndarray] = None  # nested: level -> parent level of factor 1


@dataclass
class Continuous:
    name: str
    values: np.ndarray  # (N,) original scale

    @property
    def center(self) -> float:
        return float(np.mean(self.values))

    @property
    def scale(self) -> float:
        sd = float(np.std(self.values, ddof=1)) if len(self.values) > 1 else 1.0
        return sd if sd > 0 else 1.0


@dataclass
class ModelSpec:
    tracers: List[str]
    X: np.ndarray  # (N, J) consumer values
    ids: List[str]
    sources: Sources
    tdf_mean: np.ndarray  # (K, J)
    tdf_sd: np.ndarray  # (K, J)
    factors: List[Factor] = field(default_factory=list)
    continuous: Optional[Continuous] = None
    error: str = "resid*process"
    alpha: Optional[np.ndarray] = None
    name: str = "model"

    def __post_init__(self):
        self.X = np.asarray(self.X, float)
        if self.X.ndim == 1:
            self.X = self.X[:, None]
        self.tdf_mean = np.asarray(self.tdf_mean, float)
        self.tdf_sd = np.asarray(self.tdf_sd, float)
        K = len(self.sources.names)
        if self.alpha is None:
            self.alpha = np.ones(K)
        self.alpha = np.asarray(self.alpha, float)
        self.validate()

    @property
    def N(self) -> int:
        return self.X.shape[0]

    @property
    def J(self) -> int:
        return self.X.shape[1]

    @property
    def K(self) -> int:
        return len(self.sources.names)

    def validate(self) -> None:
        K, J = self.K, self.J
        if K < 2:
            raise ValueError("At least two sources are required.")
        if len(self.factors) > 2:
            raise ValueError("MixSIAR allows at most two fixed/random effects per model.")
        if self.error not in ERROR_STRUCTURES:
            raise ValueError(f"error must be one of {ERROR_STRUCTURES}")
        for name, arr in (("source mean", self.sources.mean), ("source SD", self.sources.sd),
                          ("TDF mean", self.tdf_mean), ("TDF SD", self.tdf_sd)):
            if arr.shape != (K, J):
                raise ValueError(f"{name} must have shape ({K}, {J}); got {arr.shape}")
            if not np.all(np.isfinite(arr)):
                raise ValueError(f"{name} contains missing values")
        if np.any(self.sources.sd <= 0):
            raise ValueError("Source SD must be > 0 (MixSIAR warns on SD = 0).")
        if np.any(self.sources.n < 2):
            raise ValueError("Each source needs n >= 2 to estimate its variance.")
        if not np.all(np.isfinite(self.X)):
            raise ValueError("Consumer tracer values contain missing values")
        if self.alpha.shape != (K,) or np.any(self.alpha <= 0):
            raise ValueError("alpha must be a positive vector with one value per source")
        if self.error != "process" and self.N < 2:
            raise ValueError("With one consumer use the process-only error structure (MixSIR).")
        for f in self.factors:
            if len(f.index) != self.N:
                raise ValueError(f"factor {f.name} length does not match consumers")
        if self.continuous is not None and len(self.continuous.values) != self.N:
            raise ValueError("continuous effect length does not match consumers")


# --------------------------------------------------------------------------
# Compositional helpers
# --------------------------------------------------------------------------


def ilr_basis(K: int) -> np.ndarray:
    """Orthonormal (K, K-1) contrast matrix; clr = V @ ilr."""
    V = np.zeros((K, K - 1))
    for j in range(K - 1):
        V[: j + 1, j] = 1.0 / (j + 1)
        V[j + 1, j] = -1.0
        V[:, j] *= math.sqrt((j + 1) / (j + 2))
    return V


def ilr_to_p(ilr: np.ndarray, V: np.ndarray) -> np.ndarray:
    c = ilr @ V.T
    c = c - c.max(axis=-1, keepdims=True)
    e = np.exp(c)
    return e / e.sum(axis=-1, keepdims=True)


def p_to_ilr(p: np.ndarray, V: np.ndarray) -> np.ndarray:
    lp = np.log(p)
    clr = lp - lp.mean(axis=-1, keepdims=True)
    return clr @ V


def _softplus(x):
    return np.logaddexp(0.0, x)


def _logistic(u):
    return 1.0 / (1.0 + np.exp(-u))


def _log_uniform_logit(u):
    """log density of u when U(0, M) is reparametrised as M * logistic(u)."""
    return -_softplus(-u) - _softplus(u)


# Residual-only error: the mixture precision matrix Lambda = L L' is parametrised by
# the lower Cholesky factor L, packed row-wise with log-diagonal entries.
def tril_pairs(J: int):
    return [(i, k) for i in range(J) for k in range(i + 1)]


def chol_from_theta(v: np.ndarray, J: int) -> np.ndarray:
    """(..., J(J+1)/2) -> lower Cholesky factor (..., J, J)."""
    v = np.asarray(v, dtype=float)
    L = np.zeros(v.shape[:-1] + (J, J))
    for q, (i, k) in enumerate(tril_pairs(J)):
        L[..., i, k] = np.exp(v[..., q]) if i == k else v[..., q]
    return L


def wishart_logprior(v: np.ndarray, J: int, inv_scale2: np.ndarray):
    """log prior (+ gradient) of the packed factor when Lambda_raw ~ Wishart(I, J + 1)
    (JAGS dwish(I, n.iso + 1)) and the data are normalised by `scale`.

    Lambda_norm = S Lambda_raw S, so the density is exp(-tr(S^-2 Lambda_norm) / 2);
    the Jacobian of L -> L L' with log-diagonal is prod_i L_ii^(J - i + 1)."""
    L = chol_from_theta(v, J)
    lp = -0.5 * float((inv_scale2[:, None] * L * L).sum())
    dL = -inv_scale2[:, None] * L
    grad = np.zeros(len(v))
    for q, (i, k) in enumerate(tril_pairs(J)):
        if i == k:
            lp += (J - i + 1) * float(v[q])
            grad[q] = dL[i, i] * L[i, i] + (J - i + 1)
        else:
            grad[q] = dL[i, k]
    return lp, grad


def chol_grad(dL: np.ndarray, L: np.ndarray, J: int) -> np.ndarray:
    """Chain rule from d/dL (lower part) to the packed parameters."""
    out = np.zeros(J * (J + 1) // 2)
    for q, (i, k) in enumerate(tril_pairs(J)):
        out[q] = dL[i, k] * L[i, i] if i == k else dL[i, k]
    return out


# --------------------------------------------------------------------------
# Compiled model: parameter layout, log posterior
# --------------------------------------------------------------------------


class CompiledModel:
    def __init__(self, spec: ModelSpec):
        self.spec = spec
        K, J, N = spec.K, spec.J, spec.N
        self.K, self.J, self.N = K, J, N
        self.V = ilr_basis(K)
        src = spec.sources
        # Normalisation (MixSIAR run_model note): pooled mix + source means.
        pooled = np.vstack([spec.X, src.mean])
        self.center = pooled.mean(axis=0)
        sd = pooled.std(axis=0, ddof=1)
        self.scale = np.where(sd > 0, sd, 1.0)
        self.Xn = (spec.X - self.center) / self.scale
        self.m = (src.mean - self.center) / self.scale
        self.s2 = (src.sd / self.scale) ** 2
        self.n = src.n
        self.d = spec.tdf_mean / self.scale
        self.dv = (spec.tdf_sd / self.scale) ** 2
        self.conc = src.conc
        self.alpha = spec.alpha
        # Continuous covariate (centred and scaled as in load_mix_data).
        if spec.continuous is not None:
            self.x = (spec.continuous.values - spec.continuous.center) / spec.continuous.scale
        else:
            self.x = None
        self._layout()

    # ---- layout -----------------------------------------------------------
    def _layout(self):
        K1 = self.K - 1
        slices: Dict[str, slice] = {}
        pos = 0

        def add(name, size):
            nonlocal pos
            slices[name] = slice(pos, pos + size)
            pos += size

        add("g", K1)
        for fi, f in enumerate(self.spec.factors):
            L = len(f.labels)
            if f.random:
                add(f"z{fi}", L * K1)
                add(f"sig{fi}", K1)
            else:
                add(f"beta{fi}", (L - 1) * K1)
        if self.x is not None:
            add("b", K1)
        add("mu", self.K * self.J)
        add("t", self.K * self.J)
        if self.spec.error == "resid*process":
            add("eps", self.J)
        elif self.spec.error == "resid":
            add("rch", self.J * (self.J + 1) // 2)
        self.slices = slices
        self.D = pos

        # Blocks for Metropolis-within-Gibbs: (indices, affected rows or None=all).
        # The prior factorises over blocks; block_terms lists each block's prior terms.
        def rng_(s):
            return np.arange(s.start, s.stop)

        blocks, terms = [], []
        mean_idx = [rng_(slices["g"])]
        mean_terms = [("g", rng_(slices["g"]))]
        for fi, f in enumerate(self.spec.factors):
            if not f.random and len(f.labels) > 1:
                mean_idx.append(rng_(slices[f"beta{fi}"]))
                mean_terms.append(("normal", rng_(slices[f"beta{fi}"])))
        if "b" in slices:
            mean_idx.append(rng_(slices["b"]))
            mean_terms.append(("slope", rng_(slices["b"])))
        blocks.append((np.concatenate(mean_idx), None))
        terms.append(mean_terms)
        self.level_groups = []  # random factors with many levels: vectorised level updates
        for fi, f in enumerate(self.spec.factors):
            if f.random:
                s = slices[f"z{fi}"]
                if len(f.labels) > VECTOR_LEVELS:
                    self.level_groups.append((fi, s.start, len(f.labels)))
                    blocks.append((rng_(slices[f"sig{fi}"]), None))
                    terms.append([("ulogit", rng_(slices[f"sig{fi}"]))])
                    continue
                for lev in range(len(f.labels)):
                    idx = np.arange(s.start + lev * K1, s.start + (lev + 1) * K1)
                    rows = np.flatnonzero(f.index == lev)
                    blocks.append((idx, rows))
                    terms.append([("normal", idx)])
                blocks.append((rng_(slices[f"sig{fi}"]), None))
                terms.append([("ulogit", rng_(slices[f"sig{fi}"]))])
        smu, st = slices["mu"], slices["t"]
        for k in range(self.K):
            imu = np.arange(smu.start + k * self.J, smu.start + (k + 1) * self.J)
            it = np.arange(st.start + k * self.J, st.start + (k + 1) * self.J)
            blocks.append((np.concatenate([imu, it]), None))
            terms.append([("src", (k, imu, it))])
        if "eps" in slices:
            blocks.append((rng_(slices["eps"]), None))
            terms.append([("ulogit", rng_(slices["eps"]))])
        if "rch" in slices:
            blocks.append((rng_(slices["rch"]), None))
            terms.append([("wish", rng_(slices["rch"]))])
        # A joint block over all population-level parameters lets the sampler move
        # along the strong correlations between proportions and source means.
        pop = [i for i, (idx, rows) in enumerate(blocks) if rows is None]
        if len(pop) > 1:
            blocks.append((np.concatenate([blocks[i][0] for i in pop]), None))
            terms.append([t for i in pop for t in terms[i]])
        self.blocks = blocks
        self.block_terms = terms
        self._prec = self.n[:, None] / self.s2
        self._shape = self.n[:, None] / 2.0
        self._rate = self.s2 * (self.n[:, None] - 1.0) / 2.0

    # ---- unpacking (works for a single vector or a stack of draws) --------
    def unpack(self, theta: np.ndarray) -> dict:
        th = np.atleast_2d(theta)
        S = th.shape[0]
        K1, K, J = self.K - 1, self.K, self.J
        out = {"g": th[:, self.slices["g"]]}
        effects = []
        for fi, f in enumerate(self.spec.factors):
            L = len(f.labels)
            if f.random:
                z = th[:, self.slices[f"z{fi}"]].reshape(S, L, K1)
                sig = UNIFORM_MAX * _logistic(th[:, self.slices[f"sig{fi}"]])
                eff = z * sig[:, None, :]
                out[f"sigma{fi}"] = sig
            else:
                eff = np.zeros((S, L, K1))
                if L > 1:
                    eff[:, 1:, :] = th[:, self.slices[f"beta{fi}"]].reshape(S, L - 1, K1)
            effects.append(eff)
        out["effects"] = effects
        out["b"] = th[:, self.slices["b"]] if "b" in self.slices else None
        out["mu"] = th[:, self.slices["mu"]].reshape(S, K, J)
        out["tau"] = np.exp(th[:, self.slices["t"]].reshape(S, K, J))
        if "eps" in self.slices:
            out["eps"] = UNIFORM_MAX * _logistic(th[:, self.slices["eps"]])
        if "rch" in self.slices:
            L = chol_from_theta(th[:, self.slices["rch"]], J)
            lam = np.einsum("sik,sjk->sij", L, L)
            out["chol"] = L
            out["lam"] = lam
            out["rvar"] = np.diagonal(np.linalg.inv(lam), axis1=1, axis2=2)  # marginal residual variances
        return out

    # ---- individual ILR --------------------------------------------------
    def ilr_rows(self, P: dict, rows=None) -> np.ndarray:
        """ILR location of each consumer: (S, n_rows, K-1)."""
        g = P["g"]
        sel = slice(None) if rows is None else rows
        ilr = np.repeat(g[:, None, :], self.N if rows is None else len(rows), axis=1)
        for f, eff in zip(self.spec.factors, P["effects"]):
            ilr = ilr + eff[:, f.index[sel], :]
        if P["b"] is not None:
            ilr = ilr + P["b"][:, None, :] * self.x[sel][None, :, None]
        return ilr

    def moments(self, P: dict, p: np.ndarray):
        """Mixture mean/variance (normalised scale). p: (S, n, K) -> (S, n, J)."""
        mu_src = P["mu"] + self.d[None]  # (S, K, J)
        var_src = 1.0 / P["tau"] + self.dv[None]
        if self.conc is None:
            w = p[..., None]  # (S, n, K, 1)
        else:
            w = p[..., None] * self.conc[None, None]
            w = w / w.sum(axis=2, keepdims=True)
        mean = np.einsum("snkj,skj->snj", np.broadcast_to(w, p.shape + (self.J,)), mu_src)
        pvar = np.einsum("snk,skj->snj", p * p, var_src)  # MixSIAR: p2 = p^2, also with conc
        err = self.spec.error
        if err == "resid*process":
            var = pvar * P["eps"][:, None, :]
        elif err == "process":
            var = pvar
        else:
            var = np.broadcast_to(P["rvar"][:, None, :], pvar.shape)
        return mean, var

    def loglik_rows(self, P: dict, rows=None) -> np.ndarray:
        """Pointwise log-likelihood (S, n_rows), summed over tracers."""
        p = ilr_to_p(self.ilr_rows(P, rows), self.V)
        mean, var = self.moments(P, p)
        X = self.Xn if rows is None else self.Xn[rows]
        r = X[None] - mean
        if self.spec.error == "resid":  # multivariate normal with full precision matrix
            rl = np.einsum("snj,sjk->snk", r, P["chol"])
            logdet = np.log(np.diagonal(P["chol"], axis1=1, axis2=2)).sum(axis=1)
            return -0.5 * self.J * LOG_2PI + logdet[:, None] - 0.5 * (rl * rl).sum(axis=2)
        return (-0.5 * (LOG_2PI + np.log(var) + r * r / var)).sum(axis=2)

    def log_prior(self, theta: np.ndarray) -> float:
        sl = self.slices
        g = theta[sl["g"]]
        c = self.V @ g
        logp = c - (c.max() + math.log(np.exp(c - c.max()).sum()))
        lp = float(np.dot(self.alpha, logp))  # Dirichlet(alpha) + ILR Jacobian
        for fi, f in enumerate(self.spec.factors):
            if f.random:
                z = theta[sl[f"z{fi}"]]
                lp += -0.5 * float(z @ z)
                lp += float(_log_uniform_logit(theta[sl[f"sig{fi}"]]).sum())
            elif len(f.labels) > 1:
                b = theta[sl[f"beta{fi}"]]
                lp += -0.5 * float(b @ b)
        if "b" in sl:
            b = theta[sl["b"]]
            lp += -0.5 * SLOPE_PREC * float(b @ b)
        mu = theta[sl["mu"]].reshape(self.K, self.J)
        lp += float((-0.5 * self.n[:, None] / self.s2 * (mu - self.m) ** 2).sum())
        t = theta[sl["t"]].reshape(self.K, self.J)
        shape = self.n[:, None] / 2.0
        rate = self.s2 * (self.n[:, None] - 1.0) / 2.0
        lp += float((shape * t - rate * np.exp(t)).sum())
        if "eps" in sl:
            lp += float(_log_uniform_logit(theta[sl["eps"]]).sum())
        if "rch" in sl:
            lp += wishart_logprior(theta[sl["rch"]], self.J, 1.0 / self.scale ** 2)[0]
        return lp

    def block_prior(self, bi: int, theta: np.ndarray) -> float:
        lp = 0.0
        for kind, idx in self.block_terms[bi]:
            if kind == "g":
                c = self.V @ theta[idx]
                m = c.max()
                lp += float(self.alpha @ (c - m)) - float(self.alpha.sum()) * math.log(np.exp(c - m).sum())
            elif kind == "normal":
                v = theta[idx]
                lp -= 0.5 * float(v @ v)
            elif kind == "slope":
                v = theta[idx]
                lp -= 0.5 * SLOPE_PREC * float(v @ v)
            elif kind == "ulogit":
                lp += float(_log_uniform_logit(theta[idx]).sum())
            elif kind == "src":
                k, imu, it = idx
                mu, t = theta[imu], theta[it]
                lp += float((-0.5 * self._prec[k] * (mu - self.m[k]) ** 2).sum())
                lp += float((self._shape[k] * t - self._rate[k] * np.exp(t)).sum())
            elif kind == "wish":
                lp += wishart_logprior(theta[idx], self.J, 1.0 / self.scale ** 2)[0]
        return lp

    def loglik_fast(self, theta: np.ndarray, rows=None) -> np.ndarray:
        """Pointwise log-likelihood (n,) for one parameter vector (sampler hot path)."""
        sl = self.slices
        K1, K, J = self.K - 1, self.K, self.J
        n = self.N if rows is None else len(rows)
        ilr = np.broadcast_to(theta[sl["g"]], (n, K1))
        for fi, f in enumerate(self.spec.factors):
            L = len(f.labels)
            if f.random:
                eff = theta[sl[f"z{fi}"]].reshape(L, K1) * (UNIFORM_MAX * _logistic(theta[sl[f"sig{fi}"]]))
            elif L > 1:
                eff = np.vstack([np.zeros((1, K1)), theta[sl[f"beta{fi}"]].reshape(L - 1, K1)])
            else:
                continue
            ilr = ilr + eff[f.index if rows is None else f.index[rows]]
        if "b" in sl:
            x = self.x if rows is None else self.x[rows]
            ilr = ilr + x[:, None] * theta[sl["b"]]
        c = ilr @ self.V.T
        c = np.exp(c - c.max(axis=1, keepdims=True))
        p = c / c.sum(axis=1, keepdims=True)
        mu_src = theta[sl["mu"]].reshape(K, J) + self.d
        var_src = np.exp(-theta[sl["t"]].reshape(K, J)) + self.dv
        if self.conc is None:
            mean = p @ mu_src
            pvar = (p * p) @ var_src
        else:
            mean = np.empty((n, J))
            pvar = np.empty((n, J))
            for j in range(J):
                w = p * self.conc[:, j]
                w = w / w.sum(axis=1, keepdims=True)
                mean[:, j] = w @ mu_src[:, j]
                pvar[:, j] = (p * p) @ var_src[:, j]  # MixSIAR: process variance uses p^2
        err = self.spec.error
        if err == "resid*process":
            var = pvar * (UNIFORM_MAX * _logistic(theta[sl["eps"]]))
        elif err == "process":
            var = pvar
        else:  # residual only: multivariate normal, full precision matrix L L'
            L = chol_from_theta(theta[sl["rch"]], J)
            X = self.Xn if rows is None else self.Xn[rows]
            rl = (X - mean) @ L
            return -0.5 * J * LOG_2PI + float(np.log(np.diag(L)).sum()) - 0.5 * (rl * rl).sum(axis=1)
        X = self.Xn if rows is None else self.Xn[rows]
        r = X - mean
        return (-0.5 * (LOG_2PI + np.log(var) + r * r / var)).sum(axis=1)

    # ---- initial values --------------------------------------------------
    def initial(self, rng: np.random.Generator) -> np.ndarray:
        th = np.zeros(self.D)
        sl = self.slices
        p0 = rng.dirichlet(np.ones(self.K) * 2.0)
        th[sl["g"]] = p_to_ilr(p0, self.V)
        for fi, f in enumerate(self.spec.factors):
            if f.random:
                th[sl[f"z{fi}"]] = rng.normal(0, 0.3, sl[f"z{fi}"].stop - sl[f"z{fi}"].start)
                th[sl[f"sig{fi}"]] = math.log(0.5 / (UNIFORM_MAX - 0.5)) + rng.normal(0, 0.1, self.K - 1)
            elif len(f.labels) > 1:
                s = sl[f"beta{fi}"]
                th[s] = rng.normal(0, 0.3, s.stop - s.start)
        if "b" in sl:
            th[sl["b"]] = rng.normal(0, 0.3, self.K - 1)
        sd_mu = np.sqrt(self.s2 / self.n[:, None])
        th[sl["mu"]] = (self.m + rng.normal(0, 1, self.m.shape) * sd_mu).ravel()
        th[sl["t"]] = (-np.log(self.s2) + rng.normal(0, 0.1, self.s2.shape)).ravel()
        if "eps" in sl:
            th[sl["eps"]] = math.log(1.0 / (UNIFORM_MAX - 1.0)) + rng.normal(0, 0.1, self.J)
        if "rch" in sl:  # start near unit residual precision on the normalised scale
            th[sl["rch"]] = rng.normal(0, 0.1, self.J * (self.J + 1) // 2)
        return th


# --------------------------------------------------------------------------
# Sampler
# --------------------------------------------------------------------------


def sampler_for(spec: ModelSpec) -> str:
    """NUTS for every model (DIETMIX_SAMPLER=rwm forces the blocked Metropolis sampler)."""
    if os.environ.get("DIETMIX_SAMPLER", "").lower() == "rwm":
        return "rwm"
    return "nuts"


def _run_chain(args):
    spec, n_iter, burn, thin, seed, progress_every = args
    cm = CompiledModel(spec)
    rng = np.random.default_rng(seed)
    theta = cm.initial(rng)
    ll = cm.loglik_fast(theta)
    tries = 0
    while not np.all(np.isfinite(ll)) and tries < 50:  # retry non-finite starts
        theta = cm.initial(rng)
        ll = cm.loglik_fast(theta)
        tries += 1
    if sampler_for(spec) == "nuts":
        from .hmc import nuts_settings, run_nuts
        warm, keep_n, depth = nuts_settings(n_iter, burn, thin)
        draws, st = run_nuts(cm, theta, rng, warm, keep_n, max_depth=depth)
        return draws, st
    ll_sum = float(ll.sum())

    nb = len(cm.blocks)
    dims = [len(b[0]) for b in cm.blocks]
    log_scale = np.array([math.log(2.38 / math.sqrt(d)) for d in dims])
    chol = [np.eye(d) * 0.1 for d in dims]
    # Welford accumulators for adaptive covariance.
    w_n = np.zeros(nb)
    w_mean = [np.zeros(d) for d in dims]
    w_m2 = [np.zeros((d, d)) for d in dims]
    adapt_start = burn // 4
    acc = np.zeros(nb)
    tried = np.zeros(nb)
    n_keep = (n_iter - burn) // thin
    draws = np.empty((n_keep, cm.D))
    keep = 0
    lvl_scale = [np.full(L, math.log(1.0)) for (_, _, L) in cm.level_groups]
    lvl_acc = np.zeros(len(cm.level_groups))
    lvl_tried = np.zeros(len(cm.level_groups))
    for it in range(n_iter):
        adapting = it < burn
        for bi, (idx, rows) in enumerate(cm.blocks):
            prop = theta.copy()
            step = chol[bi] @ rng.standard_normal(dims[bi])
            prop[idx] = theta[idx] + math.exp(log_scale[bi]) * step
            dprior = cm.block_prior(bi, prop) - cm.block_prior(bi, theta)
            if rows is None:
                ll_new = cm.loglik_fast(prop)
                ll_new_sum = float(ll_new.sum())
                delta = ll_new_sum - ll_sum
            else:
                ll_sub = cm.loglik_fast(prop, rows)
                delta = float(ll_sub.sum() - ll[rows].sum())
            log_r = dprior + delta
            if math.isfinite(log_r):
                accept = math.log(rng.random() + 1e-300) < log_r
                a = math.exp(min(0.0, log_r))
            else:
                accept, a = False, 0.0
            if accept:
                theta = prop
                if rows is None:
                    ll, ll_sum = ll_new, ll_new_sum
                else:
                    ll = ll.copy()
                    ll[rows] = ll_sub
                    ll_sum = float(ll.sum())
            tried[bi] += 1
            acc[bi] += accept
            if adapting:
                target = 0.44 if dims[bi] == 1 else 0.234
                gamma = 1.0 / max(1.0, (it + 1) ** 0.6)
                log_scale[bi] += gamma * (a - target) * 2.0
                if it >= adapt_start:
                    x = theta[idx]
                    w_n[bi] += 1
                    dlt = x - w_mean[bi]
                    w_mean[bi] += dlt / w_n[bi]
                    w_m2[bi] += np.outer(dlt, x - w_mean[bi])
                    if (it - adapt_start) % 100 == 99 and w_n[bi] > 2 * dims[bi] + 10:
                        cov = w_m2[bi] / (w_n[bi] - 1)
                        cov = cov + np.eye(dims[bi]) * (1e-6 + 1e-3 * np.mean(np.diag(cov)))
                        try:
                            new = np.linalg.cholesky(cov)
                        except np.linalg.LinAlgError:
                            new = None
                        if new is not None:
                            chol[bi] = new
        # Levels of a random factor are conditionally independent given everything
        # else (each consumer row depends on one level), so all levels take an
        # independent Metropolis step at once.
        for gi, (fi, z0, L) in enumerate(cm.level_groups):
            K1 = cm.K - 1
            index = cm.spec.factors[fi].index
            z = theta[z0:z0 + L * K1].reshape(L, K1)
            zp = z + np.exp(lvl_scale[gi])[:, None] * rng.standard_normal((L, K1))
            prop = theta.copy()
            prop[z0:z0 + L * K1] = zp.ravel()
            ll_new = cm.loglik_fast(prop)
            dll = np.bincount(index, weights=ll_new - ll, minlength=L)
            log_r = dll - 0.5 * ((zp ** 2).sum(1) - (z ** 2).sum(1))
            ok = np.isfinite(log_r)
            accept = ok & (np.log(rng.random(L) + 1e-300) < np.where(ok, log_r, -np.inf))
            z_new = np.where(accept[:, None], zp, z)
            theta = theta.copy()
            theta[z0:z0 + L * K1] = z_new.ravel()
            ll = np.where(accept[index], ll_new, ll)
            ll_sum = float(ll.sum())
            lvl_acc[gi] += accept.mean()
            lvl_tried[gi] += 1
            if adapting:
                a = np.exp(np.minimum(0.0, np.where(ok, log_r, -np.inf)))
                lvl_scale[gi] += (1.0 / max(1.0, (it + 1) ** 0.6)) * (a - 0.3) * 2.0
        if not adapting and (it - burn) % thin == thin - 1 and keep < n_keep:
            draws[keep] = theta
            keep += 1
    rates = (acc / np.maximum(tried, 1)).tolist() + (lvl_acc / np.maximum(lvl_tried, 1)).tolist()
    return draws[:keep], {"accept": float(np.mean(rates)), "block_accept": rates}


@dataclass
class Fit:
    spec: ModelSpec
    model: CompiledModel
    draws: np.ndarray  # (C, S, D)
    run: dict
    acceptance: List[dict]  # per chain: accept (mean), divergent, mean_treedepth, step_size (NUTS)

    @property
    def sampler(self) -> str:
        return sampler_for(self.spec)

    @property
    def divergent(self) -> int:
        return int(sum(a.get("divergent", 0) for a in self.acceptance))

    @property
    def flat(self) -> np.ndarray:
        return self.draws.reshape(-1, self.draws.shape[-1])


def resolve_run(run) -> dict:
    if isinstance(run, str):
        if run not in RUN_PRESETS:
            raise ValueError(f"Unknown run preset {run!r}; choose from {list(RUN_PRESETS)}")
        L, B, T, C = RUN_PRESETS[run]
        return {"name": run, "chainLength": L, "burn": B, "thin": T, "chains": C}
    run = dict(run)
    run.setdefault("name", "custom")
    return run


def fit_model(spec: ModelSpec, run="short", seed: int = 1, n_jobs: Optional[int] = None) -> Fit:
    """Run MCMC chains (in parallel processes when possible)."""
    r = resolve_run(run)
    C = int(r["chains"])
    ss = np.random.SeedSequence(seed)
    seeds = [int(s.generate_state(1)[0]) for s in ss.spawn(C)]
    args = [(spec, int(r["chainLength"]), int(r["burn"]), int(r["thin"]), sd, 0) for sd in seeds]
    if n_jobs is None:
        n_jobs = min(C, os.cpu_count() or 1)
    results = None
    if n_jobs > 1:
        try:
            with ProcessPoolExecutor(max_workers=n_jobs) as ex:
                results = list(ex.map(_run_chain, args))
        except Exception:  # pragma: no cover - platform without fork/spawn
            results = None
    if results is None:
        results = [_run_chain(a) for a in args]
    n_min = min(len(d) for d, _ in results)
    draws = np.stack([d[:n_min] for d, _ in results])
    return Fit(spec=spec, model=CompiledModel(spec), draws=draws, run=r,
               acceptance=[a for _, a in results])


# --------------------------------------------------------------------------
# Posterior quantities
# --------------------------------------------------------------------------


def summarize(x: np.ndarray, quantiles=(0.025, 0.25, 0.5, 0.75, 0.975)) -> dict:
    x = np.asarray(x, float)
    q = np.quantile(x, quantiles)
    out = {"mean": float(x.mean()), "sd": float(x.std(ddof=1))}
    for qq, v in zip(quantiles, q):
        out[f"q{qq * 100:g}"] = float(v)
    return out


class Posterior:
    """Derived proportions, contrasts and predictions from a Fit."""

    def __init__(self, fit: Fit):
        self.fit = fit
        self.cm = fit.model
        self.spec = fit.spec
        C, S, D = fit.draws.shape
        self.C, self.S = C, S
        self.P = self.cm.unpack(fit.flat)
        self.sources = list(self.spec.sources.names)

    # (C*S, K) arrays keyed by label
    def global_p(self) -> np.ndarray:
        return ilr_to_p(self.P["g"], self.cm.V)

    def level_p(self, fi: int) -> Dict[str, np.ndarray]:
        f = self.spec.factors[fi]
        eff = self.P["effects"][fi]
        out = {}
        for lev, lab in enumerate(f.labels):
            ilr = self.P["g"] + eff[:, lev, :]
            if fi == 1 and f.parent is not None:
                ilr = ilr + self.P["effects"][0][:, int(f.parent[lev]), :]
            out[lab] = ilr_to_p(ilr, self.cm.V)
        return out

    def combo_p(self) -> Dict[tuple, np.ndarray]:
        """Proportions for each observed factor-1 x factor-2 combination."""
        if len(self.spec.factors) < 2:
            return {}
        f1, f2 = self.spec.factors
        combos = sorted(set(zip(f1.index.tolist(), f2.index.tolist())))
        out = {}
        for a, b in combos:
            ilr = self.P["g"] + self.P["effects"][0][:, a, :] + self.P["effects"][1][:, b, :]
            out[(f1.labels[a], f2.labels[b])] = ilr_to_p(ilr, self.cm.V)
        return out

    def individual_p(self) -> np.ndarray:
        return ilr_to_p(self.cm.ilr_rows(self.P), self.cm.V)  # (S, N, K)

    def continuous_curve(self, n_grid: int = 60, level: Optional[tuple] = None):
        ce = self.spec.continuous
        if ce is None:
            return None
        grid = np.linspace(ce.values.min(), ce.values.max(), n_grid)
        xs = (grid - ce.center) / ce.scale
        base = self.P["g"]
        if level is not None:
            fi, lev = level
            base = base + self.P["effects"][fi][:, lev, :]
        ilr = base[:, None, :] + self.P["b"][:, None, :] * xs[None, :, None]
        return grid, ilr_to_p(ilr, self.cm.V)  # (S, G, K)

    def continuous_at(self, value: float, level: Optional[tuple] = None) -> np.ndarray:
        ce = self.spec.continuous
        xs = (value - ce.center) / ce.scale
        base = self.P["g"]
        if level is not None:
            fi, lev = level
            base = base + self.P["effects"][fi][:, lev, :]
        return ilr_to_p(base + self.P["b"] * xs, self.cm.V)

    def pointwise_loglik(self, chunk: int = 500) -> np.ndarray:
        """(C*S, N) log-likelihood on the original tracer scale (for LOO/WAIC)."""
        S = self.C * self.S
        out = np.empty((S, self.spec.N))
        jac = float(np.log(self.cm.scale).sum())
        for a in range(0, S, chunk):
            Pa = {k: (v[a:a + chunk] if isinstance(v, np.ndarray) else v) for k, v in self.P.items()}
            Pa["effects"] = [e[a:a + chunk] for e in self.P["effects"]]
            out[a:a + chunk] = self.cm.loglik_rows(Pa) - jac
        return out

    def predictive(self, rng=None, chunk: int = 500):
        """Posterior predictive mean and 95% interval per consumer (original scale)."""
        rng = rng or np.random.default_rng(0)
        p = self.individual_p()
        mean, var = self.cm.moments(self.P, p)
        sim = mean + rng.standard_normal(mean.shape) * np.sqrt(var)
        sim = sim * self.cm.scale + self.cm.center
        return {
            "median": np.median(sim, axis=0),
            "lo": np.quantile(sim, 0.025, axis=0),
            "hi": np.quantile(sim, 0.975, axis=0),
        }


def contrasts(named: Dict[str, np.ndarray], sources: Sequence[str]) -> List[dict]:
    """Pairwise posterior differences p_a - p_b with P(p_a > p_b)."""
    labels = list(named)
    rows = []
    for i in range(len(labels)):
        for j in range(i + 1, len(labels)):
            a, b = labels[i], labels[j]
            d = named[a] - named[b]
            for k, s in enumerate(sources):
                sm = summarize(d[:, k])
                rows.append({
                    "level_a": a, "level_b": b, "source": s,
                    "diff_median": sm["q50"], "diff_lo": sm["q2.5"], "diff_hi": sm["q97.5"],
                    "prob_a_gt_b": float((d[:, k] > 0).mean()),
                })
    return rows


def combine_draws(p: np.ndarray, sources: Sequence[str], groups: Dict[str, Sequence[str]]):
    """combine_sources(): sum proportions a posteriori (draw by draw)."""
    names = list(groups)
    out = np.zeros(p.shape[:-1] + (len(names),))
    for gi, g in enumerate(names):
        for s in groups[g]:
            out[..., gi] += p[..., list(sources).index(s)]
    return names, out


def aggregated_prior_alpha(alpha: Sequence[float], sources: Sequence[str],
                           groups: Dict[str, Sequence[str]]) -> List[float]:
    return [float(sum(alpha[list(sources).index(s)] for s in groups[g])) for g in groups]
