"""Python engine: Python counterparts of the R models. Needs neither R nor Docker.

Built in (numpy/scipy only; checked against R's algorithm, docs/VALIDATION.md):
    naive, snaive, ses, theta        yerel
    drift, naive2, comb_shd          local M3/M4 benchmarks (2026-11-22; see py_models and VALIDATION 1d)
    pooled_regression                global (streaming QR; the same result as R `glm`)
Optional libraries:
    statsforecast  -> ets, arima, dhr_arima          (not listed when not installed)
                      + C3: croston_classic/sba/optimized, tsb, adida, imapa (intermittent demand);
                            auto_theta, auto_ces, holt_winters, mstl, auto_mfles (ek klasik)
    (tbats: see the note below)
    catboost       -> catboost                       (global)
    lightgbm       -> lightgbm                       (global)

The same failure semantics as R: when a series' model fails, the series gets the `snaive` forecast (with R's `msts`
frequency) and this is COUNTED (`fallbacks`). Difference: when a model produces NaN/Inf, R sets it to 0
(`na_replaced`); here the series falls back as well (instead of inventing 0). A deliberate difference.
"""
from __future__ import annotations

import multiprocessing as mp
import os
import platform
import threading
import time
import warnings
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait

import numpy as np

from . import py_deep as DL
from . import py_global as G
from . import py_gluonts as GL
from . import py_models as M
from . import py_sf as S
from .base import Engine, EngineCancelled, EngineError, EngineJob, EngineResult, ProgressFn

NATIVE_LOCAL = ("naive", "snaive", "ses", "theta",
                "drift", "naive2", "comb_shd")                 # 2026-11-22: M3/M4 benchmarks (py_models)
# TBATS was taken out on 2026-11-03 (statsforecast `AutoTBATS` does not find R `tbats()`'s model; NN5 weekly, 8 series:
# median forecast difference 3.1 %). The R and C++ engines give R's TBATS.
# 2026-11-25 (user decision): TBATS is offered again, so that every method of the C++ engine also has its Python library
# counterpart. It is statsforecast's model, not R's: the note in models_info says so.
SF_LOCAL = {"ets": "AutoETS", "arima": "AutoARIMA", "dhr_arima": "AutoARIMA", "tbats": "AutoTBATS",
            **{k: v["cls"] for k, v in S.SPECS.items()},      # C3: intermittent demand + further classical models
            "scum": "DynamicOptimizedTheta",                   # 2026-11-22: median of ETS/CES/ARIMA/DOTM
            "stl_ets": "AutoETS", "stl_arima": "AutoARIMA",    # 2026-11-23: R stlf (R's STL settings)
            "bagged_ets": "AutoETS",                           # 2026-11-23: R baggedETS (R's bootstrap)
            "thief": "AutoETS", "mapa": "AutoETS",             # 2026-11-23: temporal aggregation (thief, MAPA)
            "comb_eat": "AutoARIMA", "comb_eat_median": "AutoARIMA",   # 2026-11-23: ETS + ARIMA + Theta combinations
            "arima_xreg": "AutoARIMA"}                         # 2026-11-29: regression with ARIMA errors (tsfstudio.xreg)


# ------------------------------------------------------------------------------------------------
# Forecast per series (module level: must be picklable for multiprocessing)
# ------------------------------------------------------------------------------------------------
def forecast_comb_eat(y: np.ndarray, h: int, m: int, params: dict, median: bool) -> np.ndarray:
    """Equal-weight mean (or pointwise median) of ETS, ARIMA and Theta, this engine's versions of each. A failing or
    non-finite component is left out and noted; fewer than two -> error (the series falls back)."""
    fcs, failed = [], []
    for comp in ("ets", "arima", "theta"):
        try:
            if comp == "ets":
                f = S.forecast_ets(y, h, m)
            elif comp == "arima":
                f = S.forecast_arima(y, h, m, int((params or {}).get("arima_max_season", S.ARIMA_MAX_SEASON_DEFAULT)))
            else:
                f = M.theta_forecast(y, h, m)
            f = np.asarray(f, dtype=np.float64).reshape(-1)[:h]
            if f.shape[0] == h and np.all(np.isfinite(f)):
                fcs.append(f)
            else:
                failed.append(f"{comp}: non-finite")
        except Exception as exc:  # noqa: BLE001
            failed.append(f"{comp}: {type(exc).__name__}")
    if len(fcs) < 2:
        raise RuntimeError("comb_eat: fewer than two components succeeded (" + "; ".join(failed) + ")")
    if failed:
        S.note(f"comb_eat: {len(fcs)} components; failed: {', '.join(sorted(f.split(':')[0] for f in failed))}")
    stack = np.vstack(fcs)
    return np.median(stack, axis=0) if median else np.mean(stack, axis=0)


def forecast_one(method: str, y: np.ndarray, h: int, seasonality: tuple[float, ...], params: dict) -> np.ndarray:
    m = M.r_frequency(seasonality)
    if method == "naive":
        return M.naive(y, h)
    if method == "snaive":
        return M.snaive(y, h, m)
    if method == "ses":
        return M.ses_forecast(y, h)
    if method == "theta":
        return M.theta_forecast(y, h, m)
    if method == "drift":
        return M.drift(y, h)
    if method == "naive2":
        return M.naive2(y, h, m)
    if method == "comb_shd":
        return M.comb_shd(y, h, m)
    if method == "scum":
        return S.forecast_scum(y, h, m, seasonality, params)
    if method in ("comb_eat", "comb_eat_median"):
        return forecast_comb_eat(y, h, m, params, median=method == "comb_eat_median")
    if method in ("stl_ets", "stl_arima"):
        return S.forecast_stl(method, y, h, seasonality)
    if method == "bagged_ets":
        return S.forecast_bagged_ets(y, h, m, seasonality, params)
    if method == "thief":
        return S.forecast_thief(y, h, seasonality)
    if method == "mapa":
        return S.forecast_mapa(y, h, seasonality)
    if method == "ets":
        return S.forecast_ets(y, h, m)
    if method == "arima":
        return S.forecast_arima(y, h, m, int(params.get("arima_max_season", S.ARIMA_MAX_SEASON_DEFAULT)))
    if method == "dhr_arima":
        return S.forecast_dhr_arima(y, h, seasonality, params.get("fourier_k", 1))
    if method == "arima_xreg":
        if params.get("_xreg") is None:
            raise ValueError("arima_xreg needs external regressors (tsfstudio.xreg)")
        x = np.asarray(params["_xreg"], dtype=np.float64)
        return S.forecast_arima_xreg(y, h, m, x[: len(y) + h], int(params.get("arima_max_season", S.ARIMA_MAX_SEASON_DEFAULT)))
    if method == "tbats":
        return S.forecast_tbats(y, h, seasonality)
    if method in S.SPECS:
        return S.forecast_spec(method, y, h, m, seasonality, params)
    raise ValueError(f"Unknown local method: {method}")


def _safe_forecast(method: str, y: np.ndarray, h: int, seasonality, params) -> tuple[np.ndarray, str | None, int, tuple]:
    """(forecast, fallback reason | None, warning flags, adapter notes). Flags: 1 = convergence warning, 2 = other warning.

    Library warnings (e.g. statsforecast's "possible convergence problem") print hundreds of lines per series, so
    they are caught but not swallowed: they are counted and reported in the engine notes. Adapter notes
    (`py_sf.AdapterNote`: silent adaptations such as dropping seasonality) are collected separately."""
    m = M.r_frequency(seasonality)
    flags = 0
    msg = None
    result = None
    notes: list[str] = []
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            f = np.asarray(forecast_one(method, y, h, seasonality, params), dtype=np.float64).reshape(-1)
            if f.shape[0] < h or not np.all(np.isfinite(f[:h])):
                raise ValueError("the model produced a non-finite value or an incomplete horizon")
            result = f[:h]
        except Exception as exc:  # noqa: BLE001
            msg = f"{method}: {type(exc).__name__}: {exc}"
    for w in caught:
        if issubclass(w.category, S.AdapterNote):
            notes.append(str(w.message))
        elif "converg" in str(w.message).lower():
            flags |= 1
        else:
            flags |= 2
    if result is not None:
        return result, None, flags, tuple(notes)
    try:
        return M.snaive(y, h, m), msg, flags, tuple(notes)
    except Exception as exc2:  # noqa: BLE001
        return M.naive(y, h), f"{msg} | snaive: {exc2}", flags, tuple(notes)


def _run_chunk(items: list[tuple]) -> list[tuple[int, np.ndarray, str | None, int, tuple]]:
    out = []
    for i, method, y, h, seasonality, params in items:
        f, fb, fl, nt = _safe_forecast(method, y, h, seasonality, params)
        out.append((i, f, fb, fl, nt))
    return out


def _mp_context():
    """'spawn' on Windows (or when TSFSTUDIO_MP_START asks for it); the platform default elsewhere."""
    method = os.environ.get("TSFSTUDIO_MP_START") or ("spawn" if platform.system() == "Windows" else None)
    return mp.get_context(method) if method else mp.get_context()


# ------------------------------------------------------------------------------------------------
class PythonEngine(Engine):
    name = "python"
    LOCAL_METHODS = NATIVE_LOCAL + tuple(SF_LOCAL)          # superset; `methods()` filters by what is installed
    GLOBAL_METHODS = ("pooled_regression", "catboost", "lightgbm", "lightgbm_feat", "lightgbm_direct", "nhits", "nbeats",
                      "lstm", "rnn", "gru", "deepar", "deepar_gluonts", "feed_forward", "wavenet", "chronos")
    # Memory: pooled_regression streams (no design matrix); catboost a float32 matrix + its Pool copy;
    # lightgbm a float64 matrix + the binned Dataset (about 1/8 of the matrix).
    MEMORY_FACTOR = {"pooled_regression": None, "catboost": 1.2, "lightgbm": 1.5, "lightgbm_feat": 2.0, "lightgbm_direct": 2.0, "nhits": None, "nbeats": None,
                     "lstm": None, "rnn": None, "gru": None, "deepar": None, "deepar_gluonts": None, "feed_forward": None, "wavenet": None, "chronos": None}

    def methods(self) -> dict[str, tuple[str, ...]]:
        local = list(NATIVE_LOCAL)
        if S.sf_available():
            local += [k for k, cls in SF_LOCAL.items() if S.has_model(cls) and not S.missing_requirements(k)]
        glob = (["pooled_regression"] + (["catboost"] if G.catboost_available() else [])
                + (["lightgbm", "lightgbm_feat", "lightgbm_direct"] if G.lightgbm_available() else [])
                + (["nhits", "nbeats", "lstm", "rnn", "gru", "deepar"] if DL.nhits_available() else [])
                + (list(GL.METHODS) if GL.available() else []) +(["chronos"] if DL.chronos_available() else []))
        return {"local": tuple(local), "global": tuple(glob)}

    def versions(self) -> dict:
        import scipy
        v = {"python": platform.python_version(), "numpy": np.__version__, "scipy": scipy.__version__,
             "statsforecast": S.sf_version(), "catboost": None, "lightgbm": None}
        if G.catboost_available():
            import catboost
            v["catboost"] = catboost.__version__
        if G.lightgbm_available():
            import lightgbm
            v["lightgbm"] = lightgbm.__version__
        v.update(DL.versions())
        if GL.version():
            v["gluonts"] = GL.version()
        return v

    def available(self) -> tuple[bool, str]:
        v = self.versions()
        ms = self.methods()
        miss = [m for m in self.LOCAL_METHODS + self.GLOBAL_METHODS if m not in ms["local"] + ms["global"]]
        txt = f"numpy {v['numpy']}, scipy {v['scipy']}, statsforecast {v['statsforecast'] or 'MISSING'}, catboost {v['catboost'] or 'MISSING'}, lightgbm {v['lightgbm'] or 'MISSING'}"
        if miss:
            txt += f" | methods unavailable because they are not installed: {', '.join(miss)}"
            pips = sorted({p for m in miss for p in S.missing_requirements(m)})
            if pips:
                txt += f" (missing package: pip install {' '.join(pips)})"
        return True, txt

    # ----------------------------------------------------------------------------------------
    def run(self, job: EngineJob, progress: ProgressFn | None = None,
            cancel: threading.Event | None = None) -> EngineResult:
        job.validate()
        if not self.supports(job.task, job.method):
            raise EngineError(f"The Python engine does not support '{job.task}/{job.method}', or the required library is not installed. "
                              f"Available: {self.methods()}")
        t0 = time.time()
        if job.task == "local":
            f, fallbacks, notes = self._run_local(job, progress, cancel)
        else:
            f, fallbacks, notes = self._run_global(job, progress)
        n, H = len(job.train), job.horizon
        if job.horizons is not None:
            for i, hi in enumerate(job.horizons):
                if hi < H:
                    f[i, hi:] = np.nan
        if job.integer_conversion:
            f = np.round(f)
        if S.DROPPED:
            notes.append("Keyword arguments not recognised by your statsforecast version were dropped: " + ", ".join(sorted(S.DROPPED)))
        if fallbacks:
            distinct: list[str] = []
            for d in fallbacks:
                if d["message"] not in distinct:
                    distinct.append(d["message"])
            shown = " || ".join(x[:300] for x in distinct[:3])
            notes.append(f"{len(fallbacks)} series received a fallback (SNaive/naive) forecast instead of the model. First distinct reason(s): {shown}")
        if progress:
            progress("finished", n, n)
        return EngineResult(forecasts=f, elapsed_sec=time.time() - t0, fallbacks=fallbacks, na_replaced=0,
                            versions=self.versions(), notes=notes)

    # ----------------------------------------------------------------------------------------
    def _run_local(self, job: EngineJob, progress, cancel):
        n, H = len(job.train), job.horizon
        hs = job.horizons if job.horizons is not None else [H] * n
        seas = tuple(float(s) for s in job.seasonality)
        base = job.params or {}
        items = [(i, job.method, np.ascontiguousarray(job.train[i], dtype=np.float64), int(hs[i]), seas,
                  base if job.xreg is None else {**base, "_xreg": job.xreg[i]})
                 for i in range(n)]
        out = np.full((n, H), np.nan)
        fallbacks: list[dict] = []
        n_conv = n_other = 0
        adapter_notes: dict[str, int] = {}
        done = 0
        if progress:
            progress("forecasting", 0, n)

        def absorb(res):
            nonlocal done, n_conv, n_other
            for i, f, fb, fl, nt in res:
                out[i, : len(f)] = f
                if fb:
                    fallbacks.append({"index": int(i), "message": fb})
                n_conv += bool(fl & 1)
                n_other += bool(fl & 2)
                for t in set(nt):
                    adapter_notes[t] = adapter_notes.get(t, 0) + 1
            done += len(res)
            if progress:
                progress("forecasting", done, n)

        workers = max(1, int(job.workers))
        chunk = max(workers * 10, 50)
        if workers > 1 and n > chunk:
            ex = ProcessPoolExecutor(max_workers=workers, mp_context=_mp_context())
            try:
                pending = {ex.submit(_run_chunk, items[s: s + chunk]) for s in range(0, n, chunk)}
                while pending:
                    ready, pending = wait(pending, timeout=0.4, return_when=FIRST_COMPLETED)
                    for fut in ready:
                        absorb(fut.result())
                    if cancel is not None and cancel.is_set():
                        self._kill(ex)
                        raise EngineCancelled("The job was cancelled by the user.")
            except BaseException:
                self._kill(ex)
                raise
            else:
                ex.shutdown()
        else:
            for s in range(0, n, 10):
                if cancel is not None and cancel.is_set():
                    raise EngineCancelled("The job was cancelled by the user.")
                absorb(_run_chunk(items[s: s + 10]))
        fallbacks.sort(key=lambda d: d["index"])
        notes: list[str] = []
        if n_conv:
            notes.append(f"The library issued an optimisation convergence warning for {n_conv} series (the forecasts were used; warning texts "
                         f"are not printed). This can also be seen in R; if there are many, review the model/settings.")
        if n_other:
            notes.append(f"Other library warnings were caught for {n_other} series (not printed).")
        for t, c in sorted(adapter_notes.items(), key=lambda kv: -kv[1])[:6]:
            notes.append(f"{c} series: {t}")
        return out, fallbacks, notes

    @staticmethod
    def _kill(ex: ProcessPoolExecutor) -> None:
        try:
            ex.shutdown(wait=False, cancel_futures=True)
            for p in list(getattr(ex, "_processes", {}).values()):
                p.terminate()
        except Exception:  # noqa: BLE001
            pass

    def _run_global(self, job: EngineJob, progress):
        lag, H = int(job.lag), job.horizon
        max_obs = (job.params or {}).get("max_obs")
        max_obs = int(max_obs) if max_obs else None
        if progress:
            progress("fitting", 0, 1)
        try:
            if job.method == "pooled_regression":
                f, info = G.pooled_regression_forecast(job.train, lag, H, max_obs)
            elif job.method == "lightgbm":
                f, info = G.lightgbm_forecast(job.train, lag, H, max_obs, (job.params or {}).get("lightgbm"), job.workers)
            elif job.method == "lightgbm_feat":
                seas = [float(v) for v in np.asarray(job.seasonality, dtype=np.float64).reshape(-1)] or [1.0]
                f, info = G.lightgbm_feat_forecast(job.train, lag, H, max(1, int(np.floor(max(seas)))), max_obs,
                                                   (job.params or {}).get("lightgbm"), job.workers)
            elif job.method == "lightgbm_direct":
                seas = [float(v) for v in np.asarray(job.seasonality, dtype=np.float64).reshape(-1)] or [1.0]
                f, info = G.lightgbm_direct_forecast(job.train, lag, H, max(1, int(np.floor(max(seas)))), max_obs,
                                                     (job.params or {}).get("lightgbm"), job.workers)
            elif job.method == "nhits":
                f = DL.nhits_forecast(job.train, H, lag, (job.params or {}).get("nhits"), job.seed, job.workers)
                return f, [], ["N-HiTS: one global network (neuralforecast); input window = lag."]
            elif job.method == "nbeats":
                f = DL.nbeats_forecast(job.train, H, lag, (job.params or {}).get("nbeats"), job.seed, job.workers)
                return f, [], ["N-BEATS: one global network (neuralforecast); input window = lag."]
            elif job.method in ("lstm", "rnn", "gru", "deepar"):
                fn = {"lstm": DL.lstm_forecast, "rnn": DL.rnn_forecast, "gru": DL.gru_forecast,
                      "deepar": DL.deepar_forecast}[job.method]
                f = fn(job.train, H, lag, (job.params or {}).get(job.method), job.seed, job.workers)
                label = {"lstm": "LSTM", "rnn": "Elman RNN", "gru": "GRU", "deepar": "DeepAR"}[job.method]
                extra = " Point forecast = median of the sampled paths." if job.method == "deepar" else ""
                return f, [], [f"{label}: one global recurrent network (neuralforecast); input window = lag.{extra}"]
            elif job.method in GL.METHODS:
                f, notes = GL.forecast(job.method, job.train, H, lag, job.seasonality, (job.params or {}).get(job.method),
                                       job.seed, job.workers)
                return f, [], notes
            elif job.method == "chronos":
                f = DL.chronos_forecast(job.train, H, (job.params or {}).get("chronos"), job.workers)
                return f, [], ["Chronos-Bolt, zero-shot (no training); lag is not used. Its pretraining data include "
                               "public benchmark sets (M4, Monash), so scores on them may be optimistic."]
            else:
                f, info = G.catboost_forecast(job.train, lag, H, max_obs, (job.params or {}).get("catboost"), job.workers)
        except ValueError as exc:
            raise EngineError(str(exc)) from exc
        if progress:
            progress("fitting", 1, 1)
        return f, [], list(info.notes)
