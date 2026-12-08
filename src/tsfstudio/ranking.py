"""Ranking of models and the reliability of the ranking (2026-11-22).

Input: an error table with row = series (or task) and column = model (smaller = better). A metric column of the
`Errors_Per_Series` sheet of several runs, put side by side, gives this shape (`errors_from_runs`).

  mean_ranks        rank per series (ties get the mean rank), averaged
  friedman          Friedman ki-kare testi (eksiksiz bloklar)
  nemenyi_cd        Nemenyi critical difference CD = q_α √(k(k+1)/(6N))  (Demšar 2006)
  avg_rel_mae       AvgRelMAE: (weighted) geometric mean of the relative MAEs (Davydenko & Fildes 2013)
  owa               M4 OWA: ½(sMAPE/sMAPE_Naive2 + MASE/MASE_Naive2), over dataset means (Makridakis et al. 2020)
  rank_stability    bootstrap over series: each model's probability of ranking first and of being in the top k, and
                    the distribution of Kendall's τ with the full ranking

Note: SMAPE is kept as a ratio (0-2) in this package; in OWA numerator and denominator share the unit, so the result is unaffected.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np
import pandas as pd
from scipy import stats


def _complete(errors: pd.DataFrame) -> pd.DataFrame:
    """Rows that are finite for every model (complete blocks). An error when none is left."""
    e = errors.astype(float)
    ok = np.isfinite(e.to_numpy()).all(axis=1)
    out = e.loc[ok]
    if out.empty:
        raise ValueError("No series has a finite error for every model (no complete blocks).")
    return out


def mean_ranks(errors: pd.DataFrame) -> pd.Series:
    """Mean rank (1 = best), over complete blocks only. Returned in ascending order."""
    e = _complete(errors)
    r = e.rank(axis=1, method="average")
    return r.mean(axis=0).sort_values()


@dataclass
class FriedmanResult:
    statistic: float
    p_value: float
    n_blocks: int
    n_models: int
    n_dropped: int


def friedman(errors: pd.DataFrame) -> FriedmanResult:
    e = _complete(errors)
    if e.shape[1] < 3:
        raise ValueError("The Friedman test needs at least three models.")
    stat, p = stats.friedmanchisquare(*[e[c].to_numpy() for c in e.columns])
    return FriedmanResult(float(stat), float(p), int(e.shape[0]), int(e.shape[1]), int(len(errors) - len(e)))


def nemenyi_cd(k: int, n: int, alpha: float = 0.05) -> float:
    """Nemenyi critical difference. q_α = upper α point of the studentized range distribution (k, ∞) / √2 (Demšar 2006, Table 5)."""
    if k < 2 or n < 1:
        raise ValueError("k >= 2 and n >= 1 are required")
    q = float(stats.studentized_range.ppf(1.0 - alpha, k, np.inf)) / np.sqrt(2.0)
    return q * np.sqrt(k * (k + 1) / (6.0 * n))


def avg_rel_mae(mae: pd.DataFrame, benchmark: str, weights: Sequence[float] | None = None) -> pd.Series:
    """AvgRelMAE_j = exp(Σ_i w_i ln(MAE_ij / MAE_i,bench) / Σ_i w_i). w_i = the series' horizon length (equal if not given).

    A series whose benchmark MAE is 0 or that is not finite for some model is left out. < 1: better than the benchmark."""
    if benchmark not in mae.columns:
        raise ValueError(f"benchmark '{benchmark}' is not a column")
    m = mae.astype(float)
    w = np.ones(len(m)) if weights is None else np.asarray(weights, dtype=float)
    b = m[benchmark].to_numpy()
    ok = np.isfinite(m.to_numpy()).all(axis=1) & (b > 0) & (m.to_numpy() > 0).all(axis=1)
    if not ok.any():
        raise ValueError("No usable series for AvgRelMAE.")
    lr = np.log(m.to_numpy()[ok] / b[ok, None])
    return pd.Series(np.exp((w[ok, None] * lr).sum(axis=0) / w[ok].sum()), index=m.columns).sort_values()


def owa(smape: pd.Series | dict, mase: pd.Series | dict, naive2: str = "naive2") -> pd.Series:
    """M4 OWA. `smape`, `mase`: model -> dataset mean. Naive2 = 1."""
    s, q = pd.Series(smape, dtype=float), pd.Series(mase, dtype=float)
    if naive2 not in s or naive2 not in q:
        raise ValueError(f"'{naive2}' must be present in both smape and mase")
    return (0.5 * (s / s[naive2] + q / q[naive2])).sort_values()


@dataclass
class StabilityResult:
    p_first: pd.Series          # P(model ranks first)
    p_top_k: pd.Series          # P(the model is in the first k)
    mean_rank_ci: pd.DataFrame  # 2.5 / 50 / 97.5 % percentiles of the mean rank
    kendall_tau: np.ndarray     # τ between each bootstrap ranking and the full ranking
    k: int
    n_boot: int


def rank_stability(errors: pd.DataFrame, n_boot: int = 1000, top_k: int = 3, seed: int = 1) -> StabilityResult:
    """Resamples the series (blocks) with replacement; in each sample the models are ranked by mean rank."""
    e = _complete(errors)
    r = e.rank(axis=1, method="average").to_numpy()
    models = list(e.columns)
    n, k = r.shape
    full = r.mean(axis=0)
    rng = np.random.default_rng(seed)
    firsts = np.zeros(k)
    topk = np.zeros(k)
    means = np.empty((n_boot, k))
    taus = np.empty(n_boot)
    kk = min(top_k, k)
    for b in range(n_boot):
        mr = r[rng.integers(0, n, n)].mean(axis=0)
        means[b] = mr
        # Ties share the credit instead of going to whichever model comes first in the column order
        # (e.g. naive and naive2 are identical when Naive2 finds no seasonality).
        best = np.isclose(mr, mr.min(), rtol=0, atol=1e-12)
        firsts[best] += 1.0 / best.sum()
        cut = np.sort(mr)[kk - 1]
        above = mr < cut - 1e-12
        at = np.isclose(mr, cut, rtol=0, atol=1e-12)
        topk[above] += 1.0
        topk[at] += (kk - above.sum()) / at.sum()
        taus[b] = stats.kendalltau(full, mr).statistic
    ci = pd.DataFrame(np.percentile(means, [2.5, 50, 97.5], axis=0).T, index=models, columns=["p2.5", "p50", "p97.5"])
    return StabilityResult(pd.Series(firsts / n_boot, index=models).sort_values(ascending=False),
                           pd.Series(topk / n_boot, index=models).sort_values(ascending=False),
                           ci.sort_values("p50"), taus, top_k, n_boot)


def errors_from_runs(run_dirs: dict[str, str], metric: str) -> pd.DataFrame:
    """Series x model table from run folders (`metrics.xlsx` -> Errors_Per_Series). Key: the model name shown as the column."""
    from pathlib import Path

    cols = {}
    for name, d in run_dirs.items():
        df = pd.read_excel(Path(d) / "metrics.xlsx", sheet_name="Errors_Per_Series").set_index("series_name")
        if metric not in df.columns:
            raise ValueError(f"{d}: metric '{metric}' not found (available: {list(df.columns)})")
        cols[name] = df[metric]
    return pd.DataFrame(cols)
