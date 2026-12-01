"""numpy/scipy counterparts of the simple local models of the R `forecast` package (no third-party forecasting library).

The aim is the SAME algorithm as R (not merely a similar model):
  * `ses`   : forecast::ses  -> ets(y, "ANN", opt.crit = "mse"); alpha in [1e-4, 0.9999], free initial level.
              For a given alpha the SSE is quadratic in the initial level, so the level has a CLOSED FORM;
              alpha is found by a one-dimensional search (coarse grid + bounded Brent). R's Nelder-Mead can stop near
              the optimum, so the results agree up to very small differences (~1e-4 relative).
  * `theta` : forecast::thetaf -> seasonality test (ACF, 90 %), multiplicative classical decomposition (decompose),
              SES + half-slope drift, reseasonalisation.
  * `naive`, `snaive`.
The seasonal frequency is `floor(max(period))`, like R's `msts` (see `r_frequency`).

Kaynaklar: Hyndman & Athanasopoulos (2021) FPP3; Hyndman & Billah (2003) Theta; Assimakopoulos & Nikolopoulos (2000).
"""
from __future__ import annotations

import math
from typing import Sequence

import numpy as np
from scipy.optimize import minimize_scalar
from scipy.signal import lfilter
from scipy.stats import norm

ALPHA_LO, ALPHA_HI = 1e-4, 0.9999


def r_frequency(seasonality: Sequence[float] | float) -> int:
    """Frame frequency of `forecast::msts`: floor(max(periods)); at least 1."""
    vals = [float(seasonality)] if np.ndim(seasonality) == 0 else [float(s) for s in seasonality]
    return max(1, int(math.floor(max(vals))))


# ------------------------------------------------------------------------------------------------
def naive(y: np.ndarray, h: int) -> np.ndarray:
    return np.full(h, float(y[-1]))


def snaive(y: np.ndarray, h: int, m: int) -> np.ndarray:
    """Seasonal naive; falls back to naive when the series is shorter than m (R may fail there; here an explicit rule)."""
    n = len(y)
    m = m if (m >= 1 and n >= m) else 1
    return y[n - m + (np.arange(h) % m)].astype(np.float64)


# ------------------------------------------------------------------------------------------------
# SES
# ------------------------------------------------------------------------------------------------
def _ses_profile(y: np.ndarray, alpha: float) -> tuple[float, float, float]:
    """(SSE, l0*, last level l_n) for a given alpha. State: l_t = l_{t-1} + alpha*(y_t - l_{t-1})."""
    n = len(y)
    b = lfilter([alpha], [1.0, -(1.0 - alpha)], y)           # level with l0 = 0
    b_prev = np.concatenate(([0.0], b[:-1]))
    u = y - b_prev
    a = (1.0 - alpha) ** np.arange(n)                        # coefficient of l0 in e_t: a_{t-1}
    denom = float(a @ a)
    l0 = float(a @ u) / denom
    e = u - a * l0
    sse = float(e @ e)
    level_n = (1.0 - alpha) ** n * l0 + float(b[-1])
    return sse, l0, level_n


def ses_fit(y: np.ndarray) -> tuple[float, float]:
    """(alpha, last level). On a constant series alpha = ALPHA_HI (R's objective is flat there too)."""
    y = np.asarray(y, dtype=np.float64)
    if len(y) < 2 or float(np.ptp(y)) == 0.0:
        return ALPHA_HI, float(y[-1])
    grid = np.linspace(ALPHA_LO, ALPHA_HI, 60)
    sses = np.array([_ses_profile(y, a)[0] for a in grid])
    i = int(np.argmin(sses))
    lo, hi = grid[max(i - 1, 0)], grid[min(i + 1, len(grid) - 1)]
    res = minimize_scalar(lambda a: _ses_profile(y, a)[0], bounds=(lo, hi), method="bounded", options={"xatol": 1e-10})
    alpha = float(res.x)
    if _ses_profile(y, alpha)[0] > sses[i]:                  # keep the grid point if bounded Brent made it worse
        alpha = float(grid[i])
    return alpha, _ses_profile(y, alpha)[2]


def ses_forecast(y: np.ndarray, h: int) -> np.ndarray:
    _, level = ses_fit(y)
    return np.full(h, level)


# ------------------------------------------------------------------------------------------------
# Theta (forecast::thetaf)
# ------------------------------------------------------------------------------------------------
def _acf(x: np.ndarray, nlags: int) -> np.ndarray:
    """R `acf(type = "correlation")`: mean removed, denominator n (biased), lags 1..nlags."""
    n = len(x)
    d = x - x.mean()
    c0 = float(d @ d)
    return np.array([float(d[: n - k] @ d[k:]) / c0 for k in range(1, nlags + 1)])


def _decompose_multiplicative(x: np.ndarray, m: int) -> np.ndarray:
    """R `decompose(x, "multiplicative")$seasonal` (the ts starts at season position 1)."""
    n = len(x)
    if m % 2 == 0:
        filt = np.concatenate(([0.5], np.ones(m - 1), [0.5])) / m
    else:
        filt = np.ones(m) / m
    k = len(filt)
    half = k // 2
    trend = np.full(n, np.nan)
    conv = np.convolve(x, filt[::-1], mode="valid")           # R filter(sides=2): centred, NA at the ends
    trend[half: half + len(conv)] = conv
    season = x / trend
    figure = np.empty(m)
    for i in range(m):
        vals = season[i::m]
        vals = vals[~np.isnan(vals)]
        figure[i] = vals.mean() if len(vals) else np.nan
    figure = figure / np.nanmean(figure)
    return np.resize(figure, n)


def theta_forecast(y: np.ndarray, h: int, m: int) -> np.ndarray:
    """forecast::thetaf. `m` = frame frequency (r_frequency)."""
    x = np.asarray(y, dtype=np.float64)
    n = len(x)
    seasonal = False
    if m > 1 and float(np.ptp(x)) != 0.0 and n > 2 * m:
        r = _acf(x, m)
        stat = math.sqrt((1.0 + 2.0 * float(np.sum(r[:-1] ** 2))) / n)
        seasonal = abs(r[-1]) / stat > norm.ppf(0.95)
    seas = None
    if seasonal:
        seas = _decompose_multiplicative(x, m)
        if np.any(np.abs(seas) < 1e-10) or np.any(np.isnan(seas)):
            seas = None                                       # R: warning + non-seasonal Theta
        else:
            x = x / seas
    alpha, level = ses_fit(x)
    t = np.arange(n, dtype=np.float64)
    slope = float(np.polyfit(t, x, 1)[0]) if n > 1 else 0.0  # slope of lsfit(0:(n-1), x)
    alpha = max(1e-10, alpha)
    f = level + (slope / 2.0) * (np.arange(h) + (1.0 - (1.0 - alpha) ** n) / alpha)
    if seas is not None:
        last = seas[n - m:]                                   # last full season, repeated so that the phase stays right
        f = f * np.resize(last, h)
    return f


# ------------------------------------------------------------------------------------------------
# M3/M4 benchmark methods (2026-11-22): drift, Naive2, Comb S-H-D
#   Source: the official benchmark code of the M4 competition (Makridakis, Spiliotis & Assimakopoulos, 2020, IJF 36(1));
#   `rwf(drift = TRUE)` (Hyndman & Athanasopoulos, FPP3). Holt / damped Holt: same model as forecast::holt
#   (ets "AAN"/"AAdN", opt.crit = "mse", R bounds). Checked against R forecast 9.0.2 (tests/test_golden_m4_benchmarks.py):
#   Naive2 identical; Comb S-H-D within 0.4% in mean SMAPE/MASE, with an in-sample fit at least as good as R's on every series.
# ------------------------------------------------------------------------------------------------
def drift(y: np.ndarray, h: int) -> np.ndarray:
    """Random walk with drift: y_T + k (y_T - y_1)/(T - 1), k = 1..h (forecast::rwf(drift = TRUE))."""
    y = np.asarray(y, dtype=np.float64)
    n = len(y)
    slope = (y[-1] - y[0]) / (n - 1) if n > 1 else 0.0
    return y[-1] + slope * np.arange(1, h + 1, dtype=np.float64)


def m4_seasonality_test(x: np.ndarray, m: int) -> bool:
    """`SeasonalityTest` of the M4 benchmark code: 90 % (t = 1.645), n >= 3m, ACF with R `acf()`'s default lag.max.

    R: xacf <- acf(x)$acf[-1]; clim <- 1.645/sqrt(n) * sqrt(cumsum(c(1, 2*xacf^2))); abs(xacf[m]) > clim[m].
    When m exceeds R's default lag.max (floor(10 log10 n)), xacf[m] is NA -> treated as non-seasonal."""
    x = np.asarray(x, dtype=np.float64)
    n = len(x)
    if m <= 1 or n < 3 * m or float(np.ptp(x)) == 0.0:
        return False
    lag_max = min(int(math.floor(10.0 * math.log10(n))), n - 1)
    if m > lag_max:
        return False
    r = _acf(x, lag_max)
    clim = 1.645 / math.sqrt(n) * math.sqrt(1.0 + 2.0 * float(np.sum(r[: m - 1] ** 2)))
    return bool(abs(r[m - 1]) > clim)


def _m4_deseasonalise(y: np.ndarray, m: int, h: int) -> tuple[np.ndarray, np.ndarray]:
    """(seasonally adjusted series, seasonal indices for the horizon). Indices are 1 when non-seasonal or undefined."""
    x = np.asarray(y, dtype=np.float64)
    if m4_seasonality_test(x, m):
        seas = _decompose_multiplicative(x, m)
        if np.all(np.isfinite(seas)) and not np.any(np.abs(seas) < 1e-10):
            return x / seas, np.resize(seas[len(x) - m:], h)
    return x, np.ones(h)


def naive2(y: np.ndarray, h: int, m: int) -> np.ndarray:
    """M4 Naive2: multiplicative classical decomposition if the seasonality test passes, naive, reseasonalisation."""
    x, si = _m4_deseasonalise(y, m, h)
    return naive(x, h) * si


def _holt_profile(y: np.ndarray, alpha: float, beta: float, phi: float) -> tuple[float, float, float]:
    """For fixed (alpha, beta, phi): (SSE, l0*, b0*) with the initial level/trend solved in closed form.

    Error-correction form: f_t = l + phi*b; e_t = y_t - f_t; l <- f_t + alpha*e_t; b <- phi*b + beta*e_t.
    The one-step errors are linear in y and in the initial state x0 = (l0, b0):
      e = H(z) y - C x0,  H(z) = (1 - z)(1 - phi z) / (1 - tr(F) z + det(F) z^2),  F = D - g w',
    with D = [[1, phi], [0, phi]], g = (alpha, beta), w = (1, phi). Column j of C is w' F^(t-1) e_j, an AR(2) sequence
    with the same denominator. So each SSE evaluation is three linear filters and a 2x2 least-squares solve,
    instead of optimising l0 and b0 numerically next to the smoothing parameters (which got stuck; see VALIDATION)."""
    F11, F12 = 1.0 - alpha, phi - alpha * phi
    F21, F22 = -beta, phi - beta * phi
    tr, det = F11 + F22, F11 * F22 - F12 * F21
    den = np.array([1.0, -tr, det])
    e0 = lfilter([1.0, -(1.0 + phi), phi], den, y)
    n = len(y)
    imp = np.zeros(n)
    imp[0] = 1.0
    cols = []
    for v1, v2 in ((1.0, 0.0), (0.0, 1.0)):
        a1 = v1 + phi * v2                                   # w'v
        Fv1, Fv2 = F11 * v1 + F12 * v2, F21 * v1 + F22 * v2
        a2 = Fv1 + phi * Fv2                                 # w'Fv
        cols.append(lfilter([a1, a2 - tr * a1], den, imp))
    C = np.column_stack(cols)
    if not (np.all(np.isfinite(e0)) and np.all(np.isfinite(C))):
        return np.inf, 0.0, 0.0
    x0, *_ = np.linalg.lstsq(C, e0, rcond=None)
    r = e0 - C @ x0
    return float(r @ r), float(x0[0]), float(x0[1])


def holt_forecast(y: np.ndarray, h: int, damped: bool = False) -> np.ndarray:
    """Holt linear trend (damped=True: damped trend), least squares (forecast::holt -> ets("AAN", opt.crit = "mse")).

    Bounds as in R ets: alpha in [1e-4, 0.9999], beta in [1e-4, alpha], phi in [0.8, 0.98]. The initial level and trend
    are solved exactly for every parameter value (`_holt_profile`); beta is searched as alpha * u, u in [0, 1], so the
    beta <= alpha constraint needs no penalty. A coarse grid picks the start, then bounded L-BFGS-B refines it."""
    from scipy.optimize import minimize

    y = np.asarray(y, dtype=np.float64)
    n = len(y)
    if n < 3 or float(np.ptp(y)) == 0.0:
        return drift(y, h) if n > 1 else naive(y, h)

    def unpack(p):
        alpha = float(np.clip(p[0], ALPHA_LO, ALPHA_HI))
        beta = float(np.clip(alpha * p[1], ALPHA_LO, alpha))
        phi = float(p[2]) if damped else 1.0
        return alpha, beta, phi

    def obj(p):
        return _holt_profile(y, *unpack(p))[0]

    alphas = (0.01, 0.05, 0.15, 0.3, 0.5, 0.8, 0.98)
    us = (0.001, 0.02, 0.1, 0.4, 0.9)
    phis = (0.8, 0.9, 0.98) if damped else (1.0,)
    grid = [(a, u, ph) for a in alphas for u in us for ph in phis]
    vals = [obj(g) for g in grid]
    order = np.argsort(vals)[:3]
    bounds = [(ALPHA_LO, ALPHA_HI), (0.0, 1.0)] + ([(0.8, 0.98)] if damped else [(1.0, 1.0)])
    best_p, best_v = grid[order[0]], vals[order[0]]
    for i in order:
        res = minimize(obj, np.array(grid[i], dtype=float), method="L-BFGS-B", bounds=bounds)
        if res.fun < best_v:
            best_p, best_v = res.x, float(res.fun)
    alpha, beta, phi = unpack(best_p)
    _, l, b = _holt_profile(y, alpha, beta, phi)
    for yt in y:                                             # final state
        f = l + phi * b
        e = yt - f
        l, b = f + alpha * e, phi * b + beta * e
    steps = np.cumsum(phi ** np.arange(1, h + 1)) if damped else np.arange(1, h + 1, dtype=np.float64)
    return l + steps * b


def comb_shd(y: np.ndarray, h: int, m: int) -> np.ndarray:
    """M4 'Comb' benchmark: seasonal adjustment as Naive2; mean of SES, Holt and damped Holt; reseasonalisation."""
    x, si = _m4_deseasonalise(y, m, h)
    f = (ses_forecast(x, h) + holt_forecast(x, h, False) + holt_forecast(x, h, True)) / 3.0
    return f * si


# ------------------------------------------------------------------------------------------------
# Fourier terms (forecast::fourier): external regressors for DHR-ARIMA
# ------------------------------------------------------------------------------------------------
def fourier_terms(n: int, periods: Sequence[float], K: int | Sequence[int], h: int | None = None) -> np.ndarray:
    """The terms of R `fourier(x, K, h)`: sin(2πk t/m) and cos(2πk t/m) for every period and k = 1..K;
    t = 1..n (with h, n+1..n+h for the future). The column order does not affect the regression.
    """
    periods = [float(p) for p in periods]
    Ks = [int(K)] * len(periods) if np.ndim(K) == 0 else [int(k) for k in K]
    if len(Ks) != len(periods):
        raise ValueError("K must have as many entries as there are seasonal periods (or be a scalar).")
    t = np.arange(1, n + 1, dtype=np.float64) if h is None else np.arange(n + 1, n + h + 1, dtype=np.float64)
    cols = []
    for p, k in zip(periods, Ks):
        if 2 * k > p:
            raise ValueError(f"K = {k} is too large: 2K <= period ({p}) is required.")
        for j in range(1, k + 1):
            cols.append(np.sin(2 * np.pi * j * t / p))
            cols.append(np.cos(2 * np.pi * j * t / p))
    return np.column_stack(cols) if cols else np.empty((len(t), 0))
