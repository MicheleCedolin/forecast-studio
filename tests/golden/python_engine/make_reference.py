"""Writes tests/golden/python_engine/reference.npz: the Python engine's outputs that tests/test_cpp_engine.py compares
the C++ engine with.

The Python engine (statsforecast, LightGBM and CatBoost adapters, the numpy ports of R's code) is not part of this
edition; it is kept in the `python-edition` branch. This script was run there (commit f851842, with statsforecast 2.1.1,
lightgbm 4.7.0, catboost 1.2.10, scikit-learn 1.9.1, numpy 2.5.5) to record the reference once:

    git checkout python-edition
    PYTHONPATH=src python tests/golden/python_engine/make_reference.py

Arrays that the tests compare with a tolerance are stored as they are. Results that must be identical bit for bit and
would be large (bootstrap samples, STL decompositions, LightGBM forecasts) are stored as the SHA-256 of their float64
bytes. Inputs drawn from a random generator are rebuilt by the same code in the test (`series_*` below are copied there).
"""
from __future__ import annotations

import hashlib
import json
import sys
import warnings
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
G = HERE.parent
ROOT = G.parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tsfstudio.engines import EngineJob  # noqa: E402
from tsfstudio.engines import py_global as PG  # noqa: E402
from tsfstudio.engines import py_models as M  # noqa: E402
from tsfstudio.engines import py_sf as S  # noqa: E402
from tsfstudio.engines import r_boot as B  # noqa: E402
from tsfstudio.engines.py_engine import PythonEngine, forecast_one  # noqa: E402

CASES = [("nn5_weekly", (52.17857142857143,), 8), ("nn5_daily", (7.0,), 56)]


def sha(*arrays) -> str:
    h = hashlib.sha256()
    for a in arrays:
        h.update(np.ascontiguousarray(np.asarray(a, dtype=np.float64)).tobytes())
    return h.hexdigest()


def load(d: Path, stem: str) -> np.ndarray:
    for ext in (".csv", ".csv.gz"):
        if (d / f"{stem}{ext}").is_file():
            return np.loadtxt(d / f"{stem}{ext}", delimiter=",", ndmin=2)
    raise FileNotFoundError(d / stem)


def train_of(name: str) -> list[np.ndarray]:
    return [r[~np.isnan(r)] for r in load(G / name, "train")]


# ---- generated inputs (the same code is in tests/test_cpp_engine.py)
def series_mfles():
    rng = np.random.default_rng(4)
    items = [(r, (52.17857142857143,), 8) for r in train_of("nn5_weekly")[:20]]
    for k in range(24):
        n = int(rng.integers(12, 120))
        m = [1, 4, 7, 12][k % 4]
        t = np.arange(n)
        y = 50 + 0.1 * t + 8 * np.sin(2 * np.pi * t / max(m, 2)) + rng.normal(0, 3, n)
        items.append((y - (60 if k % 6 == 0 else 0), (float(m),), 10))
    return items


def series_intermittent():
    rng = np.random.default_rng(11)
    train = []
    for k in range(80):
        n = int(rng.integers(10, 300))
        y = np.where(rng.uniform(size=n) < rng.uniform(0.4, 0.95), 0.0, np.round(rng.gamma(2.0, 5.0, n)))
        if k % 20 == 0:
            y[:] = 0.0
            y[int(rng.integers(n))] = 3.0
        train.append(y)
    train += [np.array([0., 0, 5, 0, 0, 0, 7, 0]), np.array([0., 4, 0, 4]), np.array([2.0]), np.zeros(9),
              np.array([1., 0, 1, 0, 0, 1, 0, 0, 0, 1]), np.array([0., -2, 0, -1, 0])]
    return train


def series_settings(method):
    rng = np.random.default_rng(5)
    t = np.arange(120)
    if method == "tsb":
        return [np.where(rng.uniform(size=90) < 0.6, 0.0, np.round(rng.gamma(2.0, 5.0, 90))) for _ in range(12)]
    return [100 + 0.2 * t[:n] + 15 * np.sin(2 * np.pi * t[:n] / 7 + k) + rng.normal(scale=3, size=n)
            for k, n in enumerate(rng.integers(40, 120, 12))]


def series_lasso():
    rng = np.random.default_rng(9)
    out = []
    for _ in range(8):
        n = int(rng.integers(20, 120))
        out.append(np.cumsum(rng.normal(size=n)))
    return out


def series_direct():
    rng = np.random.default_rng(11)
    t = np.arange(90)
    return [20 + 5 * np.sin(2 * np.pi * t / 7 + i) + rng.normal(size=90) for i in range(12)]


SETTINGS = [
    ("tsb", {"alpha_d": 0.3, "alpha_p": 0.2}), ("window_average", {"window_size": 7}),
    ("seasonal_window_average", {"window_size": 3}), ("dotm", {"decomposition_type": "additive"}),
    ("auto_theta", {"decomposition_type": "additive"}), ("auto_ces", {"model": "N"}), ("auto_ces", {"model": "F"}),
    ("auto_ces", {"model": "P"}), ("auto_ces", {"model": "S", "max_season": 60}), ("auto_mfles", {"n_windows": 3, "metric": "mae"}),
    ("auto_mfles", {"metric": "mse"}), ("auto_mfles", {"metric": "mape"}),
]
SUBSET = {"dotm": 20, "auto_theta": 15, "stm": 15, "otm": 15, "dstm": 15, "auto_ces": 25}


def main() -> int:
    warnings.simplefilter("ignore")
    arr: dict[str, np.ndarray] = {}
    hashes: dict[str, str] = {}
    for name, seas, h in CASES:
        train = train_of(name)
        for method in ("ses", "theta"):
            arr[f"exact/{name}/{method}"] = np.vstack([forecast_one(method, y, h, seas, {}) for y in train])
        for method in ("historic_average", "window_average", "seasonal_window_average", "seasonal_es"):
            hashes[f"simple/{name}/{method}"] = sha(np.vstack([forecast_one(method, y, h, seas, {}) for y in train]))
        for method, k in SUBSET.items():
            sub = train if name == "nn5_weekly" else train[:k]
            arr[f"sf/{name}/{method}"] = np.vstack([forecast_one(method, y, h, seas, {}) for y in sub])
        # Holt: the deseasonalised series and the best SSE of the Python fit (undamped, damped)
        m = M.r_frequency(seas)
        xs, best = [], []
        for y in train[:40]:
            x, _ = M._m4_deseasonalise(y, m, 1)
            row = []
            for damped in (False, True):
                b = [np.inf]
                orig = M._holt_profile

                def spy(yy, a, bb, p, _o=orig, _b=b):
                    r = _o(yy, a, bb, p)
                    _b[0] = min(_b[0], r[0])
                    return r
                M._holt_profile = spy
                try:
                    M.holt_forecast(x, 1, damped)
                finally:
                    M._holt_profile = orig
                row.append(b[0])
            xs.append(np.asarray(x, dtype=np.float64))
            best.append(row)
        arr[f"holt/{name}/best_sse"] = np.array(best)
        arr[f"holt/{name}/x_len"] = np.array([len(x) for x in xs])
        arr[f"holt/{name}/x"] = np.concatenate(xs)
    # pooled regression with collinear lags
    tr = [10.0 * 1.01 ** np.arange(40), 5.0 * 1.01 ** np.arange(30)]
    ref, info = PG.pooled_regression_forecast(tr, 4, 3)
    arr["pooled/collinear"] = ref
    arr["pooled/collinear_aliased"] = np.array(info.aliased)
    # CatBoost (needs the CatBoost package; its CLI port in C++ is checked against this)
    try:
        ref, _ = PG.catboost_forecast(train_of("nn5_weekly")[:30], 12, 8, workers=4)
        arr["catboost/nn5_weekly"] = ref
    except Exception as exc:  # noqa: BLE001
        print("catboost skipped:", exc)
    # R stl / mstl port: decomposition hashes
    daily = train_of("nn5_daily")[:12]
    for per in [(7.0,), (7.0, 30.4375), (7.0, 30.4375, 365.25)]:
        for i, y in enumerate(daily):
            xp, sp, frp = S.r_mstl_parts(np.ascontiguousarray(y), 20, per)
            hashes[f"stl/{len(per)}/{i}"] = sha(xp, sp, [frp])
    # R RNG draws and bld.mbb.bootstrap
    g = B.RRng(0)
    arr["rng/seed0_k100"] = np.array([g.sample1(100) for _ in range(10)])
    for ds, fr, num in [("nn5_daily", 7, 30), ("nn5_weekly", 52, 10)]:
        for i, y in enumerate(train_of(ds)[:3]):
            hashes[f"bld_mbb/{ds}/{i}"] = sha(np.vstack(B.bld_mbb_bootstrap(np.ascontiguousarray(y), fr, num, 7)))
    # LightGBM (lightgbm 4.7.0)
    import lightgbm
    hashes["lightgbm/version"] = lightgbm.__version__
    for ds, lag, h, m in [("nn5_weekly", 12, 8, 52), ("nn5_daily", 21, 56, 7)]:
        train = train_of(ds)
        ref, _ = PG.lightgbm_feat_forecast(train, lag, h, m)
        hashes[f"lightgbm_feat/{ds}/default"] = sha(ref)
        ref2, _ = PG.lightgbm_feat_forecast(train, lag, h, m, max_obs=300, params={"num_iterations": 50})
        hashes[f"lightgbm_feat/{ds}/custom"] = sha(ref2)
    custom = {"num_iterations": 150, "learning_rate": 0.05, "num_leaves": 15, "min_data_in_leaf": 10, "seed": 3}
    for ds, lag, h in [("nn5_weekly", 12, 8), ("nn5_daily", 21, 56)]:
        train = train_of(ds)
        hashes[f"lightgbm/{ds}/default"] = sha(PG.lightgbm_forecast(train, lag, h)[0])
        hashes[f"lightgbm/{ds}/custom"] = sha(PG.lightgbm_forecast(train, lag, h, max_obs=200, params=custom, workers=4)[0])
    hashes["lightgbm_direct/synthetic"] = sha(PG.lightgbm_direct_forecast(series_direct(), 10, 9, 7)[0])
    # statsforecast's mstl decomposition
    from statsforecast.mstl import mstl
    from statsforecast.models import _predict_mstl_seas
    for periods in [(7.0,), (7.0, 30.4)]:
        xsa_all, sf_all = [], []
        pv = sorted({int(round(p)) for p in periods})
        for y in daily:
            mo = mstl(y, pv if len(pv) > 1 else pv[0])
            sf_all.append(_predict_mstl_seas(mo, 14, pv if len(pv) > 1 else pv[0]))
            xsa_all.append(mo[["trend", "remainder"]].sum(axis=1).values)
        arr[f"mstl/{len(periods)}/xsa"] = np.concatenate(xsa_all)
        arr[f"mstl/{len(periods)}/sf"] = np.vstack(sf_all)
    # AutoMFLES and its Lasso
    arr["mfles/forecasts"] = np.concatenate([np.asarray(forecast_one("auto_mfles", y, h, seas, {}), dtype=float)
                                             for y, seas, h in series_mfles()])
    from statsforecast.mfles import get_basis, lasso_nb
    for i, r in enumerate(series_lasso()):
        X = get_basis(r, max(1, int(0.1 * len(r))), -1)
        arr[f"lasso/{i}/X"] = np.asarray(X, dtype=float)
        arr[f"lasso/{i}/fit"] = np.asarray(X @ lasso_nb(X, r, 1.0), dtype=float)
    # intermittent-demand methods (NaN row: the Python engine raised)
    train = series_intermittent()
    for method in ("croston_classic", "croston_sba", "croston_optimized", "tsb", "adida", "imapa"):
        out = np.full((len(train), 5), np.nan)
        for i, y in enumerate(train):
            try:
                out[i] = np.asarray(forecast_one(method, y, 5, (7.0,), {}), dtype=float)
            except Exception:  # noqa: BLE001
                pass
        arr[f"intermittent/{method}"] = out
    # non-default settings through the Python engine
    for k, (method, params) in enumerate(SETTINGS):
        seas = (7.0,) if method != "auto_ces" or params.get("max_season") != 60 else (30.0,)
        job = EngineJob(task="local", method=method, train=series_settings(method), horizon=10, seasonality=seas, params=params)
        arr[f"settings/{k}"] = PythonEngine().run(job).forecasts
    np.savez_compressed(HERE / "reference.npz", **arr)
    (HERE / "reference_hashes.json").write_text(json.dumps(hashes, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{len(arr)} arrays, {len(hashes)} hashes -> {HERE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
