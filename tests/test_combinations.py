"""ETS + ARIMA + Theta combinations (comb_eat, comb_eat_median) in the C++ engine."""
import numpy as np
import pytest

from tsfstudio.engines.base import EngineJob
from tsfstudio.engines.registry import get_engine


def _series(n=8, length=60, seed=4):
    rng = np.random.default_rng(seed)
    t = np.arange(length)
    return [100 + 0.3 * t + 8 * np.sin(2 * np.pi * t / 12 + i) + rng.normal(scale=2, size=length) for i in range(n)]


def test_combinations_equal_mean_and_median_of_components():
    eng = get_engine("cpp")
    ok, _ = eng.available()
    if not ok:
        pytest.skip("native library tsfcore not built")
    train = _series()
    fc = {}
    for m in ("ets", "arima", "theta", "comb_eat", "comb_eat_median"):
        res = eng.run(EngineJob(task="local", method=m, train=train, horizon=6, seasonality=(12.0,)))
        assert not res.fallbacks
        fc[m] = res.forecasts
    st = np.stack([fc["ets"], fc["arima"], fc["theta"]])
    np.testing.assert_allclose(fc["comb_eat"], st.mean(axis=0), rtol=0, atol=1e-12)
    np.testing.assert_allclose(fc["comb_eat_median"], np.median(st, axis=0), rtol=0, atol=1e-12)
