"""C++ engine (tsfcore) against stored reference outputs: R's (tests/golden/<case>/r_*, forecasts_*) and the Python
engine's (tests/golden/python_engine, recorded once by its make_reference.py; the Python and R engines are kept in the
`python-edition` branch, where the R reference scripts of tools/r_reference are too).

Skipped when the native library has not been built (cpp/build.ps1, cpp/build.sh).
  * naive, snaive, drift: closed forms; ses, theta: the Python engine's algorithm and optimiser -> agreement to ~1e-9.
  * Holt / damped Holt / Comb S-H-D: same model and closed-form initial state; the optimiser differs (Nelder-Mead instead of
    scipy L-BFGS-B), so the check is fit quality (C++ SSE <= Python SSE + tiny) and decision-level agreement with R.
  * ports of statsforecast 2.1.1 (theta family, CES, MSTL, MFLES, intermittent demand, simple benchmarks): equal to the
    Python engine's statsforecast outputs, most bit for bit (stored as SHA-256 of the float64 bytes).
"""
import hashlib
import importlib.metadata
import json
import re
import sys
from pathlib import Path

import numpy as np
import pytest

from tsfstudio.engines import EngineJob
from tsfstudio.engines import cpp_engine as C
from tsfstudio.metrics import mase, smape

pytestmark = pytest.mark.skipif(C.load_lib() is None, reason="native library tsfcore not built")
G = Path(__file__).parent / "golden"
GOLDEN_LOESS = G / "r_loess"
PY = G / "python_engine"
CASES = [("nn5_weekly", (52.17857142857143,), 8), ("nn5_daily", (7.0,), 56)]
_REF = np.load(PY / "reference.npz")
_HASH = json.loads((PY / "reference_hashes.json").read_text(encoding="utf-8"))


def pyref(key: str) -> np.ndarray:
    """A stored output of the Python engine (tests/golden/python_engine/reference.npz)."""
    return _REF[key]


def sha(*arrays) -> str:
    h = hashlib.sha256()
    for a in arrays:
        h.update(np.ascontiguousarray(np.asarray(a, dtype=np.float64)).tobytes())
    return h.hexdigest()


def assert_same_as_python(key: str, *arrays) -> None:
    """Bit-for-bit equality with a Python-engine output stored as its SHA-256."""
    assert sha(*arrays) == _HASH[key], f"{key}: differs from the Python engine's stored output"


def r_frequency(seasonality) -> int:
    """R's msts frequency: the integer part of the largest seasonal period (at least 1)."""
    return max(1, int(np.floor(max(float(v) for v in seasonality))))


def _lightgbm_reference_version() -> bool:
    """The stored LightGBM forecasts were made with lightgbm 4.7.0; another version may train other trees."""
    try:
        return importlib.metadata.version("lightgbm") == _HASH["lightgbm/version"]
    except importlib.metadata.PackageNotFoundError:
        return False


needs_lgb = pytest.mark.skipif(C.lightgbm_lib_path() is None or not _lightgbm_reference_version(),
                               reason=f"lightgbm {_HASH['lightgbm/version']} (lib_lightgbm of the stored reference) not installed")


def _load(d: Path, stem: str) -> np.ndarray:
    for ext in (".csv", ".csv.gz"):
        if (d / f"{stem}{ext}").is_file():
            return np.loadtxt(d / f"{stem}{ext}", delimiter=",", ndmin=2)
    raise FileNotFoundError(d / stem)


@pytest.fixture(scope="module", params=CASES, ids=[c[0] for c in CASES])
def case(request):
    name, seas, h = request.param
    d = G / name
    return name, seas, h, [r[~np.isnan(r)] for r in _load(d, "train")], _load(d, "actuals")


def _closed_form(method, y, h, seas):
    if method == "naive":
        return np.full(h, y[-1])
    if method == "snaive":
        m = r_frequency(seas)
        m = m if len(y) >= m else 1
        return y[len(y) - m + (np.arange(h) % m)]
    return y[-1] + np.arange(1, h + 1) * (y[-1] - y[0]) / (len(y) - 1)          # drift, as R rwf(drift = TRUE)


@pytest.mark.parametrize("method", ["naive", "snaive", "drift"])
def test_closed_form_methods(case, method):
    name, seas, h, train, _ = case
    f, flags, _ = C.forecast_batch(method, train, h, seas)
    assert not flags.any()
    np.testing.assert_allclose(f, np.vstack([_closed_form(method, y, h, seas) for y in train]), rtol=1e-10, atol=1e-10,
                               err_msg=f"{name}/{method}")


@pytest.mark.parametrize("method", ["ses", "theta"])
def test_ses_theta_match_python(case, method):
    # SES/Theta use the same Brent minimiser (xatol 1e-10) as scipy; a different floating-point summation order can end
    # it at a slightly different alpha inside that tolerance, which moves forecasts by up to ~3e-8 relative on NN5 daily.
    name, seas, h, train, _ = case
    f, flags, _ = C.forecast_batch(method, train, h, seas)
    assert not flags.any()
    np.testing.assert_allclose(f, pyref(f"exact/{name}/{method}"), rtol=1e-6, atol=1e-10, err_msg=f"{name}/{method}")


def test_holt_fit_at_least_as_good_as_python(case):
    """The Python engine fitted Holt (undamped and damped) on the M4-deseasonalised series with scipy; its best SSE and
    the deseasonalised series are stored. The C++ Nelder-Mead fit must be at least as good on every one."""
    name = case[0]
    best = pyref(f"holt/{name}/best_sse")
    xs = np.split(pyref(f"holt/{name}/x"), np.cumsum(pyref(f"holt/{name}/x_len"))[:-1])
    worse = 0
    for x, row in zip(xs, best):
        x = np.ascontiguousarray(x, dtype=np.float64)
        for damped in (False, True):
            sse_c = C.load_lib().tsf_holt_sse(C._ptr(x, C.ctypes.c_double), len(x), int(damped))
            if sse_c > row[int(damped)] * (1 + 1e-7):
                worse += 1
    assert worse == 0, f"{name}: C++ Holt fit worse than Python on {worse} fits"


def test_comb_shd_matches_r_at_decision_level(case):
    name, seas, h, train, act = case
    ref = _load(G / name, "r_m4_comb")
    f, flags, _ = C.forecast_batch("comb_shd", train, h, seas)
    assert not flags.any()
    m = r_frequency(seas)
    for a, b in ((smape(f, act), smape(ref, act)), (mase(f, act, train, m), mase(ref, act, train, m))):
        assert abs(np.nanmean(a) - np.nanmean(b)) / np.nanmean(b) < 0.01, name


def test_ets_reproduces_r_forecast_ets(case):
    """C++ ets is a port of R forecast::ets (9.x). The study's R forecasts (tests/golden/<case>/forecasts_ets) are the
    reference: on NN5 weekly (non-seasonal, m > 24) and daily (m = 7) the same model is chosen and every forecast
    agrees to <= 1e-10 (since the class-3 mean forecasts, R's initstate arithmetic and cpolyroot were ported)."""
    name, seas, h, train, act = case
    ref = _load(G / name, "forecasts_ets")
    f, flags, _ = C.forecast_batch("ets", train, h, seas)
    assert not flags.any()
    rel = np.abs(f - ref) / np.maximum(np.abs(ref), 1e-9)
    assert rel.max() < 1e-10, f"{name}: worst relative difference {rel.max():.2e}"
    m = r_frequency(seas)
    d = abs(np.nanmean(mase(f, act, train, m)) - np.nanmean(mase(ref, act, train, m))) / np.nanmean(mase(ref, act, train, m))
    assert d < 1e-3, name


def test_arima_reproduces_r_auto_arima(case):
    """C++ arima is a port of R forecast::auto.arima (9.0.2) with the study's call chain auto.arima(lambda = 0) ->
    auto.arima() -> auto.arima(seasonal = FALSE). The study's R forecasts are the reference; the same model is chosen
    on all NN5 series and forecasts agree to ~1e-12 (worst ~1e-4). Daily uses the first 12 series to keep the suite
    fast; tools/r_reference/compare_auto_arima.py checks all of them."""
    name, seas, h, train, act = case
    ref = _load(G / name, "forecasts_arima")
    k = len(train) if name == "nn5_weekly" else 12
    f, flags, _ = C.forecast_batch("arima", train[:k], h, seas)
    assert not flags.any()
    rel = np.abs(f - ref[:k]) / np.maximum(np.abs(ref[:k]), 1e-9)
    assert np.median(rel) < 1e-9, f"{name}: median relative difference {np.median(rel):.2e}"
    assert rel.max() < 1e-3, f"{name}: worst relative difference {rel.max():.2e}"


def test_dhr_arima_reproduces_r():
    """C++ dhr_arima = auto.arima(y, xreg = fourier(y, K = 1), seasonal = FALSE), as the study's R code. Against the
    study's weekly R forecasts: same model on all 111 series, forecasts to ~1e-8 (daily, checked with
    tools/r_reference/compare_dhr.py: 111/111, worst 4e-6)."""
    d = G / "nn5_weekly"
    train = [r[~np.isnan(r)] for r in _load(d, "train")]
    ref = _load(d, "forecasts_dhr_arima")
    f, flags, _ = C.forecast_batch("dhr_arima", train, ref.shape[1], (52.17857142857143,))
    assert not flags.any()
    rel = np.abs(f - ref) / np.maximum(np.abs(ref), 1e-9)
    assert np.median(rel) < 1e-9 and rel.max() < 1e-5, f"median {np.median(rel):.2e}, worst {rel.max():.2e}"


def test_r_svd_and_fourier_bit_identical_to_r():
    """stats::arima rotates two or more regressors by svd(xreg)$v. Fourier columns of one harmonic have equal singular
    values, so the basis inside that subspace is whatever LAPACK's dgesdd returns, and it depends on every bit of the
    input: the port of R's LAPACK 3.12.1 path (lapack_svd.cpp) and the correctly rounded Fourier terms must equal R
    exactly (tools/r_reference/svd_reference.R)."""
    lib = C.load_lib()
    dp = C.ctypes.POINTER(C.ctypes.c_double)
    lib.tsf_r_svd.argtypes = [dp, C.ctypes.c_int32, C.ctypes.c_int32, C.ctypes.c_int32, dp, dp]
    lib.tsf_fourier.argtypes = [C.ctypes.c_double, C.ctypes.c_int32, C.ctypes.c_int32, C.ctypes.c_int32, dp]
    d = G / "r_svd"
    for i in range(7):
        X, V, S = _load(d, f"x{i}"), _load(d, f"v{i}"), _load(d, f"d{i}").ravel()
        n, k = X.shape
        xc = np.ascontiguousarray(X.T.reshape(-1))
        v, s = np.zeros(k * k), np.zeros(k)
        assert lib.tsf_r_svd(xc.ctypes.data_as(dp), n, k, 1, v.ctypes.data_as(dp), s.ctypes.data_as(dp)) == 0
        np.testing.assert_array_equal(v.reshape(k, k, order="F"), V, err_msg=f"v{i}")
        np.testing.assert_array_equal(s, S, err_msg=f"d{i}")
    for i, (period, K, n, first) in enumerate([(52.0, 3, 105, 0), (7.0, 3, 735, 0)]):   # x0 and x3 are fourier(y, K)
        X = _load(d, f"x{[0, 3][i]}")
        out = np.zeros(n * 2 * K)
        assert lib.tsf_fourier(period, K, first, n, out.ctypes.data_as(dp)) == 2 * K
        np.testing.assert_array_equal(out.reshape(2 * K, n).T, X)


def test_dhr_arima_k3_reproduces_r():
    """dhr_arima with K = 3 Fourier pairs against R's auto.arima(y, xreg = fourier(y, 3), seasonal = FALSE) on 20 NN5
    weekly series: same model and forecasts to ~1e-6 (before the exact SVD and Fourier terms, 7 of 111 series differed
    by more than 0.1%)."""
    train = [r[~np.isnan(r)] for r in _load(G / "nn5_weekly", "train")][:20]
    ref = _load(G / "nn5_weekly", "r_dhr_k3")
    f, flags, _ = C.forecast_batch("dhr_arima?fourier_k=3", train, 8, (52.17857142857143,))
    assert not flags.any()
    np.testing.assert_allclose(f, ref, rtol=1e-5)
    assert np.median(np.abs(f - ref) / np.abs(ref)) < 1e-8


def test_dhr_arima_r_failure_modes():
    rng = np.random.default_rng(5)
    train = [100 + np.cumsum(rng.normal(size=120)) for _ in range(3)]
    # two seasonal periods with a scalar K: R's fourier() stops, the app falls back to snaive
    f, flags, msg = C.forecast_batch("dhr_arima", train, 7, (7.0, 30.5))
    assert flags.all() and "Number of periods" in msg
    # period 1: 2K > period, fourier() stops
    _, flags, msg = C.forecast_batch("dhr_arima", train, 3, (1.0,))
    assert flags.all() and "K must" in msg
    _, flags, msg = C.forecast_batch("dhr_arima?fourier_k=4", train, 3, (7.0,))      # 2K > period 7
    assert flags.all() and "K must" in msg


def test_tbats_reproduces_r_tbats(case):
    """C++ tbats is a port of R forecast::tbats (9.0.2) with its BATS alternative, ARMA errors, harmonic search and
    Guerrero lambda. Against the study's R forecasts (tests/golden/<case>/forecasts_tbats): all 111 weekly and 111 daily
    series agree to <= 1.3e-9 (median ~2e-15); a subset keeps the suite fast."""
    name, seas, h, train, _ = case
    ref = _load(G / name, "forecasts_tbats")
    k = 30 if name == "nn5_weekly" else 10
    f, flags, _ = C.forecast_batch("tbats", train[:k], h, seas)
    assert not flags.any()
    rel = np.abs(f - ref[:k]) / np.maximum(np.abs(ref[:k]), 1e-9)
    assert rel.max() < 1e-6, f"{name}: worst relative difference {rel.max():.2e}"


def test_pooled_regression_matches_r_and_python():
    """Global pooled regression (mean-normalised lag rows of all series, OLS without intercept, R glm's aliasing,
    recursive forecasts): equal to the study's R forecasts and to the Python engine to ~1e-14."""
    for name, lag, h in (("nn5_weekly", 65, 8), ("nn5_daily", 9, 56)):
        train = [r[~np.isnan(r)] for r in _load(G / name, "train")]
        f, aliased = C.pooled_regression(train, lag, h)
        ref = _load(G / name, f"forecasts_pooled_regression_lag_{lag}")
        assert not aliased
        np.testing.assert_allclose(f, ref, rtol=1e-12, atol=0, err_msg=name)
    # collinear lags: two series that are exact geometric sequences make Lag2.. linear in Lag1 -> aliased, as R glm
    train = [10.0 * 1.01 ** np.arange(40), 5.0 * 1.01 ** np.arange(30)]
    f, aliased = C.pooled_regression(train, 4, 3)
    py = pyref("pooled/collinear")
    assert aliased == list(pyref("pooled/collinear_aliased")) and aliased
    np.testing.assert_allclose(f, py, rtol=1e-10)
    eng = C.CppEngine()
    r = eng.run(EngineJob(task="global", method="pooled_regression", train=train, horizon=3, seasonality=(1.0,), lag=4))
    np.testing.assert_allclose(r.forecasts, py, rtol=1e-10)
    assert any("linearly dependent" in n for n in r.notes)


@pytest.mark.skipif(C.catboost_paths() is None, reason="CatBoost binaries (third_party/catboost) not downloaded")
def test_catboost_bit_identical_to_python():
    """C++ catboost (same data pipeline, CatBoost CLI training, model-library prediction) gives the Python engine's
    CatBoost forecasts bit for bit (NN5 weekly and daily, all series: identical; stored: 30 weekly series, catboost 1.2.10)."""
    train = [r[~np.isnan(r)] for r in _load(G / "nn5_weekly", "train")][:30]
    f = C.catboost(train, 12, 8, threads=4)
    py = pyref("catboost/nn5_weekly")
    np.testing.assert_array_equal(f, py)
    r = C.CppEngine().run(EngineJob(task="global", method="catboost", train=train, horizon=8, seasonality=(1.0,), lag=12, workers=4))
    np.testing.assert_array_equal(r.forecasts, py)
    # settings: iterations, learning_rate and depth go to `catboost fit`; the forecasts are those of the catboost Python
    # package (1.2.10) with the same arguments (tests/golden/python_engine/catboost_settings.npz), bit for bit
    stored = np.load(PY / "catboost_settings.npz")
    assert len(stored.files) == 5
    for key in stored.files:
        params = {}                                         # the key lists the arguments: "iterations=300_learning_rate=0.1_depth=8"
        for name in ("iterations", "learning_rate", "depth"):
            m = re.search(rf"{name}=([0-9.]+)", key)
            if m:
                params[name] = float(m.group(1)) if name == "learning_rate" else int(m.group(1))
        r = C.CppEngine().run(EngineJob(task="global", method="catboost", train=train, horizon=8, seasonality=(1.0,), lag=12,
                                        workers=4, params={"catboost": params}))
        np.testing.assert_array_equal(r.forecasts, stored[key], err_msg=key)
        assert not np.allclose(r.forecasts, py), key
    for bad in ({"depth": 40}, {"iterations": 0}, {"learning_rate": 2}, {"l2_leaf_reg": 3}, {"depth": 2.5}):
        with pytest.raises(C.EngineError):
            C.catboost(train, 12, 8, params=bad)


@pytest.mark.parametrize("method", ["stl_ets", "stl_arima"])
def test_stl_models_reproduce_r_stlf(case, method):
    """C++ stl_ets / stl_arima = R forecast(mstl(msts(y, periods)), method = "ets" / "arima") (forecast 9.0.2,
    tools/r_reference/stlf_reference.R). stl_ets: all 222 series <= 1e-9. stl_arima: 221 of 222 series <= 1e-6; one
    daily series (108), whose auto.arima estimate is ill-conditioned, differs by 0.26%."""
    name, seas, h, train, _ = case
    ref = _load(G / name, f"r_stlf_{method.split('_')[1]}")
    f, flags, _ = C.forecast_batch(method, train, h, seas)
    assert not flags.any()
    rel = (np.abs(f - ref) / np.maximum(np.abs(ref), 1e-9)).max(axis=1)
    tol = 1e-10 if method == "stl_ets" else 1e-6
    assert (rel > tol).sum() <= (0 if method == "stl_ets" else 1) and rel.max() < 5e-3, f"{name}: worst {rel.max():.2e}"


def test_stl_decomposition_python_equals_cpp():
    """The Python engine's R stl / mstl port (r_stl.py) and the C++ one give the same decomposition bit for bit, for
    one and several periods (periods >= n/2 dropped as in R); R's errors are raised. The Python decompositions are
    stored as SHA-256 hashes."""
    import ctypes
    lib = C.load_lib()
    dp = ctypes.POINTER(ctypes.c_double)
    lib.tsf_stlf_parts.restype = ctypes.c_int32
    lib.tsf_stlf_parts.argtypes = [dp, ctypes.c_int32, dp, ctypes.c_int32, ctypes.c_int32, dp, dp]
    train = [r[~np.isnan(r)] for r in _load(G / "nn5_daily", "train")][:12]
    for per in [(7.0,), (7.0, 30.4375), (7.0, 30.4375, 365.25)]:
        for i, y in enumerate(train):
            y = np.ascontiguousarray(y)
            pp = np.asarray(per)
            xa, sa = np.zeros(len(y)), np.zeros(20)
            fr = lib.tsf_stlf_parts(y.ctypes.data_as(dp), len(y), pp.ctypes.data_as(dp), len(pp), 20,
                                    xa.ctypes.data_as(dp), sa.ctypes.data_as(dp))
            assert_same_as_python(f"stl/{len(per)}/{i}", xa, sa, [fr])
    _, flags, msg = C.forecast_batch("stl_ets", [np.arange(14.0)], 3, (7.0,))     # n <= 2 * period
    assert flags.all() and "less than two periods" in msg
    _, flags, msg = C.forecast_batch("stl_arima", [np.arange(30.0)], 3, (1.0,))   # not seasonal
    assert flags.all() and "not a seasonal" in msg


def test_bagged_ets_reproduces_r_bagged_ets():
    """C++ bagged_ets = R forecast(baggedETS(msts(y, 52.18)), 8)$mean after set.seed(0) (forecast 9.0.2,
    tools/r_reference/bagged_reference.R): R's Mersenne-Twister and sample() are reproduced, so all 111 NN5 weekly
    series agree to <= 1e-10 (median ~3e-15)."""
    train = [r[~np.isnan(r)] for r in _load(G / "nn5_weekly", "train")]
    ref = _load(G / "nn5_weekly", "r_bagged_ets")
    f, flags, _ = C.forecast_batch("bagged_ets", train, ref.shape[1], (52.17857142857143,))
    assert not flags.any()
    rel = np.abs(f - ref) / np.maximum(np.abs(ref), 1e-9)
    assert rel.max() < 1e-10 and np.median(rel) < 1e-13, f"worst {rel.max():.2e}"
    # Daily (R: 5473 s): all 111 series <= 1e-13 with the exact ETS. Slow, so only checked against the stored output
    # of a few series here.
    tr = [r[~np.isnan(r)] for r in _load(G / "nn5_daily", "train")]
    refd = _load(G / "nn5_daily", "r_bagged_ets")
    idx = [0, 1, 2, 3]
    fd, flags, _ = C.forecast_batch("bagged_ets", [tr[i] for i in idx], refd.shape[1], (7.0,))
    assert not flags.any()
    np.testing.assert_allclose(fd, refd[idx], rtol=1e-12)


def test_non_default_settings_reproduce_r():
    """Stored R output (tools/r_reference/settings_reference.R): set.seed(5); baggedETS(y, bootstrapped_series =
    bld.mbb.bootstrap(y, 20)) on msts(y, 52.18); ets(y, "MAN") (Holt, error_type M) on the weekly series; ets(y, "MAM")
    (Holt-Winters, error_type M) on the last 200 days of the positive daily series."""
    wk = [r[~np.isnan(r)] for r in _load(G / "nn5_weekly", "train")][:10]
    f, flags, _ = C.forecast_batch("bagged_ets?n_boot=20&seed=5", wk, 8, (52.17857142857143,))
    assert not flags.any()
    np.testing.assert_allclose(f, _load(G / "nn5_weekly", "r_bagged_ets_n20_s5"), rtol=1e-10)
    f, flags, _ = C.forecast_batch("holt_ets?error_type=M", wk, 8, (52.17857142857143,))
    assert not flags.any()
    np.testing.assert_allclose(f, _load(G / "nn5_weekly", "r_ets_man"), rtol=1e-10)
    dy = [r[~np.isnan(r)][-200:] for r in _load(G / "nn5_daily", "train")]
    dy = [y for y in dy if y.min() > 0][:6]
    f, flags, _ = C.forecast_batch("holt_winters?error_type=M", dy, 8, (7.0,))
    assert not flags.any()
    np.testing.assert_allclose(f, _load(G / "nn5_daily", "r_ets_mam"), rtol=1e-10)


def test_bagged_bootstrap_python_equals_cpp_and_r_rng():
    """The Python engine's bootstrap (r_boot.py) and the C++ one are identical bit for bit, and so are their R RNG
    draws (both were checked against R 4.6.2's set.seed / sample and bld.mbb.bootstrap output during development)."""
    import ctypes
    lib = C.load_lib()
    dp = ctypes.POINTER(ctypes.c_double)
    lib.tsf_r_rng.argtypes = [ctypes.c_uint32, ctypes.c_int32, ctypes.c_int32, dp]
    o = np.zeros(20)
    lib.tsf_r_rng(0, 10, 100, o.ctypes.data_as(dp))
    assert list(o[10:].astype(int)) == list(pyref("rng/seed0_k100"))
    lib.tsf_bld_mbb.restype = ctypes.c_int32
    lib.tsf_bld_mbb.argtypes = [dp, ctypes.c_int32, ctypes.c_int32, ctypes.c_int32, ctypes.c_uint32, dp, ctypes.c_char_p,
                                ctypes.c_int32]
    for ds, fr, num in [("nn5_daily", 7, 30), ("nn5_weekly", 52, 10)]:
        for i, y in enumerate([r[~np.isnan(r)] for r in _load(G / ds, "train")][:3]):
            y = np.ascontiguousarray(y)
            out = np.zeros(num * len(y))
            msg = ctypes.create_string_buffer(256)
            assert lib.tsf_bld_mbb(y.ctypes.data_as(dp), len(y), fr, num, 7, out.ctypes.data_as(dp), msg, 256) == 0
            key = f"bld_mbb/{ds}/{i}"
            if sys.platform.startswith("linux"):
                assert_same_as_python(key, out.reshape(num, -1))
            else:
                # The stored outputs were made on Linux; R's pow under Windows' x87 precision differs in the last bit
                # for some elements (cpp/README.md, row 7d), so off Linux the check is to rounding.
                np.testing.assert_allclose(out.reshape(num, -1), pyref(key), rtol=1e-12, atol=0)


def _rows(path):
    import gzip
    with gzip.open(path, "rt") as f:
        return [np.array([np.nan if v == "NA" else float(v) for v in line.strip().split(",")]) for line in f if line.strip()]


def test_loess_equals_r_bit_for_bit():
    """loess(y ~ seq_along(y), span = 6/n, degree = 1)$fitted (R 4.6.2, tools/r_reference/loess_reference.R) for 128
    series of length 8..735 (random walks and integer counts): the C++ port (k-d tree, vertex fits with LINPACK QR/SVD,
    Hermite interpolation) gives R's values bit for bit."""
    import ctypes
    lib = C.load_lib()
    dp = ctypes.POINTER(ctypes.c_double)
    lib.tsf_loess.restype = ctypes.c_int32
    lib.tsf_loess.argtypes = [dp, dp, ctypes.c_int32, ctypes.c_double, dp]
    X, R = _rows(GOLDEN_LOESS / "loess_in.csv.gz"), _rows(GOLDEN_LOESS / "r_loess_fitted.csv.gz")
    for i, (r, ref) in enumerate(zip(X, R)):
        y = np.ascontiguousarray(r[~np.isnan(r)])
        n = len(y)
        x = np.arange(1, n + 1, dtype=float)
        out = np.zeros(n)
        assert lib.tsf_loess(x.ctypes.data_as(dp), y.ctypes.data_as(dp), n, 6.0 / n, out.ctypes.data_as(dp)) == 0
        assert np.array_equal(out, ref), f"C++ row {i} (n = {n})"


def test_bagged_ets_non_seasonal_reproduces_r():
    """Non-seasonal bagged_ets (R's loess path) on 41 synthetic yearly series (n 13..47, with zeros and integer
    data): C++ = R baggedETS after set.seed(0) to <= 1e-10 (R 31 s, C++ 0.5 s); bootstrap series bit-identical to
    R's (needs the 64-bit x87 precision R runs with, see rstats.hpp)."""
    import ctypes
    train = [r[~np.isnan(r)] for r in _rows(GOLDEN_LOESS / "yearly_train.csv.gz")]
    ref = np.vstack(_rows(GOLDEN_LOESS / "r_bagged_ets_yearly.csv.gz"))
    f, flags, _ = C.forecast_batch("bagged_ets", train, ref.shape[1], (1.0,))
    assert not flags.any()
    assert (np.abs(f - ref) / np.abs(ref)).max() < 1e-10
    boot = np.vstack(_rows(GOLDEN_LOESS / "r_bld_mbb_yearly2_seed0.csv.gz"))
    lib = C.load_lib()
    dp = ctypes.POINTER(ctypes.c_double)
    lib.tsf_bld_mbb.restype = ctypes.c_int32
    lib.tsf_bld_mbb.argtypes = [dp, ctypes.c_int32, ctypes.c_int32, ctypes.c_int32, ctypes.c_uint32, dp, ctypes.c_char_p,
                                ctypes.c_int32]
    y = np.ascontiguousarray(train[1])
    out = np.zeros(30 * len(y))
    msg = ctypes.create_string_buffer(256)
    assert lib.tsf_bld_mbb(y.ctypes.data_as(dp), len(y), 1, 30, 0, out.ctypes.data_as(dp), msg, 256) == 0
    assert np.array_equal(out.reshape(30, -1), boot)


@pytest.mark.parametrize("method,ref", [("ets", "r_ets_zzz"), ("holt_ets", "r_ets_aan")])
def test_ets_small_samples_reproduce_r(method, ref):
    """ets() on 60 series of 3..12 observations (n <= npars + 4: R's HoltWintersZZ branch, SES / Holt fitted by
    optim(method = "L-BFGS-B"), the one with the smaller sigma2 kept) and ets(model = "AAN"): the C++ port (L-BFGS-B
    from R's lbfgsb.c with optim's bounded finite differences) gives R's forecasts to <= 1e-10, most bit for bit."""
    train = [r[~np.isnan(r)] for r in _rows(G / "r_small" / "small_train.csv.gz")]
    R = np.vstack(_rows(G / "r_small" / f"{ref}.csv.gz"))
    f, flags, _ = C.forecast_batch(method, train, R.shape[1], (1.0,))
    assert not flags.any()
    rel = np.abs(f - R) / np.maximum(np.abs(R), 1e-9)
    assert rel.max() < 1e-10
    assert sum(np.array_equal(f[i], R[i]) for i in range(len(R))) >= len(R) // 2


@pytest.mark.parametrize("method", ["thief", "mapa"])
@pytest.mark.parametrize("data,m,h", [("monthly", 12, 18), ("quarterly", 4, 8)])
def test_temporal_aggregation_reproduces_r(method, data, m, h):
    """C++ thief / mapa = R thief::thief(usemodel = "ets") / MAPA::mapa(comb = "w.mean", hybrid = TRUE, type = "ets")
    on msts(y, m) (tools/r_reference/temporal_reference.R; thief 0.3, MAPA 2.1.0) for 38 monthly and 29 quarterly
    synthetic series: <= 1e-12 (the ETS port, incl. its small-sample branch and class-3 mean forecasts, equals R; the
    thief reconciliation is a dense Cholesky where R uses a sparse LU).

    The references were made by R on Windows. Off Windows one quarterly series (row 3, n = 18) differs by ~1.4e-6
    (thief) / ~1.2e-6 (mapa), a libm effect and not a defect; see TEMPORAL_LIBM_SENSITIVE."""
    d = G / "r_temporal"
    train = [r[~np.isnan(r)] for r in _rows(d / f"{data}_train.csv.gz")]
    R = np.vstack(_rows(d / f"{data}_{method}.csv.gz"))
    f, flags, _ = C.forecast_batch(method, train, h, (float(m),))
    assert not flags.any()
    rel = (np.abs(f - R) / np.abs(R)).max(axis=1)
    loose = set() if sys.platform == "win32" else TEMPORAL_LIBM_SENSITIVE.get(data, set())
    strict = [i for i in range(len(R)) if i not in loose]
    assert rel[strict].max() < 1e-12
    for i in loose:
        assert rel[i] < 1e-5, (data, i, rel[i])


# Series of tests/golden/r_temporal whose Windows-R reference cannot be met to 1e-12 with another C library.
# Quarterly row 3 (n = 18): both thief and mapa use ets() on the quarterly series itself, and that fit is ETS(M,N,A)
# with alpha = 2.2e-4 and gamma = 1.2e-4, close to their 1e-4 lower bounds. With phi = 1 the characteristic
# polynomial checked by admissible() has an exact root at z = 1. R_cpolyroot (cpoly.cpp) computes its modulus as
# 1 + O(1e-10), against the cut-off 1 + 1e-10, so for some Nelder-Mead trial points the accept/reject decision
# depends on the last bit of hypot() inside cpolyroot. Measured on Linux (glibc 2.39, GCC 13):
#   * trial point 396 of the ETS(M,N,A) fit (alpha = 0.000221208238335614, gamma = 0.000118434776585177) has
#     |z| - 1 = 1.002e-10 (rejected) with glibc's hypot and 0.998e-10 (accepted) with sqrt(x*x + y*y). From there
#     the simplex takes a different path to another point of the flat likelihood valley (lik 105.4567,
#     reltol 1.5e-8), and the quarterly forecasts move by 1.4e-6.
#   * with cpolyroot's hypot replaced by sqrt(x*x + y*y) (the experiment only, not shipped), all 29 quarterly series
#     equal the Windows-R reference to <= 1.3e-15. The monthly series do not change.
#   * the levels aggregated over 2 and 4 quarters cannot explain the difference: it is not in the span of their
#     reconciliation columns, which leave 98-99% of it unexplained. 1-ulp changes of their inputs move their
#     forecasts by <= 6e-13. The same 1-ulp changes on the quarterly series move its forecasts by up to 6e-6.
# The library keeps the system's hypot() on purpose: R on Linux (the R engine on a cluster) uses glibc's as well.
# On Windows the 1e-12 bound applies to every series. Elsewhere the listed series must be within 1e-5: that is above
# the 6e-6 one-ulp sensitivity, and a wrong model or a wrong reconciliation would be off by far more.
TEMPORAL_LIBM_SENSITIVE = {"quarterly": {3}}


def test_native_method_table_covers_engine_methods():
    """tsf_methods() / tsf_version() are generated from capi.cpp's METHODS table: every local method the engine offers
    is in it, without duplicates, and tsf_version() keeps the "tsfcore X.Y.Z (" prefix that web/worker.js splits on."""
    lib = C.load_lib()
    names = lib.tsf_methods().decode().split(",")
    assert len(names) == len(set(names))
    assert set(C.CppEngine.LOCAL_METHODS) <= set(names)
    version = lib.tsf_version().decode()
    assert version.startswith("tsfcore ") and version.endswith(")")
    assert version.split(" (", 1)[1][:-1].split(", ") == names


def test_thief_fails_like_r_for_prime_periods():
    """R's thief stops ("non-conformable arguments") when only the annual level exists (m prime, e.g. daily m = 7):
    hts' LU drops the single aggregate row to a vector. The C++ engine raises the same, so the series falls back."""
    y = 100 + np.sin(np.arange(70) * 2 * np.pi / 7) * 10
    _, flags, msg = C.forecast_batch("thief", [y], 14, (7.0,))
    assert flags.all() and "non-conformable" in msg


def test_ets_class3_mean_forecasts_reproduce_r_daily():
    """forecast.ets() returns class-3 mean forecasts for M?M models (forecast:::class3, with sigma2 terms and, for a
    damped trend, l + b at step 1); with that, the initial states from R's decompose / lsfit / lm (dqrls) and R's
    cpolyroot in the admissibility test, all 111 NN5 daily ETS forecasts equal R's to <= 1e-12 (the four
    multiplicative-season series used to differ by up to 0.6%)."""
    name, seas, h = "nn5_daily", (7.0,), 56
    train = [r[~np.isnan(r)] for r in _load(G / name, "train")]
    ref = _load(G / name, "forecasts_ets")
    f, flags, _ = C.forecast_batch("ets", train, ref.shape[1], seas)
    assert not flags.any()
    assert (np.abs(f - ref) / np.abs(ref)).max() < 1e-12


@needs_lgb
@pytest.mark.parametrize("dataset,lag,h,m", [("nn5_weekly", 12, 8, 52), ("nn5_daily", 21, 56, 7)])
def test_lightgbm_feat_bit_identical_to_python(dataset, lag, h, m):
    """C++ lightgbm_feat builds the Python engine's M5-style features (lags, seasonal lags, rolling mean / sd with
    sequential sums, season position) and gives its forecasts bit for bit; weekly drops the seasonal features
    (m = 52 needs 156 observations), daily keeps them. Too short series raise the same error."""
    train = [r[~np.isnan(r)] for r in _load(G / dataset, "train")]
    assert_same_as_python(f"lightgbm_feat/{dataset}/default", C.lightgbm_feat(train, lag, h, m))
    job = EngineJob(task="global", method="lightgbm_feat", train=train, horizon=h, seasonality=(float(m),), lag=lag,
                    params={"max_obs": 300, "lightgbm": {"num_iterations": 50}})
    assert_same_as_python(f"lightgbm_feat/{dataset}/custom", C.CppEngine().run(job).forecasts)
    with pytest.raises(Exception, match="too short for the LightGBM features"):
        C.lightgbm_feat([np.arange(1.0, 9.0)] * 3, 4, 3, 7)    # 8 values: needs > max(lag 4, w2 8)


@needs_lgb
@pytest.mark.parametrize("dataset,lag,h", [("nn5_weekly", 12, 8), ("nn5_daily", 21, 56)])
def test_lightgbm_bit_identical_to_python(dataset, lag, h):
    """C++ lightgbm (same data pipeline and parameter string, LightGBM C API from C++) gives the Python engine's
    forecasts bit for bit, with default and custom parameters, on all NN5 series."""
    train = [r[~np.isnan(r)] for r in _load(G / dataset, "train")]
    f = C.lightgbm(train, lag, h)
    assert_same_as_python(f"lightgbm/{dataset}/default", f)
    custom = {"num_iterations": 150, "learning_rate": 0.05, "num_leaves": 15, "min_data_in_leaf": 10, "seed": 3}
    job = EngineJob(task="global", method="lightgbm", train=train, horizon=h, seasonality=(1.0,), lag=lag, workers=4,
                    params={"max_obs": 200, "lightgbm": custom})
    f2 = C.CppEngine().run(job).forecasts
    assert_same_as_python(f"lightgbm/{dataset}/custom", f2)
    assert not np.array_equal(f, f2)
    with pytest.raises(Exception, match="Unknown LightGBM parameter"):
        C.CppEngine().run(EngineJob(task="global", method="lightgbm", train=train, horizon=h, seasonality=(1.0,), lag=lag,
                                    params={"lightgbm": {"max_depth": 4}}))


@pytest.mark.parametrize("method", ["historic_average", "window_average", "seasonal_window_average", "seasonal_es"])
def test_simple_benchmarks_match_python_bit_for_bit(case, method):
    """Ports of statsforecast's HistoricAverage, WindowAverage, SeasonalWindowAverage,
    and SeasonalExponentialSmoothingOptimized (numpy summation order kept): identical forecasts."""
    name, seas, h, train, _ = case
    f, flags, _ = C.forecast_batch(method, train, h, seas)
    assert not flags.any()
    assert_same_as_python(f"simple/{name}/{method}", f)


def test_holt_ets_reproduces_r_ets_aan():
    """C++ holt_ets = R ets(y, model = "AAN") through the ets port (undamped and damped trend by AICc). Reference: R 9.0.2
    on NN5 daily (tests/golden/nn5_daily/r_ets_aan), 34 ETS(A,A,N) and 77 ETS(A,Ad,N) fits: equal to ~1e-12.
    statsforecast's Holt (Python engine) differs from R by ~0.3%."""
    train = [r[~np.isnan(r)] for r in _load(G / "nn5_daily", "train")]
    ref = _load(G / "nn5_daily", "r_ets_aan")
    f, flags, _ = C.forecast_batch("holt_ets", train, ref.shape[1], (7.0,))
    assert not flags.any()
    np.testing.assert_allclose(f, ref, rtol=1e-9, atol=0)


def test_holt_winters_reproduces_r_ets_aaa():
    """C++ holt_winters = R ets(y, model = "AAA") (damped / undamped by AICc) through the C++ ets port. Reference:
    R 9.0.2 forecasts on NN5 daily (tests/golden/nn5_daily/r_ets_aaa). statsforecast's HoltWinters, which the
    Python engine uses, differs from R by ~1% here; the C++ version follows R, as the C++ ets does."""
    d = G / "nn5_daily"
    train = [r[~np.isnan(r)] for r in _load(d, "train")]
    ref = _load(d, "r_ets_aaa")
    f, flags, _ = C.forecast_batch("holt_winters", train, ref.shape[1], (7.0,))
    assert not flags.any()
    rel = np.abs(f - ref) / np.maximum(np.abs(ref), 1e-9)
    assert rel.max() < 1e-9, f"worst {rel.max():.2e}"            # exact since the damped-forecast fix
    # weekly: period 52 > 24, so no usable season -> "Nonseasonal data" and the snaive fallback, as statsforecast
    w = [r[~np.isnan(r)] for r in _load(G / "nn5_weekly", "train")][:5]
    _, flags, msg = C.forecast_batch("holt_winters", w, 8, (52.17857142857143,))
    assert flags.all() and "Nonseasonal" in msg


def test_dotm_matches_python_engine(case):
    """C++ dotm ports statsforecast 2.1.1's DynamicOptimizedTheta (theta recursion, its Nelder-Mead, statsmodels'
    seasonal test and decomposition): forecasts equal the Python engine's to machine precision (~1e-15)."""
    name, seas, h, train, _ = case
    sub = train if name == "nn5_weekly" else train[:20]
    f, flags, _ = C.forecast_batch("dotm", sub, h, seas)
    assert not flags.any()
    py = pyref(f"sf/{name}/dotm")
    np.testing.assert_allclose(f, py, rtol=1e-11, atol=0, err_msg=name)


def test_auto_theta_matches_python_engine(case):
    """C++ auto_theta = statsforecast AutoTheta (STM / OTM / DSTM / DOTM by in-sample mse) on the theta port used by
    dotm: equal to the Python engine to machine precision."""
    name, seas, h, train, _ = case
    sub = train if name == "nn5_weekly" else train[:15]
    f, flags, _ = C.forecast_batch("auto_theta", sub, h, seas)
    assert not flags.any()
    py = pyref(f"sf/{name}/auto_theta")
    np.testing.assert_allclose(f, py, rtol=1e-11, atol=0, err_msg=name)


@pytest.mark.parametrize("method", ["stm", "otm", "dstm"])
def test_theta_variants_match_python_engine(case, method):
    """C++ stm / otm / dstm = statsforecast Theta, OptimizedTheta and DynamicTheta (auto_theta with one model) on the
    theta port used by dotm: equal to the Python engine to machine precision."""
    name, seas, h, train, _ = case
    sub = train if name == "nn5_weekly" else train[:15]
    f, flags, _ = C.forecast_batch(method, sub, h, seas)
    assert not flags.any()
    py = pyref(f"sf/{name}/{method}")
    np.testing.assert_allclose(f, py, rtol=1e-11, atol=0, err_msg=f"{method} {name}")


@pytest.mark.parametrize("periods", [(7.0,), (7.0, 30.4)])
def test_mstl_decomposition_matches_statsforecast(periods):
    """C++ mstl: the decomposition (trend + remainder, seasonal naive forecasts) equals statsforecast's mstl() with
    statsmodels' STL to machine precision (stored statsforecast output); the trend is then forecast with the C++ ets
    (R's ets, model "ZZN")."""
    train = [r[~np.isnan(r)] for r in _load(G / "nn5_daily", "train")][:12]
    lib, dp, h = C.load_lib(), C.ctypes.POINTER(C.ctypes.c_double), 14
    pp = np.ascontiguousarray(periods, dtype=float)
    xsa_all = np.split(pyref(f"mstl/{len(periods)}/xsa"), np.cumsum([len(y) for y in train])[:-1])
    sf_all = pyref(f"mstl/{len(periods)}/sf")
    for y, xsa_ref, sf_ref in zip(train, xsa_all, sf_all):
        yy, xsa, sf = np.ascontiguousarray(y), np.zeros(len(y)), np.zeros(h)
        assert lib.tsf_mstl_parts(yy.ctypes.data_as(dp), len(y), pp.ctypes.data_as(dp), len(pp), h,
                                  xsa.ctypes.data_as(dp), sf.ctypes.data_as(dp)) == 0
        np.testing.assert_allclose(xsa, xsa_ref, rtol=0, atol=1e-12 * np.abs(y).max())
        np.testing.assert_allclose(sf, sf_ref, rtol=0, atol=1e-12 * np.abs(y).max())
    f, flags, _ = C.forecast_batch("mstl", train, h, periods)
    assert not flags.any() and np.isfinite(f).all()
    _, flags, msg = C.forecast_batch("mstl", [np.arange(10.0)], 3, (7.0,))   # 2 * 7 > 10: no valid period
    assert flags.all() and "no valid seasonal period" in msg


def _mfles_series():
    rng = np.random.default_rng(4)
    items = [(r, (52.17857142857143,), 8) for r in [r[~np.isnan(r)] for r in _load(G / "nn5_weekly", "train")][:20]]
    for k in range(24):
        n = int(rng.integers(12, 120))
        m = [1, 4, 7, 12][k % 4]
        t = np.arange(n)
        y = 50 + 0.1 * t + 8 * np.sin(2 * np.pi * t / max(m, 2)) + rng.normal(0, 3, n)
        items.append((y - (60 if k % 6 == 0 else 0), (float(m),), 10))
    return items


def test_auto_mfles_matches_python_engine():
    """C++ auto_mfles ports statsforecast 2.1.1's AutoMFLES (MFLES boosting, configuration grid, rolling-origin
    selection) with scikit-learn's Lasso coordinate descent: forecasts equal the Python engine's to machine precision,
    including short series whose validation windows are shorter than the season."""
    items = _mfles_series()
    refs = np.split(pyref("mfles/forecasts"), np.cumsum([h for _, _, h in items])[:-1])
    for (y, seas, h), py in zip(items, refs):
        f, flags, _ = C.forecast_batch("auto_mfles", [y], h, seas)
        assert not flags[0]
        np.testing.assert_allclose(f[0], py, rtol=1e-10, atol=1e-10 * np.abs(py).max())


def test_lasso_matches_sklearn():
    """The C++ Lasso (coordinate descent) against statsforecast's lasso_nb (scikit-learn's algorithm) on its MFLES
    basis matrices: the same fitted values (stored inputs and outputs, 8 random walks)."""
    lib, dp = C.load_lib(), C.ctypes.POINTER(C.ctypes.c_double)
    rng = np.random.default_rng(9)
    for i in range(8):
        n = int(rng.integers(20, 120))
        r = np.cumsum(rng.normal(size=n))
        X, fit = pyref(f"lasso/{i}/X"), pyref(f"lasso/{i}/fit")
        assert X.shape[0] == n
        Xf, out = np.asfortranarray(X), np.zeros(X.shape[1])
        lib.tsf_lasso(Xf.ctypes.data_as(dp), n, X.shape[1], np.ascontiguousarray(r).ctypes.data_as(dp),
                      C.ctypes.c_double(1.0), out.ctypes.data_as(dp))
        np.testing.assert_allclose(X @ out, fit, rtol=0, atol=1e-12 * np.abs(fit).max())


def test_auto_ces_matches_python_engine(case):
    """C++ auto_ces ports statsforecast 2.1.1's AutoCES (model "Z": N / S / P / F by AICc, three-pass fit, its
    Nelder-Mead): forecasts equal the Python engine's (weekly bit for bit, daily to ~1e-10)."""
    name, seas, h, train, _ = case
    sub = train if name == "nn5_weekly" else train[:25]
    f, flags, _ = C.forecast_batch("auto_ces", sub, h, seas)
    assert not flags.any()
    py = pyref(f"sf/{name}/auto_ces")
    np.testing.assert_allclose(f, py, rtol=1e-8, atol=0, err_msg=name)


def test_scum_is_median_of_cpp_components():
    """C++ scum = pointwise median of the C++ ets, auto_ces, arima and dotm forecasts (the Python engine's rule); the
    components are the validated C++ ports (ets/arima reproduce R, auto_ces/dotm statsforecast)."""
    d = G / "nn5_weekly"
    train = [r[~np.isnan(r)] for r in _load(d, "train")][:40]
    seas = (52.17857142857143,)
    s, flags, _ = C.forecast_batch("scum", train, 8, seas)
    assert not flags.any()
    comps = [C.forecast_batch(mth, train, 8, seas)[0] for mth in ("ets", "auto_ces", "arima", "dotm")]
    np.testing.assert_array_equal(s, np.median(np.stack(comps), axis=0))


def test_scum_component_failures():
    # short series: some components fail (dotm needs > 3 observations, auto_ces > 2); scum takes the median of those
    # that succeed, and falls back (error) when fewer than two do. ets (R's small-sample HoltWintersZZ branch, = R even
    # for n = 1) and arima always succeed here, so the fallback branch is not reached with these data.
    base = [10.0, 12, 11, 13, 12, 14]
    seen_fallback = seen_partial = False
    for n in range(1, 7):
        y = [np.array(base[:n])]
        s, flags, msg = C.forecast_batch("scum", y, 3, (1.0,))
        comps = []
        for mth in ("ets", "auto_ces", "arima", "dotm"):
            f, fl, _ = C.forecast_batch(mth, y, 3, (1.0,))
            if not fl[0]:
                comps.append(f[0])
        if len(comps) < 2:
            assert flags[0] and "fewer than two" in msg, n
            seen_fallback = True
        else:
            assert not flags[0], n
            np.testing.assert_array_equal(s[0], np.median(np.stack(comps), axis=0))
            seen_partial |= len(comps) < 4
    assert seen_partial and not seen_fallback


INTERMITTENT = ["croston_classic", "croston_sba", "croston_optimized", "tsb", "adida", "imapa"]


@pytest.mark.parametrize("method", INTERMITTENT)
def test_intermittent_methods_match_python_bit_for_bit(method):
    """Ports of statsforecast 2.1.1 (src/ses.cpp, models.py) with numpy's pairwise mean and round-half-to-even:
    the forecasts are identical to the Python engine's, including the error cases (a NaN row in the reference)."""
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
              np.array([1., 0, 1, 0, 0, 1, 0, 0, 0, 1]), np.array([0., -2, 0, -1, 0])]   # last: no positive demand
    f, flags, _ = C.forecast_batch(method, train, 5, (7.0,), threads=2)
    py = pyref(f"intermittent/{method}")
    assert len(py) == len(train)
    for i in range(len(train)):
        if np.isnan(py[i]).all():
            assert flags[i] == 1, f"{method} #{i}: Python failed, C++ did not"
            continue
        assert flags[i] == 0, f"{method} #{i}: C++ failed"
        np.testing.assert_array_equal(f[i], py[i], err_msg=f"{method} #{i}")


def _croston_ref(y, alpha_demand, alpha_interval, factor=1.0):
    """Croston by its definition: SES (started at the first value) of the positive demands and of the intervals."""
    def ses(x, alpha):
        f = x[0]
        for v in x[1:]:
            f = alpha * v + (1 - alpha) * f
        return f
    idx = np.flatnonzero(y != 0) + 1
    return factor * ses(y[y > 0], alpha_demand) / ses(np.diff(idx, prepend=0).astype(float), alpha_interval)


def test_croston_smoothing_settings():
    """alpha of croston_classic / croston_sba (statsforecast fixes 0.1; SBA factor 1 - alpha / 2) and the search interval
    of croston_optimized (statsforecast: 0.1 to 0.3). The defaults sent explicitly give the bits of the plain method."""
    rng = np.random.default_rng(21)
    train = [np.where(rng.uniform(size=n) < 0.6, 0.0, np.round(rng.gamma(2.0, 5.0, n))) for n in rng.integers(30, 200, 25)]
    fc = lambda m: C.forecast_batch(m, train, 4, (7.0,))  # noqa: E731
    for m, dflt in [("croston_classic", "alpha=0.1"), ("croston_sba", "alpha=0.1"), ("croston_optimized", "alpha_min=0.1&alpha_max=0.3")]:
        np.testing.assert_array_equal(fc(m)[0], fc(f"{m}?{dflt}")[0])
    for alpha in (0.05, 0.3, 1.0):
        f, flags, _ = fc(C.method_with_params("croston_classic", {"alpha": alpha}))
        g, _, _ = fc(C.method_with_params("croston_sba", {"alpha": alpha}))
        assert not flags.any()
        ref = np.array([_croston_ref(y, alpha, alpha) for y in train])
        np.testing.assert_allclose(f, np.repeat(ref[:, None], 4, axis=1), rtol=1e-12)
        np.testing.assert_allclose(g, f * (1 - alpha / 2), rtol=1e-12)
    wide, _, _ = fc(C.method_with_params("croston_optimized", {"alpha_min": 0.05, "alpha_max": 0.9}))
    assert not np.allclose(wide, fc("croston_optimized")[0])
    # an interval that is one point in practice equals the fixed alpha
    near, _, _ = fc(C.method_with_params("croston_optimized", {"alpha_min": 0.2, "alpha_max": 0.2 + 1e-9}))
    np.testing.assert_allclose(near, fc("croston_classic?alpha=0.2")[0], rtol=1e-7)
    assert C.method_with_params("croston_optimized", {"alpha_max": 0.5}) == "croston_optimized?alpha_max=0.5"
    for m, p in [("croston_classic", {"alpha": 0}), ("croston_sba", {"alpha": 1.2}), ("croston_optimized", {"alpha_min": 0.4}),
                 ("croston_optimized", {"alpha_min": 0.5, "alpha_max": 0.5})]:
        with pytest.raises(C.EngineError):
            C.method_with_params(m, p)


def _seasonal_series(n_series=6, n=96, period=12, seed=3):
    rng = np.random.default_rng(seed)
    t = np.arange(n)
    return [80 + 0.5 * t + 12 * np.sin(2 * np.pi * t / period + k) + rng.normal(0, 2, n) for k in range(n_series)]


def test_ses_fixed_alpha():
    """ses with a given alpha: the level after the last observation of the recursion l_t = alpha y_t + (1 - alpha) l_{t-1}
    whose starting level minimises the sum of squared one-step errors (found here by a numerical search)."""
    from scipy.optimize import minimize_scalar
    train = _seasonal_series(5, 60)
    fc = lambda m: C.forecast_batch(m, train, 3, (1.0,))[0]  # noqa: E731

    def run(y, alpha, l0):
        sse, level = 0.0, l0
        for v in y:
            sse += (v - level) ** 2
            level = alpha * v + (1 - alpha) * level
        return sse, level

    for alpha in (0.05, 0.3, 0.8):
        ref = []
        for y in train:
            l0 = minimize_scalar(lambda l: run(y, alpha, l)[0], bracket=(y.min(), y.max()), tol=1e-13).x
            ref.append(run(y, alpha, l0)[1])
        np.testing.assert_allclose(fc(f"ses?alpha={alpha}"), np.repeat(np.array(ref)[:, None], 3, axis=1), rtol=1e-7)
    np.testing.assert_allclose(fc("ses?alpha=1")[:, 0], [y[-1] for y in train], rtol=1e-12)       # alpha = 1 is naive
    assert C.method_with_params("ses", {"alpha": ""}) == "ses"                                    # empty: the estimated alpha
    with pytest.raises(C.EngineError):
        C.method_with_params("ses", {"alpha": 0})


def test_ets_component_settings():
    """ets with fixed components is R's ets(model = , damped = ) through the same selection loop as the validated
    methods: all "Z" is the plain method bit for bit, AAN / AAA are holt_ets / holt_winters, and the automatic choice
    is one of the fixed models."""
    train = _seasonal_series()
    fc = lambda m: C.forecast_batch(m, train, 6, (12.0,))  # noqa: E731
    auto = fc("ets")[0]
    np.testing.assert_array_equal(auto, fc(C.method_with_params("ets", {"error": "Z", "trend": "Z", "season": "Z", "damped": "auto"}))[0])
    np.testing.assert_array_equal(fc("ets?error=A&trend=A&season=N")[0], fc("holt_ets")[0])
    np.testing.assert_array_equal(fc("ets?error=A&trend=A&season=A")[0], fc("holt_winters")[0])
    fixed = []
    for e, t, s_, d in [(e, t, s_, d) for e in "AM" for t in "NA" for s_ in "NAM" for d in ("no", "yes")]:
        if (e == "A" and s_ == "M") or (t == "N" and d == "yes"):
            continue
        f, flags, _ = fc(C.method_with_params("ets", {"error": e, "trend": t, "season": s_, "damped": d}))
        assert not flags.any(), (e, t, s_, d)
        fixed.append(f)
    fixed = np.array(fixed)                                  # (models, series, h)
    for i in range(len(train)):
        assert any(np.array_equal(auto[i], fixed[k, i]) for k in range(len(fixed))), i
    # damped = yes / no: the automatic choice among the trend models is one of the two
    tr = fc("ets?trend=A")[0]
    yes, no = fc("ets?trend=A&damped=yes")[0], fc("ets?trend=A&damped=no")[0]
    for i in range(len(train)):
        assert np.array_equal(tr[i], yes[i]) or np.array_equal(tr[i], no[i])
        assert not np.array_equal(yes[i], no[i])
    flat = fc("ets?trend=N&season=N")[0]
    np.testing.assert_allclose(flat, np.repeat(flat[:, :1], 6, axis=1))        # no trend, no season: a flat forecast
    for p in [{"error": "A", "season": "M"}, {"trend": "N", "damped": "yes"}, {"trend": "M"}, {"damped": "maybe"}]:
        with pytest.raises(C.EngineError):
            C.method_with_params("ets", p)
    # a seasonal form on a period above 24 is refused by the core: the series falls back
    _, flags, msg = C.forecast_batch("ets?season=A", [np.arange(200.0) % 30 + 1], 4, (30.0,))
    assert flags[0] == 1 and "period above 24" in msg


def test_arima_and_nnetar_settings():
    train = _seasonal_series(4)
    fc = lambda m: C.forecast_batch(m, train, 6, (12.0,))  # noqa: E731
    base = fc("arima")[0]
    np.testing.assert_array_equal(base, fc(C.method_with_params("arima", {"seasonal": "yes", "log_transform": "yes", "max_p": 5, "max_q": 5}))[0])
    for q in ("seasonal=no", "log_transform=no", "seasonal=no&log_transform=no"):
        f, flags, _ = fc(f"arima?{q}")
        assert not flags.any() and np.isfinite(f).all() and not np.allclose(f, base), q
    # non-seasonal models on these seasonal series: the same as the method on a series without a period
    np.testing.assert_array_equal(fc("arima?seasonal=no")[0], C.forecast_batch("arima", train, 6, (1.0,))[0])
    nn = fc("nnetar")[0]
    np.testing.assert_array_equal(nn, fc(C.method_with_params("nnetar", {"repeats": 20, "seed": 0, "p": "", "size": ""}))[0])
    for q in ("p=3", "size=4", "p=13&size=2"):
        f, flags, _ = fc(f"nnetar?{q}")
        assert not flags.any() and np.isfinite(f).all() and not np.allclose(f, nn), q
    assert C.forecast_batch("nnetar?p=40", [train[0][:30]], 3, (12.0,))[1][0] == 1          # p must be below the length
    for m, p in [("nnetar", {"p": 0}), ("nnetar", {"size": 1.5}), ("arima", {"seasonal": "maybe"})]:
        with pytest.raises(C.EngineError):
            C.method_with_params(m, p)


def test_settings_match_r():
    """The settings of ets, nnetar and arima against R forecast (tests/golden/r_settings, made by its make_reference.R
    with R 4.3.3 and forecast 8.21.1): all 88 allowed ets(model, damped) forms on 11 series and 7 forms on 8 short
    series (the small-sample branch), nnetar(p, size), the auto.arima variants behind arima's settings, tslm without
    trend or without season and the three StructTS types.
    Measured on Linux, where the reference was made: ets and nnetar within 5e-15 and 2e-13 (short series). On Windows the
    iterative fits (nnetar's BFGS, StructTS and arima's optimisers) stop at slightly different points with another C
    library: nnetar differs by up to 3e-5 there, so those methods get a wider tolerance off Linux."""
    loose = 1e-6 if sys.platform.startswith("linux") else 1e-3
    d = G / "r_settings"
    load = lambda name: [c[~np.isnan(c)] for c in np.genfromtxt(d / name, delimiter=",").T]  # noqa: E731
    series, short = load("series.csv"), load("short.csv")
    r_long, r_short = np.genfromtxt(d / "r_long.csv", delimiter=","), np.genfromtxt(d / "r_short.csv", delimiter=",")

    def check(query, train, period, rows, rtol):
        f, flags, msg = C.forecast_batch(query, train, 6, (period,))
        assert not flags.any(), (query, msg)
        ref = rows[np.argsort(rows[:, -7])][:, -6:]              # ordered by the series number
        assert len(ref) == len(train) and np.isfinite(ref).all()
        np.testing.assert_allclose(f, ref, rtol=rtol, err_msg=query)

    specs = [ln.split(",") for ln in (d / "ets_specs.csv").read_text().split()]
    assert len(specs) == 88
    for i, (e, t, s_, dm) in enumerate(specs, 1):
        q = C.method_with_params("ets", {"error": e, "trend": t, "season": s_, "damped": dm})
        check(q, series, 12.0, r_long[(r_long[:, 0] == 1) & (r_long[:, 1] == i)], 1e-8)
    for i, (p, size) in enumerate([ln.split(",") for ln in (d / "nn_specs.csv").read_text().split()], 1):
        q = C.method_with_params("nnetar", {"p": p if p != "0" else "", "size": size if size != "0" else "", "seed": 0})
        check(q, series, 12.0, r_long[(r_long[:, 0] == 2) & (r_long[:, 1] == i)], loose)
    # arima: the port follows forecast 9.x and the reference here is 8.21.1; one series differs by 7e-5
    for i, q in enumerate(["arima?seasonal=no&log_transform=no", "arima?log_transform=no", "arima?seasonal=no",
                           "arima?log_transform=no&max_p=1&max_q=1", "arima?log_transform=no&max_p=0&max_q=3",
                           "arima?seasonal=no&log_transform=no&max_p=8&max_q=0"], 1):
        check(q, series, 12.0, r_long[(r_long[:, 0] == 3) & (r_long[:, 1] == i)], max(2e-4, loose))
    # tslm(y ~ season), tslm(y ~ trend) and StructTS(type = "level" / "trend" / "BSM"): within 5e-15 on Linux
    for kind, i, q, rtol in [(4, 1, "tslm?trend=no", 1e-9), (4, 2, "tslm?season=no", 1e-9), (5, 1, "struct_ts?type=level", loose),
                             (5, 2, "struct_ts?type=trend", loose), (5, 3, "struct_ts?type=BSM", loose)]:
        check(q, series, 12.0, r_long[(r_long[:, 0] == kind) & (r_long[:, 1] == i)], rtol)
    for plain, full in [("tslm", "tslm?trend=yes&season=yes"), ("struct_ts", "struct_ts?type=auto")]:
        np.testing.assert_array_equal(C.forecast_batch(plain, series, 6, (12.0,))[0], C.forecast_batch(full, series, 6, (12.0,))[0])
    assert C.forecast_batch("struct_ts?type=BSM", series[:1], 6, (1.0,))[1][0] == 1          # no period: the series falls back
    with pytest.raises(C.EngineError):
        C.method_with_params("tslm", {"trend": "no", "season": "no"})
    for i, (m, dm) in enumerate([("ZZZ", "auto"), ("ZAN", "yes"), ("ZAN", "no"), ("ZZN", "yes"), ("ZZN", "no"), ("AAN", "yes"),
                                 ("ZNN", "no")], 1):
        q = C.method_with_params("ets", {"error": m[0], "trend": m[1], "season": m[2], "damped": dm})
        check(q, short, 1.0, r_short[r_short[:, 0] == i], 1e-8)


# Settings whose C++ code is a port of the Python engine's statsforecast model: same forecasts to rounding.
SETTINGS_EQUAL_TO_PYTHON = [
    ("tsb", {"alpha_d": 0.3, "alpha_p": 0.2}), ("window_average", {"window_size": 7}),
    ("seasonal_window_average", {"window_size": 3}), ("dotm", {"decomposition_type": "additive"}),
    ("auto_theta", {"decomposition_type": "additive"}), ("auto_ces", {"model": "N"}), ("auto_ces", {"model": "F"}),
    ("auto_ces", {"model": "P"}), ("auto_ces", {"model": "S", "max_season": 60}), ("auto_mfles", {"n_windows": 3, "metric": "mae"}),
    ("auto_mfles", {"metric": "mse"}), ("auto_mfles", {"metric": "mape"}),
]


def _settings_series(method):
    rng = np.random.default_rng(5)
    t = np.arange(120)
    if method == "tsb":
        return [np.where(rng.uniform(size=90) < 0.6, 0.0, np.round(rng.gamma(2.0, 5.0, 90))) for _ in range(12)]
    return [100 + 0.2 * t[:n] + 15 * np.sin(2 * np.pi * t[:n] / 7 + k) + rng.normal(scale=3, size=n)
            for k, n in enumerate(rng.integers(40, 120, 12))]


@pytest.mark.parametrize("k", range(len(SETTINGS_EQUAL_TO_PYTHON)),
                         ids=[f"{m}-{'-'.join(map(str, p.values()))}" for m, p in SETTINGS_EQUAL_TO_PYTHON])
def test_settings_match_python_engine(k):
    method, params = SETTINGS_EQUAL_TO_PYTHON[k]
    train = _settings_series(method)
    seas = (7.0,) if method != "auto_ces" or params.get("max_season") != 60 else (30.0,)
    run = lambda p: C.CppEngine().run(EngineJob(task="local", method=method, train=train, horizon=10, seasonality=seas,  # noqa: E731
                                                params=p)).forecasts
    a = run(params)
    np.testing.assert_allclose(a, pyref(f"settings/{k}"), rtol=1e-8, atol=1e-10)
    if params.get("metric") != "mape":                  # on these series MAPE picks the same configuration as sMAPE
        assert not np.allclose(a, run({})), "the setting had no effect"


def test_settings_that_follow_r():
    """error_type M is R ets(model = "MAM" / "MAN"); bagged_ets with any n_boot / seed and dhr_arima with any K run in
    C++ (their R agreement is checked against stored R output in the other tests and in cpp/README.md)."""
    rng = np.random.default_rng(8)
    t = np.arange(100)
    train = [50 + 10 * np.sin(2 * np.pi * t / 7 + k) + 0.1 * t + rng.normal(scale=1, size=100) for k in range(6)]
    eng = C.CppEngine()
    run = lambda m, p: eng.run(EngineJob(task="local", method=m, train=train, horizon=7, seasonality=(7.0,), params=p))
    for m, p in [("holt_winters", {"error_type": "M"}), ("holt_ets", {"error_type": "M"}), ("dhr_arima", {"fourier_k": 2}),
                 ("bagged_ets", {"n_boot": 10, "seed": 3}), ("scum", {"arima_max_season": 5})]:
        r, d = run(m, p), run(m, {})
        assert not r.fallbacks and np.isfinite(r.forecasts).all(), (m, p)
        assert not np.allclose(r.forecasts, d.forecasts), (m, p)
    bad = [np.r_[0.0, train[0][1:]]]                    # multiplicative error needs positive data: series falls back
    r = eng.run(EngineJob(task="local", method="holt_winters", train=bad, horizon=7, seasonality=(7.0,), params={"error_type": "M"}))
    assert len(r.fallbacks) == 1


def test_setting_validation_and_method_string():
    assert C.method_with_params("tsb", {}) == "tsb"
    assert C.method_with_params("tsb", {"alpha_d": 0.2, "lag": 5}) == "tsb?alpha_d=0.2"
    assert C.method_with_params("holt_winters", {"error_type": "m", "max_season": 30.0}) == "holt_winters?error_type=M&max_season=30"
    assert C.method_with_params("theta", {"error_type": "M"}) == "theta"      # no settings in C++: plain name
    for m, p in [("tsb", {"alpha_d": 0}), ("tsb", {"alpha_p": 1.5}), ("auto_ces", {"model": "Q"}), ("window_average", {"window_size": 0}),
                 ("auto_mfles", {"metric": "rmse"}), ("dotm", {"decomposition_type": "x"}), ("dhr_arima", {"fourier_k": 1.5})]:
        with pytest.raises(C.EngineError):
            C.method_with_params(m, p)
    with pytest.raises(C.EngineError, match="not supported"):
        C.CppEngine().run(EngineJob(task="local", method="dhr_arima", train=[np.arange(30.0)], horizon=2, seasonality=(7.0,),
                                    params={"fourier_k_per_period": True}))
    from tsfstudio.app import models_info as MI
    for mid, keys in MI.CPP_PARAMS.items():                 # every setting shown for C++ is one the engine accepts
        if mid in C.CPP_METHOD_PARAMS:
            shown = {p["key"] for p in MI.MODELS[mid]["params"] if "cpp" in p["engines"]}
            assert shown <= set(C.CPP_METHOD_PARAMS[mid]), (mid, shown)


def test_arima_q0_methods_agree():
    """Gardner's Q0 (as R's getQ0) and the autocovariance form used for large state dimension give the same matrix."""
    lib = C.load_lib()
    dp = C.ctypes.POINTER(C.ctypes.c_double)
    rng = np.random.default_rng(3)
    for p, q in [(1, 0), (2, 1), (5, 5), (8, 2), (15, 7), (19, 14)]:
        phi = np.r_[rng.uniform(-0.5, 0.5, 1), np.zeros(p - 1)] if p > 1 else rng.uniform(-0.9, 0.9, 1)
        phi[-1] = rng.uniform(-0.6, 0.6)                 # (1 - a B)(1 - b B^p)-like: sparse, stationary
        phi = np.ascontiguousarray(phi)
        th = np.ascontiguousarray(rng.uniform(-0.6, 0.6, q))
        r = max(p, q + 1)
        out = [np.zeros(r * r), np.zeros(r * r)]
        for m in (0, 1):
            assert lib.tsf_arima_q0(phi.ctypes.data_as(dp), p, th.ctypes.data_as(dp), q, m, out[m].ctypes.data_as(dp)) == 0
        np.testing.assert_allclose(out[1], out[0], rtol=1e-9, atol=1e-11 * np.abs(out[0]).max(), err_msg=f"({p},{q})")


def test_engine_run_horizons_threads_and_fallback():
    eng = C.CppEngine()
    assert eng.available()[0]
    rng = np.random.default_rng(0)
    train = [50 + np.cumsum(rng.normal(size=60)) for _ in range(30)] + [np.array([3.0])]   # last one: too short for theta's fit
    hz = [7] * 30 + [3]
    r1 = eng.run(EngineJob(task="local", method="theta", train=train, horizon=7, seasonality=(7.0,), horizons=hz, workers=1))
    r4 = eng.run(EngineJob(task="local", method="theta", train=train, horizon=7, seasonality=(7.0,), horizons=hz, workers=4))
    np.testing.assert_array_equal(r1.forecasts, r4.forecasts)                       # threading does not change results
    assert np.isnan(r1.forecasts[30, 3:]).all() and np.isfinite(r1.forecasts[30, :3]).all()
    with pytest.raises(Exception, match="does not support"):
        eng.run(EngineJob(task="local", method="no_such_model", train=train, horizon=3, seasonality=(7.0,)))


@needs_lgb
def test_lightgbm_direct_python_equals_cpp_and_first_step_equals_recursive():
    rng = np.random.default_rng(11)
    t = np.arange(90)
    train = [20 + 5 * np.sin(2 * np.pi * t / 7 + i) + rng.normal(size=90) for i in range(12)]
    cpp = C.lightgbm_feat(train, 10, 9, 7, direct=True)
    assert_same_as_python("lightgbm_direct/synthetic", cpp)
    rec = C.lightgbm_feat(train, 10, 9, 7)
    np.testing.assert_array_equal(cpp[:, 0], rec[:, 0])          # step-1 model = the recursive model
    assert not np.allclose(cpp[:, 1:], rec[:, 1:])
