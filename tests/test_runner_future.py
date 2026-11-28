"""Forecast the future (runner mode "future"; UI review 28 Nov 2026, M8): fit on every observation, forecast H steps beyond
the data, split-conformal intervals calibrated on the last H observations."""
import json

import numpy as np
import pandas as pd
import pytest

from tsfstudio.runner import RunConfig, RunError, prepare, prepare_future, run
from tsfstudio.tsf.reader import read_tsf
from tsfstudio.tsf.writer import write_tsf


def _data(path, n=60, length=48, short=0):
    rng = np.random.default_rng(3)
    vals = [100 + np.cumsum(rng.normal(size=length)) for _ in range(n)] + [np.arange(5.0) + 1 for _ in range(short)]
    write_tsf(path, relation="x", attributes=[("series_name", "string"), ("start_timestamp", "date")],
              attr_rows=[(f"S{i + 1}", "2020-01-01 00-00-00") for i in range(n + short)],
              values=vals, frequency="monthly", horizon=6, missing=False, equal_length=False)
    return read_tsf(path)


def test_prepare_future_uses_every_observation(tmp_path):
    ds = _data(tmp_path / "x.tsf", n=5)
    p = prepare_future(ds, RunConfig(engine="python", method="naive", mode="future"))
    assert [len(t) for t in p.train] == [48] * 5 and p.test.shape == (5, 6) and np.isnan(p.test).all()
    np.testing.assert_array_equal(p.train[0], ds.values[0])
    # the test mode holds the last H out
    assert len(prepare(ds, RunConfig(engine="python", method="naive")).train[0]) == 42


def test_naive_future_forecast_repeats_the_last_value(tmp_path):
    ds = _data(tmp_path / "x.tsf", n=4)
    r = run(ds, RunConfig(engine="python", method="naive", mode="future", output_dir=tmp_path / "runs", write_xlsx=False))
    last = np.array([v[-1] for v in ds.values])
    np.testing.assert_allclose(r.forecasts, np.repeat(last[:, None], 6, axis=1))
    m = json.loads((r.run_dir / "manifest.json").read_text())
    assert m["mode"] == "future" and m["config"]["mode"] == "future" and "-future" in r.run_dir.name
    assert set(m["outputs"]) >= {"forecasts_csv", "forecast_table_csv", "fallbacks_csv"}
    assert not (r.run_dir / "test_actuals.csv").exists() and not (r.run_dir / "summary.csv").exists()
    tab = pd.read_csv(r.run_dir / "forecast_table.csv")
    assert list(tab.columns) == ["series_name", "step", "date", "forecast"] and len(tab) == 4 * 6
    # 48 monthly observations from 2020-01 end in 2023-12; the first forecast step is 2024-01-01
    assert tab["date"].iloc[0] == "2024-01-01" and tab["date"].iloc[5] == "2024-06-01"


def test_future_intervals_hold_the_forecast(tmp_path):
    ds = _data(tmp_path / "x.tsf", n=80, short=2)
    r = run(ds, RunConfig(engine="python", method="naive", mode="future", intervals=(80, 95), output_dir=tmp_path / "runs",
                          write_xlsx=False))
    assert r.forecasts.shape == (80, 6)                              # the two 5-point series are too short for the calibration
    assert r.manifest["split"]["n_excluded"] == 2
    iv = pd.read_csv(r.run_dir / "intervals.csv")
    lo95 = iv[iv["quantile"] == 0.025].iloc[:, 2:].to_numpy()
    lo80 = iv[iv["quantile"] == 0.1].iloc[:, 2:].to_numpy()
    hi80 = iv[iv["quantile"] == 0.9].iloc[:, 2:].to_numpy()
    hi95 = iv[iv["quantile"] == 0.975].iloc[:, 2:].to_numpy()
    f = r.forecasts
    assert (lo95 <= lo80 + 1e-9).all() and (lo80 <= f + 1e-9).all() and (f <= hi80 + 1e-9).all() and (hi80 <= hi95 + 1e-9).all()
    assert (hi95 - lo95 > 0).mean() > 0.9                            # real intervals, not collapsed onto the forecast
    tab = pd.read_csv(r.run_dir / "forecast_table.csv")
    assert list(tab.columns) == ["series_name", "step", "date", "forecast", "lower_95", "lower_80", "upper_80", "upper_95"]
    assert r.manifest["future"]["bounds_moved_to_forecast"] >= 0


def test_future_mode_rejects_rolling_origin_and_unknown_modes(tmp_path):
    ds = _data(tmp_path / "x.tsf", n=3)
    with pytest.raises(RunError, match="one origin"):
        run(ds, RunConfig(engine="python", method="naive", mode="future", origins=2, output_dir=tmp_path / "runs"))
    with pytest.raises(RunError, match="Unknown run mode"):
        run(ds, RunConfig(engine="python", method="naive", mode="later", output_dir=tmp_path / "runs"))
