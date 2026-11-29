"""Local models on statsforecast: ets, arima, tbats, dhr_arima (Python counterparts of the R `forecast` package).

The adapters follow the statsforecast API; they are checked with `python -m tsfstudio doctor` and
`python -m tsfstudio golden` (docs/VALIDATION.md). When a model fails, that series falls back to SNaive, as in R, and
the fallback is counted.

Deliberate mappings that reproduce R's behaviour (source: the R `forecast` documentation):
  * ets   : R `ets()` ignores seasonality when the frequency is > 24 (with a warning) -> season_length = 1.
  * arima : R `auto.arima(lambda = 0)` (log transform, needs y > 0) -> else `auto.arima()` -> else non-seasonal.
            R defaults: allowdrift = TRUE, approximation = (n > 150 or frequency > 12), stepwise = TRUE.
  * dhr_arima: Fourier terms (K = 1, as in the original code) as external regressors, non-seasonal auto.arima.
statsforecast keyword arguments that change between versions are filtered against the signature by `make_model`;
dropped keys are collected in `DROPPED` (reported by doctor), never ignored silently.
"""
from __future__ import annotations

import inspect
import warnings
from typing import Sequence

import numpy as np

from .py_models import fourier_terms, snaive  # noqa: F401  (snaive: fallback)

DROPPED: set[str] = set()
ARIMA_MAX_SEASON_DEFAULT = 200      # above this a seasonal ARIMA is impractical; falls back to non-seasonal (R has limits too)


def sf_available() -> bool:
    try:
        import statsforecast  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def sf_version() -> str | None:
    try:
        import statsforecast
        return getattr(statsforecast, "__version__", "?")
    except Exception:  # noqa: BLE001
        return None


def has_model(name: str) -> bool:
    try:
        import statsforecast.models as M
        return hasattr(M, name)
    except Exception:  # noqa: BLE001
        return False


def make_model(cls, _strict: bool = False, **kw):
    """Instantiates the class with only the keyword arguments it accepts; the dropped ones are written to DROPPED.

    `_strict=True` (newer models that carry user parameters): an unknown key is not dropped silently but raises,
    otherwise the user's value would be ignored and the library default used instead."""
    try:
        params = set(inspect.signature(cls.__init__).parameters)
    except (TypeError, ValueError):
        params = set(kw)
    ok = {k: v for k, v in kw.items() if k in params}
    dropped = [k for k in kw if k not in params]
    for k in dropped:
        DROPPED.add(f"{cls.__name__}.{k}")
    if _strict and dropped:
        raise TypeError(f"{cls.__name__}: this statsforecast version does not recognise the key(s) {', '.join(dropped)}")
    try:
        return cls(**ok)
    except TypeError as exc:
        if dropped:
            raise TypeError(f"{cls.__name__}: this statsforecast version does not recognise the key(s) {', '.join(dropped)}; {exc}") from exc
        raise


def _mean(out) -> np.ndarray:
    m = out["mean"] if isinstance(out, dict) else out
    return np.asarray(m, dtype=np.float64).reshape(-1)


# ------------------------------------------------------------------------------------------------
class AdapterNote(UserWarning):
    """A silent adaptation the user must be told about (e.g. seasonality dropped). The engine catches these and counts
    them in `EngineResult.notes`; they are not printed."""


def note(msg: str) -> None:
    warnings.warn(AdapterNote(msg), stacklevel=2)


def _zzhw_sse(x: np.ndarray, alpha: float, beta: float, trend: bool):
    """forecast:::zzhw() without seasonality: (SSE, residuals, final level, final trend)."""
    level, b = float(x[0]), (float(x[1] - x[0]) if trend else 0.0)
    beta = beta if trend else 0.0
    res = np.empty(len(x))
    for i, xi in enumerate(x):
        fit = level + b
        res[i] = xi - fit
        new_level = fit + alpha * (xi - fit)
        b = beta * (new_level - level) + (1 - beta) * b
        level = new_level
    return float(np.sum(res ** 2)), res, level, b


def ets_small(y: np.ndarray) -> dict:
    """R ets()'s small-sample branch (n <= npars + 4): HoltWintersZZ SES and Holt fitted by L-BFGS-B on the SSE in
    [0, 1] (scipy's L-BFGS-B here, R's own in the C++ engine), the one with the smaller sigma2 kept."""
    from scipy.optimize import minimize
    y = np.asarray(y, dtype=np.float64)
    fits = []
    for trend in (True, False):
        if trend and len(y) < 2:
            continue
        x0 = [0.2, 0.02] if trend else [0.2]
        fn = lambda p: _zzhw_sse(y, p[0], p[1] if trend else 0.0, trend)[0]   # noqa: E731
        sol = minimize(fn, x0, method="L-BFGS-B", bounds=[(0.0, 1.0)] * len(x0))
        a, b = float(sol.x[0]), (float(sol.x[1]) if trend else 0.0)
        sse, res, lev, tr = _zzhw_sse(y, a, b, trend)
        fits.append({"trend": trend, "alpha": a, "beta": b, "sigma2": float(np.mean(res ** 2)), "level": lev, "slope": tr,
                     "init": (float(y[0]), float(y[1] - y[0]) if trend else 0.0)})
    if len(fits) == 1:
        return fits[0]
    holt, ses = fits
    return holt if holt["sigma2"] < ses["sigma2"] else ses


def forecast_ets(y: np.ndarray, h: int, m: int) -> np.ndarray:
    from statsforecast.models import AutoETS
    sl = m if m <= 24 else 1
    if sl != m:
        note(f"ets: seasonality was not used because the period {m} > 24 (same rule as R ets()).")
    try:
        return _mean(make_model(AutoETS, season_length=sl, model="ZZZ").forecast(y=y, h=h))
    except NotImplementedError:                                # statsforecast: "tiny datasets"
        f = ets_small(y)
        return f["level"] + f["slope"] * np.arange(1, h + 1)


def _arima(y: np.ndarray, h: int, season_length: int, n_for_approx: int, freq: int) -> np.ndarray:
    from statsforecast.models import AutoARIMA
    mdl = make_model(AutoARIMA, season_length=season_length, allowdrift=True, stepwise=True,
                     approximation=bool(n_for_approx > 150 or freq > 12))
    return _mean(mdl.forecast(y=y, h=h))


def forecast_arima(y: np.ndarray, h: int, m: int, max_season: int = ARIMA_MAX_SEASON_DEFAULT) -> np.ndarray:
    """R's chain: log (lambda=0) -> raw -> non-seasonal. When a step fails, the next one is tried."""
    sl = m if m <= max_season else 1
    errors: list[str] = []
    if float(np.min(y)) > 0:
        try:
            return np.exp(_arima(np.log(y), h, sl, len(y), m))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"log: {exc}")
    try:
        return _arima(y, h, sl, len(y), m)
    except Exception as exc:  # noqa: BLE001
        errors.append(f"raw: {exc}")
    try:
        return _arima(y, h, 1, len(y), m)
    except Exception as exc:  # noqa: BLE001
        errors.append(f"non-seasonal: {exc}")
        raise RuntimeError("; ".join(errors)) from exc


def forecast_dhr_arima(y: np.ndarray, h: int, periods: Sequence[float], K=1) -> np.ndarray:
    """Dynamic harmonic regression: Fourier terms as external regressors, non-seasonal auto.arima.

    The original R call uses a scalar K = 1. On a multi-seasonal `msts`, R's `fourier()` can fail depending on the
    version and send the series silently to SNaive; here the scalar K is applied to every period (terms instead of an
    error). A deliberate difference (docs/CHANGES_R.md).
    """
    from statsforecast.models import AutoARIMA
    n = len(y)
    X = fourier_terms(n, periods, K)
    Xf = fourier_terms(n, periods, K, h=h)
    mdl = make_model(AutoARIMA, season_length=1, allowdrift=True, stepwise=True, approximation=bool(n > 150))
    return _mean(mdl.forecast(y=y, h=h, X=X, X_future=Xf))


def forecast_arima_xreg(y: np.ndarray, h: int, m: int, xreg: np.ndarray, max_season: int = ARIMA_MAX_SEASON_DEFAULT) -> np.ndarray:
    """Regression with ARIMA errors on the user's external regressors (R: auto.arima(y, xreg = X), forecast(xreg = X_f)),
    statsforecast AutoARIMA with X / X_future. `xreg` holds the training rows followed by the h rows of the horizon.

    Regressors that are constant over the training part carry no information for the fit and make the regression
    singular; they are left out (with a note). Chain: seasonal ARIMA errors, then non-seasonal when that fails. No log
    transform (R's default lambda = NULL)."""
    from statsforecast.models import AutoARIMA
    n = len(y)
    X = np.asarray(xreg, dtype=np.float64)
    if X.shape[0] != n + h:
        raise ValueError(f"the regressor matrix has {X.shape[0]} rows, expected {n + h}")
    keep = np.ptp(X[:n], axis=0) > 0
    if not keep.all():
        note(f"arima_xreg: {int((~keep).sum())} regressor(s) constant over the training part were left out.")
    if not keep.any():
        raise ValueError("every regressor is constant over the training part")
    Xtr, Xf = X[:n, keep], X[n:, keep]
    sl = m if m <= max_season else 1
    errors: list[str] = []
    for season in ((sl, 1) if sl > 1 else (1,)):
        try:
            mdl = make_model(AutoARIMA, season_length=season, allowdrift=True, stepwise=True,
                             approximation=bool(n > 150 or m > 12))
            return _mean(mdl.forecast(y=y, h=h, X=Xtr, X_future=Xf))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"season {season}: {exc}")
    raise RuntimeError("; ".join(errors))


def forecast_tbats(y: np.ndarray, h: int, periods: Sequence[float]) -> np.ndarray:
    """statsforecast `AutoTBATS(season_length: int | list[int], use_boxcox=None, use_trend=None, use_damped_trend=None,
    use_arma_errors=True)`. The defaults are R `tbats()`'s (Box-Cox, trend and damped trend are tried, ARMA errors on,
    selection by AIC). Per the documentation the periods are INTEGERS; R's real-valued periods (e.g. 365.25) are rounded
    to the nearest integer, a deliberate difference (docs/CHANGES_R.md) whose effect the golden comparison measures.
    (Note: the first version passed the parameter as `seasonal_periods`, it was filtered out and every series fell back.)"""
    from statsforecast.models import AutoTBATS
    sl = [max(int(round(float(p))), 1) for p in periods]
    mdl = make_model(AutoTBATS, season_length=sl if len(sl) > 1 else sl[0])
    return _mean(mdl.forecast(y=y, h=h))


# ------------------------------------------------------------------------------------------------
# Phase C3: further ready-made statsforecast models (owner's decision 2026-11-04: "A + B").
#   A) intermittent demand: croston_classic, croston_sba, croston_optimized, tsb, adida, imapa
#   B) ek klasik      : auto_theta, auto_ces, holt_winters, mstl, auto_mfles
# These are NOT translations of R models but statsforecast's own. Without an R counterpart they cannot be checked by
# `golden`; the checks are `doctor` (runs, finite, fallbacks) and the results on the user's own data.
# Signatures checked against the official documentation: CrostonClassic/CrostonOptimized/ADIDA(alias, prediction_intervals),
# AutoTheta(season_length, decomposition_type, model), AutoCES(season_length, model), HoltWinters(season_length, error_type),
# AutoMFLES(test_size [ZORUNLU], season_length, n_windows, config, step_size, metric). CrostonSBA, TSB(alpha_d, alpha_p),
# The IMAPA and MSTL(season_length, trend_forecaster) signatures were not on the documentation page (confirmed elsewhere);
# on a signature mismatch `make_model` does not drop the key silently but raises, and the series falls back (with the reason).
# ------------------------------------------------------------------------------------------------
SPECS: dict[str, dict] = {
    "croston_classic":   {"cls": "CrostonClassic", "group": "intermittent", "params": {}},
    "croston_sba":       {"cls": "CrostonSBA", "group": "intermittent", "params": {}},
    "croston_optimized": {"cls": "CrostonOptimized", "group": "intermittent", "params": {}},
    "tsb":               {"cls": "TSB", "group": "intermittent", "params": {"alpha_d": 0.1, "alpha_p": 0.1}},
    "adida":             {"cls": "ADIDA", "group": "intermittent", "params": {}},
    "imapa":             {"cls": "IMAPA", "group": "intermittent", "params": {}},
    "auto_theta":        {"cls": "AutoTheta", "group": "classical", "params": {"decomposition_type": "multiplicative"}},
    # 2026-11-22: DOTM (Fiorucci et al. 2016), a strong M4 benchmark and a SCUM component. Signature checked on 2.1.1:
    # DynamicOptimizedTheta(season_length=1, decomposition_type='multiplicative', alias, prediction_intervals).
    "dotm":              {"cls": "DynamicOptimizedTheta", "group": "classical", "params": {"decomposition_type": "multiplicative"}},
    # 2026-11-25: the three other Theta variants on their own (signatures as DynamicOptimizedTheta, verified in 2.1.1;
    # the standard theta model is the class `Theta`, i.e. auto_theta(model = "STM"))
    "stm":               {"cls": "Theta","group": "classical", "params": {"decomposition_type": "multiplicative"}},
    "otm":               {"cls": "OptimizedTheta", "group": "classical", "params": {"decomposition_type": "multiplicative"}},
    "dstm":              {"cls": "DynamicTheta", "group": "classical", "params": {"decomposition_type": "multiplicative"}},
    "auto_ces":          {"cls": "AutoCES", "group": "classical", "params": {"model": "Z", "max_season": 24}},
    "holt_winters":      {"cls": "HoltWinters", "group": "classical", "params": {"error_type": "A", "max_season": 24}},
    "mstl":              {"cls": "MSTL", "group": "classical", "params": {}},
    "auto_mfles":        {"cls": "AutoMFLES", "group": "classical", "params": {"n_windows": 2, "metric": "smape"},
                          "requires": ("sklearn",), "pip": "scikit-learn"},
    # 2026-11-23: simple benchmarks and fixed ETS forms from docs/RESEARCH_MODELS_METRICS.md section 1a (statsforecast 2.1.1
    # signatures verified: HistoricAverage(), WindowAverage(window_size), SeasonalWindowAverage(season_length, window_size),
    # SeasonalExponentialSmoothingOptimized(season_length), Holt(season_length=1, error_type='A')).
    "holt_ets":          {"cls": "Holt", "group": "classical", "params": {"error_type": "A"}},
    "historic_average":  {"cls": "HistoricAverage", "group": "classical", "params": {}},
    "window_average":    {"cls": "WindowAverage", "group": "classical", "params": {"window_size": 4}},
    "seasonal_window_average": {"cls": "SeasonalWindowAverage", "group": "classical", "params": {"window_size": 2}},
    "seasonal_es":       {"cls": "SeasonalExponentialSmoothingOptimized", "group": "classical", "params": {}},
}
INTERMITTENT = tuple(k for k, v in SPECS.items() if v["group"] == "intermittent")


def missing_requirements(method: str) -> list[str]:
    """Python packages the method needs that are not installed (pip names)."""
    import importlib.util

    def found(mod: str) -> bool:
        try:
            return importlib.util.find_spec(mod) is not None
        except (ImportError, ValueError):        # a broken or half-installed package counts as missing
            return False
    spec = SPECS.get(method, {})
    return [spec.get("pip", mod) for mod in spec.get("requires", ()) if not found(mod)]


def usable_season(n: int, m: int, max_season: int | None = None, name: str = "") -> int:
    """Season length for single-period models; 1 when it cannot be used (and the reason is reported)."""
    m = int(m)
    if m <= 1:
        return 1
    if max_season is not None and m > int(max_season):
        note(f"{name}: seasonality was not used because the period {m} > max_season ({int(max_season)}).")
        return 1
    if n < 2 * m:
        note(f"{name}: period {m} needs at least 2 periods (={2 * m} observations); seasonality was not used on shorter series.")
        return 1
    return m


def valid_periods(n: int, periods: Sequence[float]) -> list[int]:
    """Valid integer periods for multi-seasonal models: >= 2, with data at least two periods long."""
    out = sorted({int(round(float(p))) for p in periods})
    return [p for p in out if p >= 2 and 2 * p <= n]


def _alpha(P: dict, key: str) -> float:
    v = float(P[key])
    if not 0.0 < v <= 1.0:
        raise ValueError(f"{key} must be in (0, 1]; given: {v}")
    return v


def forecast_spec(method: str, y: np.ndarray, h: int, m: int, periods: Sequence[float], params: dict | None) -> np.ndarray:
    """Forecast for a method in SPECS. Only the method's own keys of `params` are used (others are ignored)."""
    import statsforecast.models as SM

    spec = SPECS[method]
    P = dict(spec["params"])
    P.update({k: v for k, v in (params or {}).items() if k in spec["params"]})
    n = len(y)
    kw: dict = {}

    if method in INTERMITTENT:
        if not np.any(y):                       # all zero: the forecast is 0; the library could produce 0/0
            return np.zeros(h)
        if method == "tsb":
            kw = {"alpha_d": _alpha(P, "alpha_d"), "alpha_p": _alpha(P, "alpha_p")}
    elif method in ("auto_theta", "dotm", "stm", "otm", "dstm"):
        dec = str(P["decomposition_type"])
        if dec not in ("multiplicative", "additive"):
            raise ValueError("decomposition_type must be 'multiplicative' or 'additive'")
        if dec == "multiplicative" and float(np.min(y)) <= 0:
            note(f"{method}: for series with zero/negative values, additive decomposition was used instead of multiplicative.")
            dec = "additive"
        kw = {"season_length": usable_season(n, m, None, method), "decomposition_type": dec}
    elif method == "auto_ces":
        kw = {"season_length": usable_season(n, m, P["max_season"], "auto_ces"), "model": str(P["model"])}
    elif method == "holt_winters":
        et = str(P["error_type"]).upper()
        if et not in ("A", "M"):
            raise ValueError("error_type must be 'A' or 'M'")
        if et == "M" and float(np.min(y)) <= 0:
            raise ValueError("multiplicative error (error_type='M') requires all values > 0")
        kw = {"season_length": usable_season(n, m, P["max_season"], "holt_winters"), "error_type": et}
    elif method == "holt_ets":
        et = str(P["error_type"]).upper()
        if et not in ("A", "M"):
            raise ValueError("error_type must be 'A' or 'M'")
        if et == "M" and float(np.min(y)) <= 0:
            raise ValueError("multiplicative error (error_type='M') requires all values > 0")
        kw = {"error_type": et}
    elif method in ("window_average", "seasonal_window_average"):
        w = int(P["window_size"])
        if w < 1:
            raise ValueError("window_size must be >= 1")
        kw = {"window_size": w}
        if method == "seasonal_window_average":
            kw["season_length"] = usable_season(n, m, None, method)
    elif method == "seasonal_es":
        kw = {"season_length": usable_season(n, m, None, method)}
    elif method == "mstl":
        per = valid_periods(n, periods)
        if not per:
            raise ValueError("There is no valid seasonal period for MSTL (a period >= 2 and at least two periods of data are required)")
        kw = {"season_length": per if len(per) > 1 else per[0]}
    elif method == "auto_mfles":
        per = valid_periods(n, periods)
        kw = {"test_size": int(h), "season_length": (per if len(per) > 1 else per[0]) if per else None,
              "n_windows": int(P["n_windows"]), "metric": str(P["metric"])}

    cls = getattr(SM, spec["cls"])
    return _mean(make_model(cls, _strict=True, **kw).forecast(y=y, h=h))


# ------------------------------------------------------------------------------------------------
# STL forecasts (2026-11-23): R forecast::stlf(y) = forecast(mstl(y), method = "ets") and method = "arima".
# The decomposition follows R's mstl() / stl() exactly (r_stl.py, a port of R's stl.f: statsmodels' STL refuses R's
# low-pass window for odd periods). The seasonally adjusted series is forecast by statsforecast AutoETS(model = "ZZN")
# or AutoARIMA (non-seasonal); the C++ engine uses its R ports of ets / auto.arima. Differs from `mstl` (statsforecast
# MSTL, statsmodels' STL defaults) in the decomposition settings.
# ------------------------------------------------------------------------------------------------
def _r_stl(x: np.ndarray, period: float, s_window: int) -> tuple[np.ndarray, np.ndarray]:
    from .r_stl import stl
    return stl(x, period, s_window)


def r_mstl_parts(y: np.ndarray, h: int, periods: Sequence[float]) -> tuple[np.ndarray, np.ndarray, int]:
    """R mstl() on msts(y, periods) as the R engine builds it: (seasonally adjusted series, seasonal forecast,
    frequency)."""
    y = np.asarray(y, dtype=np.float64)
    n = len(y)
    per_in = [float(p) for p in periods] if len(periods) else [1.0]
    freq = max(1, int(np.floor(max(per_in))))
    if freq <= 1:
        raise ValueError("y is not a seasonal ts object")
    if len(per_in) == 1:
        per, iterate = [float(freq)], 1                        # msts() with one period is a plain ts
    else:
        per = sorted(p for p in per_in if p < n / 2)           # mstl drops periods >= n / 2
        if not per:
            raise ValueError("mstl: no seasonal period shorter than half the series")
        if per[0] <= 1:
            raise ValueError("mstl: a seasonal period <= 1 is not supported")
        iterate = 2
    seas = [np.zeros(n) for _ in per]
    deseas = y.copy()
    trend = None
    for _ in range(iterate):
        for i, p in enumerate(per):
            deseas = deseas + seas[i]
            seas[i], trend = _r_stl(deseas, p, 7 + 4 * (i + 1))
            deseas = deseas - seas[i]
    xsa = trend + (deseas - trend)
    fc = np.zeros(h)
    for i, p in enumerate(per):
        mp = int(p)
        fc = fc + seas[i][n - mp + (np.arange(h) % mp)]
    return xsa, fc, freq


def forecast_stl(method: str, y: np.ndarray, h: int, periods: Sequence[float]) -> np.ndarray:
    from statsforecast.models import AutoETS
    xsa, seas_fc, freq = r_mstl_parts(y, h, periods)
    if method == "stl_ets":
        f = _mean(make_model(AutoETS, season_length=1, model="ZZN").forecast(y=xsa, h=h))
    else:
        f = _arima(xsa, h, 1, len(xsa), freq)
    return f + seas_fc


# ------------------------------------------------------------------------------------------------
# Bagged ETS (Bergmeir, Hyndman & Benítez 2016; 2026-11-23): R forecast::baggedETS after set.seed(seed). The bootstrap
# (r_boot.py: R's RNG, Guerrero Box-Cox, periodic STL, moving blocks) equals R's and the C++ engine's; each of the
# `n_boot` series is forecast with statsforecast AutoETS (as `ets` here), and the forecasts are averaged.
# ------------------------------------------------------------------------------------------------
BAGGED_DEFAULTS = {"n_boot": 100, "seed": 0}


def forecast_bagged_ets(y: np.ndarray, h: int, m: int, periods: Sequence[float], params: dict | None) -> np.ndarray:
    from .r_boot import bld_mbb_bootstrap, r_row_mean
    P = dict(BAGGED_DEFAULTS)
    P.update({k: v for k, v in (params or {}).items() if k in BAGGED_DEFAULTS and v is not None})
    num, seed = int(P["n_boot"]), int(P["seed"])
    if num < 1:
        raise ValueError("n_boot must be >= 1")
    freq = max(1, int(np.floor(max([float(p) for p in periods] or [1.0]))))
    xs = bld_mbb_bootstrap(np.asarray(y, dtype=np.float64), freq, num, seed)
    F = np.vstack([np.asarray(forecast_ets(x, h, freq), dtype=np.float64).reshape(-1)[:h] for x in xs])
    return np.array([r_row_mean(F[:, j]) for j in range(h)])


# ------------------------------------------------------------------------------------------------
# Temporal aggregation (2026-11-23): THieF (thief::thief, usemodel = "ets", comb = "struc") and MAPA (MAPA::mapa,
# comb = "w.mean", hybrid = TRUE, model = "ZZZ", type = "ets") with the R algorithms; the ETS fits are statsforecast
# AutoETS here (the C++ engine uses its R port of ets(), including the small-sample branch), so results are close to,
# not equal to, R's. The reconciliation and the component combination follow the R code.
# ------------------------------------------------------------------------------------------------
def _frequency(periods: Sequence[float]) -> int:
    return max(1, int(np.floor(max([float(p) for p in periods] or [1.0]))))


def forecast_thief(y: np.ndarray, h: int, periods: Sequence[float]) -> np.ndarray:
    y = np.asarray(y, dtype=np.float64)
    n, m = len(y), _frequency(periods)
    if m <= 1:
        raise ValueError("Seasonal period (m) must be greater than 1")
    if n < 2 * m:
        raise ValueError("I need at least 2 periods of data")
    mout = [k for k in range(1, m + 1) if m % k == 0 and k <= n]
    agg = [y] + [y[n % a: n % a + (n // a) * a].reshape(-1, a).sum(axis=1) for a in mout[1:]]
    nc = -(-h // m)
    fc = [np.asarray(forecast_ets(agg[i], (m // mout[i]) * nc, m // mout[i]), dtype=np.float64) for i in range(len(mout))]
    # aggregate rows (top first) and their bottom blocks; W = diag(nsum)
    rows = [(a, j) for a in reversed(mout[1:]) for j in range(m // a)]
    if len(rows) == 1:                                         # R's hts LU fails with one aggregate row (m prime)
        raise ValueError("non-conformable arguments (thief with a single aggregate level)")
    S = np.zeros((len(rows), m))
    for r, (a, j) in enumerate(rows):
        S[r, j * a:(j + 1) * a] = 1.0
    A = np.diag([float(a) for a, _ in rows]) + S @ S.T
    out = []
    for c in range(nc):
        fb = fc[0][c * m:(c + 1) * m]
        fa = np.array([fc[mout.index(a)][c * (m // a) + j] for a, j in rows])
        z = np.linalg.solve(A, fa - S @ fb)
        out.append(fb + S.T @ z)
    return np.concatenate(out)[:h]


def _ets_fit_states(yA: np.ndarray, m: int, model: str):
    from statsforecast.models import AutoETS
    try:
        md = make_model(AutoETS, season_length=m if m <= 24 else 1, model=model).fit(y=yA).model_
    except NotImplementedError:                                # tiny: R's HoltWintersZZ branch, refit as ETS
        f = ets_small(yA)
        level, slope = f["init"]
        a = max(f["alpha"], 1e-10)
        for xi in yA:                                          # ets(..., use.initial.values = TRUE): ETS recursions
            fit = level + slope
            e = xi - fit
            level, slope = fit + a * e, (slope + f["beta"] * e if f["trend"] else 0.0)
        return "A", ("A" if f["trend"] else "N"), "N", False, 1.0, np.array([level, slope] if f["trend"] else [level])
    comp = str(md["components"])
    par = np.asarray(md["par"], dtype=np.float64)
    return comp[0], comp[1], comp[2], comp[3] == "D", float(par[3]) if comp[3] == "D" else 1.0, np.asarray(md["states"])[-1]


def forecast_mapa(y: np.ndarray, h: int, periods: Sequence[float]) -> np.ndarray:
    y = np.asarray(y, dtype=np.float64)
    n, ppy = len(y), _frequency(periods)
    max_al = 2 if ppy == 1 else ppy
    levels = []
    for AL in range(1, max_al + 1):
        q0 = n // AL
        ppyA = ppy // AL if ppy % AL == 0 else 1
        q = 1 if q0 <= 2 else q0
        if q < 4:
            continue
        yA = y[n - q0 * AL:].reshape(q0, AL).mean(axis=1)
        model = "ZZN" if (ppyA == 2 and q <= 3 * ppyA) else "ZZZ"
        levels.append((AL, ppyA, _ets_fit_states(yA, ppyA, model)))
    if not levels:
        raise ValueError("Sample is too short to estimate the requested model at any aggregation level.")
    FC = np.zeros((len(levels), 4, h))
    for a, (AL, ppyA, (E, T, S, damped, phi, st)) in enumerate(levels):
        fhA = -(-h // AL)
        b = 0 if T == "N" else 1
        level = st[0]
        trend = st[1] if b else 0.0
        k = np.arange(1, fhA + 1)
        if T == "A":
            tk = np.cumsum((trend / phi) * phi ** k) if damped else trend * k
        elif T == "N":
            tk = np.zeros(fhA)
        else:
            raise ValueError("mapa: multiplicative trend is not supported")
        steps = np.arange(h) // AL
        Lv = np.full(h, level)
        Tv = tk[steps]
        if S == "N":
            Sv = np.zeros(h)
        else:
            season = st[b + 1: b + 1 + ppyA][::-1]
            Sv = season[steps % ppyA]
            if S == "M":
                Sv = (Sv - 1) * (Lv + Tv)
        FC[a, 1], FC[a, 2], FC[a, 3] = Lv, Tv, Sv
        FC[a, 0] = Lv + Tv + Sv
    ALs = np.array([lv[0] for lv in levels])
    perm = (ppy % ALs == 0) & (ALs < ppy)
    comb = FC[:, 1].mean(axis=0) + FC[:, 2].mean(axis=0)
    if perm.any():
        w = 1.0 / ALs[perm]
        comb = comb + (FC[perm, 3] * (w / w.sum())[:, None]).sum(axis=0)
    return (FC[0, 0] + comb) / 2


# ------------------------------------------------------------------------------------------------
# SCUM (Petropoulos & Svetunkov, 2020, IJF 36(1)): the point-wise MEDIAN of the ETS, CES, ARIMA and DOTM forecasts.
# One of the best statistical benchmarks of M4. When a component fails, the median of the others is taken and reported;
# with fewer than two components left it is an error (the series falls back). Components use this engine's settings.
# ------------------------------------------------------------------------------------------------
SCUM_COMPONENTS = ("ets", "auto_ces", "arima", "dotm")


def forecast_scum(y: np.ndarray, h: int, m: int, periods: Sequence[float], params: dict | None) -> np.ndarray:
    fcs, failed = [], []
    for comp in SCUM_COMPONENTS:
        try:
            if comp == "ets":
                f = forecast_ets(y, h, m)
            elif comp == "arima":
                f = forecast_arima(y, h, m, int((params or {}).get("arima_max_season", ARIMA_MAX_SEASON_DEFAULT)))
            else:
                f = forecast_spec(comp, y, h, m, periods, None)
            f = np.asarray(f, dtype=np.float64).reshape(-1)[:h]
            if f.shape[0] == h and np.all(np.isfinite(f)):
                fcs.append(f)
            else:
                failed.append(f"{comp}: non-finite")
        except Exception as exc:  # noqa: BLE001
            failed.append(f"{comp}: {type(exc).__name__}")
    if len(fcs) < 2:
        raise RuntimeError("scum: fewer than two components succeeded (" + "; ".join(failed) + ")")
    if failed:
        note(f"scum: median of {len(fcs)} components; failed: {', '.join(sorted(f.split(':')[0] for f in failed))}")
    return np.median(np.vstack(fcs), axis=0)
