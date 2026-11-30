"""M3/M4 benchmark methods (drift, naive2, comb_shd, Holt, dotm, scum) in the C++ engine, the extra measures and the
ranking module (ranking.py, used by the comparison add-on)."""
import numpy as np
import pandas as pd
import pytest

from tsfstudio import metrics as MT
from tsfstudio import ranking as R
from tsfstudio.engines import CppEngine, EngineJob
from tsfstudio.engines import cpp_engine as C

needs_cpp = pytest.mark.skipif(C.load_lib() is None, reason="native library tsfcore not built")


def seasonal_series(L=96, m=12, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(L)
    return 100 + 0.5 * t + 20 * np.sin(2 * np.pi * t / m) + rng.normal(0, 1, L)


def fc(method, y, h, m):
    f, flags, msg = C.forecast_batch(method, [np.asarray(y, dtype=float)], h, (float(m),))
    assert not flags[0], msg
    return f[0]


# ------------------------------------------------------------------ benchmarks (C++ engine)
@needs_cpp
def test_drift_hand_example():
    np.testing.assert_allclose(fc("drift", [1.0, 3.0, 5.0], 3, 1), [7.0, 9.0, 11.0])
    np.testing.assert_allclose(fc("drift", [4.0], 2, 1), [4.0, 4.0])


@needs_cpp
def test_m4_seasonality_test_and_naive2():
    y = seasonal_series()
    f = fc("naive2", y, 24, 12)
    assert f.shape == (24,) and np.isfinite(f).all()
    np.testing.assert_allclose(f[:12], f[12:])                     # reseasonalised naive: repeats every period
    assert np.ptp(f) > 10                                          # the seasonal pattern is put back
    rng = np.random.default_rng(3)
    w = 50 + np.cumsum(rng.normal(size=80))                        # non-seasonal random walk -> flat naive
    np.testing.assert_allclose(fc("naive2", w, 5, 12), np.full(5, w[-1]))
    y30 = y[:30]                                                   # n < 3m: no seasonality test, flat naive
    np.testing.assert_allclose(fc("naive2", y30, 5, 12), np.full(5, y30[-1]))


@needs_cpp
def test_seasonality_test_long_period_is_non_seasonal_like_r_acf_default():
    t = np.arange(400)
    y = 10 + np.sin(2 * np.pi * t / 52)                            # floor(10*log10(400)) = 26 < 52 -> NA in R -> FALSE
    np.testing.assert_allclose(fc("naive2", y, 5, 52), np.full(5, y[-1]))


@needs_cpp
def test_holt_recovers_a_line_and_damped_flattens():
    y = 5.0 + 2.0 * np.arange(40)
    np.testing.assert_allclose(fc("holt", y, 5, 1), 5.0 + 2.0 * np.arange(40, 45), rtol=1e-4)
    fd = fc("holt_damped", y, 50, 1)
    assert np.all(np.diff(fd) > 0) and np.diff(fd)[-1] < np.diff(fd)[0]   # rising, but damped


@needs_cpp
def test_comb_shd_shape_and_level():
    y = seasonal_series()
    f = fc("comb_shd", y, 12, 12)
    assert f.shape == (12,) and np.isfinite(f).all()
    assert abs(f.mean() - y[-12:].mean()) < 25


@needs_cpp
@pytest.mark.parametrize("method", ["drift", "naive2", "comb_shd", "dotm", "scum"])
def test_benchmark_methods_through_engine(method):
    eng = CppEngine()
    assert method in eng.methods()["local"]
    train = [seasonal_series(L=72, seed=i) for i in range(4)]
    res = eng.run(EngineJob(task="local", method=method, train=train, horizon=6, seasonality=(12.0,)))
    assert res.forecasts.shape == (4, 6) and np.isfinite(res.forecasts).all() and not res.fallbacks, (method, res.notes)


# ------------------------------------------------------------------ ek metrikler (elle hesap)
F = np.array([[2.0, 4.0, 0.0], [1.0, 1.0, 1.0]])
A = np.array([[1.0, 5.0, 0.0], [0.0, 2.0, 4.0]])


def test_extra_metrics_hand_computed():
    np.testing.assert_allclose(MT.mse(F, A), [(1 + 1 + 0) / 3, (1 + 1 + 9) / 3])
    np.testing.assert_allclose(MT.mape(F, A), [100 * (1 + 0.2) / 2, 100 * (0.5 + 0.75) / 2])      # points with a=0 left out
    np.testing.assert_allclose(MT.maape(F, A), [(np.arctan(1) + np.arctan(0.2) + 0) / 3,
                                                (np.pi / 2 + np.arctan(0.5) + np.arctan(0.75)) / 3])
    np.testing.assert_allclose(MT.medae(F, A), [1.0, 1.0])
    np.testing.assert_allclose(MT.me(F, A), [0.0, (1 - 1 - 3) / 3])
    np.testing.assert_allclose(MT.pbias(F, A), [0.0, 100 * (-3) / 6])
    r = MT.rmsle(F, A)
    assert np.isclose(r[0], np.sqrt(((np.log(3) - np.log(2)) ** 2 + (np.log(5) - np.log(6)) ** 2) / 3))
    assert np.isnan(MT.rmsle(np.array([[-1.0, 1.0]]), np.array([[1.0, 1.0]]))[0])
    assert np.isnan(MT.pbias(np.array([[1.0]]), np.array([[0.0]]))[0])


def test_rmsse_hand_computed_and_zero_scale():
    train = [np.array([1.0, 2.0, 4.0]), np.array([3.0, 3.0, 3.0])]       # scale: mean([1, 4]) = 2.5 ; 0
    out = MT.rmsse(F, A, train)
    assert np.isclose(out[0], np.sqrt((2 / 3) / 2.5)) and np.isnan(out[1])


def test_error_table_supports_all_metrics_and_default_set_is_unchanged():
    assert MT.DEFAULT_METRICS == ("SMAPE", "mSMAPE", "MASE", "MAE", "RMSE", "WAPE", "nRMSE_Mean", "nRMSE_Range")
    train = [np.arange(1.0, 10.0), np.arange(2.0, 11.0)]
    tab = MT.compute_error_table(F, A, train, 1, metrics=MT.ALL_METRICS)
    assert list(tab.columns) == list(MT.ALL_METRICS) and len(tab) == 2


def test_ui_registry_covers_all_metrics():
    from tsfstudio.app import models_info as MI
    assert set(MT.ALL_METRICS) <= set(MI.METRICS_INFO)


# ------------------------------------------------------------------ ranking module
def test_mean_ranks_and_friedman_match_scipy():
    from scipy import stats
    rng = np.random.default_rng(0)
    e = pd.DataFrame({"a": rng.random(30), "b": rng.random(30) + 0.3, "c": rng.random(30) + 0.6})
    mr = R.mean_ranks(e)
    assert list(mr.index) == ["a", "b", "c"] and np.isclose(mr.sum(), 6.0)
    fr = R.friedman(e)
    ref = stats.friedmanchisquare(e.a, e.b, e.c)
    assert np.isclose(fr.statistic, ref.statistic) and np.isclose(fr.p_value, ref.pvalue) and fr.n_blocks == 30


def test_incomplete_blocks_are_dropped():
    e = pd.DataFrame({"a": [1.0, np.nan, 1.0], "b": [2.0, 2.0, 2.0], "c": [3.0, 3.0, np.inf]})
    assert R.mean_ranks(e).to_dict() == {"a": 1.0, "b": 2.0, "c": 3.0}
    with pytest.raises(ValueError):
        R.mean_ranks(pd.DataFrame({"a": [np.nan], "b": [1.0]}))


def test_nemenyi_critical_values_match_demsar_table():
    # Demšar (2006), Tablo 5(a), α = 0.05: q = 1.960 (k=2), 2.343 (k=3), 2.728 (k=5), 3.164 (k=10)
    for k, q in ((2, 1.960), (3, 2.343), (5, 2.728), (10, 3.164)):
        cd = R.nemenyi_cd(k, 1)
        assert np.isclose(cd / np.sqrt(k * (k + 1) / 6.0), q, atol=2e-3), k


def test_avg_rel_mae_and_owa():
    mae = pd.DataFrame({"bench": [2.0, 4.0], "m": [1.0, 8.0]})
    out = R.avg_rel_mae(mae, "bench")
    assert np.isclose(out["m"], np.exp((np.log(0.5) + np.log(2.0)) / 2)) and np.isclose(out["bench"], 1.0)
    o = R.owa({"naive2": 0.2, "x": 0.1}, {"naive2": 2.0, "x": 3.0})
    assert np.isclose(o["naive2"], 1.0) and np.isclose(o["x"], 0.5 * (0.5 + 1.5))


def test_rank_stability_splits_ties_evenly():
    rng = np.random.default_rng(2)
    a = rng.random(40)
    e = pd.DataFrame({"x": a, "x_copy": a.copy(), "worse": a + 1.0, "worst": a + 2.0})
    s = R.rank_stability(e, n_boot=100, top_k=1, seed=3)
    assert np.isclose(s.p_first["x"], 0.5) and np.isclose(s.p_first["x_copy"], 0.5)
    assert np.isclose(s.p_top_k.sum(), 1.0)
    s3 = R.rank_stability(e, n_boot=100, top_k=3, seed=3)
    assert np.isclose(s3.p_top_k.sum(), 3.0) and np.isclose(s3.p_top_k["worst"], 0.0)


def test_rank_stability_clear_winner_and_reproducible():
    rng = np.random.default_rng(1)
    e = pd.DataFrame({"best": rng.random(50), "mid": rng.random(50) + 1, "worst": rng.random(50) + 2})
    s = R.rank_stability(e, n_boot=200, top_k=2, seed=7)
    assert s.p_first["best"] == 1.0 and s.p_top_k["worst"] == 0.0 and np.allclose(s.kendall_tau, 1.0)
    s2 = R.rank_stability(e, n_boot=200, top_k=2, seed=7)
    pd.testing.assert_series_equal(s.p_first, s2.p_first)
