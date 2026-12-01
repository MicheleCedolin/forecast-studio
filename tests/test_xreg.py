"""External regressors: the CSV reader, the design matrices, the runner path and the arima_xreg method."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tsfstudio import xreg as X
from tsfstudio.runner import RunConfig, RunError, run
from tsfstudio.tsf import TSFDataset, TSFHeader


def _dataset(n=3, length=60, freq="weekly", start="2020-01-06", seed=0):
    rng = np.random.default_rng(seed)
    names = [f"s{i}" for i in range(n)]
    attrs = pd.DataFrame({"series_name": names, "start_timestamp": [pd.Timestamp(start)] * n})
    vals = [50 + rng.normal(0, 1, length).cumsum() for _ in range(n)]
    hdr = TSFHeader(relation="t", attributes=[("series_name", "string"), ("start_timestamp", "date")], frequency=freq,
                    horizon=6, missing=False, equal_length=True)
    return TSFDataset(header=hdr, attrs=attrs, values=vals)


def _write(path, rows, cols):
    pd.DataFrame(rows, columns=cols).to_csv(path, index=False)
    return path


def test_reader_and_common_rows(tmp_path):
    d = pd.date_range("2020-01-06", periods=70, freq="7D")
    p = _write(tmp_path / "r.csv", [[t.strftime("%Y-%m-%d"), k % 2, float(k)] for k, t in enumerate(d)], ["date", "promo", "price"])
    t = X.read_xreg(p, "weekly")
    assert t.names == ["promo", "price"] and t.common is not None and not t.per_series
    ds = _dataset()
    mats = X.design(t, ds, ds.series_names, [54, 54, 54], 6)
    assert [m.shape for m in mats] == [(60, 2)] * 3
    np.testing.assert_array_equal(mats[0][:, 1], np.arange(60.0))


def test_series_rows_take_precedence(tmp_path):
    d = pd.date_range("2020-01-06", periods=60, freq="7D")
    rows = [[t.strftime("%Y-%m-%d"), "", 1.0] for t in d] + [[d[3].strftime("%Y-%m-%d"), "s1", 9.0]]
    t = X.read_xreg(_write(tmp_path / "r.csv", rows, ["date", "series_name", "price"]), "weekly")
    ds = _dataset()
    m0, m1, _ = X.design(t, ds, ds.series_names, [54] * 3, 6)
    assert m0[3, 0] == 1.0 and m1[3, 0] == 9.0 and m1[4, 0] == 1.0


def test_monthly_dates_match_by_period(tmp_path):
    d = pd.date_range("2015-01-31", periods=48, freq="ME")              # month ends, the series start on the 1st
    t = X.read_xreg(_write(tmp_path / "r.csv", [[x.strftime("%Y-%m-%d"), i] for i, x in enumerate(d)], ["date", "trend"]), "monthly")
    ds = _dataset(n=1, length=40, freq="monthly", start="2015-01-01")
    (m,) = X.design(t, ds, ds.series_names, [34], 6)
    np.testing.assert_array_equal(m[:, 0], np.arange(40.0))


def test_missing_horizon_value_is_named(tmp_path):
    d = pd.date_range("2020-01-06", periods=57, freq="7D")              # 3 short of 54 + 6
    t = X.read_xreg(_write(tmp_path / "r.csv", [[x.strftime("%Y-%m-%d"), 1.0] for x in d], ["date", "promo"]), "weekly")
    ds = _dataset()
    with pytest.raises(X.XregError, match=r"series 's0'.*forecast horizon"):
        X.design(t, ds, ds.series_names, [54] * 3, 6)


@pytest.mark.parametrize("rows,cols,msg", [
    ([["2020-01-06", "x"]], ["date", "promo"], "is not a number"),
    ([["2020-01-06", 1], ["2020-01-06", 2]], ["date", "promo"], "more than once"),
    ([["2020-01-06"]], ["date"], "no regressor column"),
    ([[1, 2]], ["day", "promo"], "needs a 'date' column"),
])
def test_reader_errors(tmp_path, rows, cols, msg):
    with pytest.raises(X.XregError, match=msg):
        X.read_xreg(_write(tmp_path / "r.csv", rows, cols), "weekly")


def test_sidecar_lookup(tmp_path):
    (tmp_path / "data.tsf").write_text("x")
    assert X.sidecar_for(tmp_path / "data.tsf") is None
    (tmp_path / "data.xreg.csv").write_text("date,a\n2020-01-01,1\n")
    assert X.sidecar_for(tmp_path / "data.tsf") == tmp_path / "data.xreg.csv"


def test_app_service_keeps_and_uses_the_regressor_file(tmp_path):
    """Desktop app: a regressor CSV uploaded for an uploaded dataset is checked, kept next to it, listed in the dataset
    detail, and given to an arima_xreg run; without it the configuration is refused with a clear message."""
    from tsfstudio.app.service import AppError, AppService
    from tsfstudio.tsf.writer import write_dataset
    svc = AppService(data_dir=tmp_path / "data", runs_dir=tmp_path / "runs", uploads_dir=tmp_path / "up")
    (tmp_path / "up").mkdir()
    ds = _dataset()
    write_dataset(tmp_path / "up" / "mine.tsf", ds)
    with pytest.raises(AppError, match="needs external regressors"):
        svc.parse_config({"dataset": "upload:mine", "method": "arima_xreg", "engine": "python"})
    bad = _write(tmp_path / "bad.csv", [["2020-01-06", "x"]], ["date", "promo"])
    assert svc.upload_xreg("upload:mine", bad)["ok"] is False
    d = pd.date_range("2020-01-06", periods=60, freq="7D")
    good = _write(tmp_path / "good.csv", [[t.strftime("%Y-%m-%d"), 1.0] for t in d], ["date", "promo"])
    res = svc.upload_xreg("upload:mine", good)
    assert res["ok"] and res["xreg"]["names"] == ["promo"] and (tmp_path / "up" / "mine.xreg.csv").is_file()
    assert svc.dataset_detail("upload:mine")["xreg"]["names"] == ["promo"]
    cfg, _, _ = svc.parse_config({"dataset": "upload:mine", "method": "arima_xreg", "engine": "python"})
    assert cfg.xreg_path == str(tmp_path / "up" / "mine.xreg.csv")


def _sf():
    pytest.importorskip("statsforecast")


def test_arima_xreg_uses_the_regressor(tmp_path):
    """y = 3 * promo + noise: with the promo regressor the test-window forecast follows the promo pattern."""
    _sf()
    rng = np.random.default_rng(1)
    n, H = 80, 8
    d = pd.date_range("2020-01-06", periods=n, freq="7D")
    promo = (np.arange(n) % 4 == 0).astype(float)
    y = 20 + 3 * promo + rng.normal(0, 0.05, n)
    ds = _dataset(n=1, length=n)
    ds.values[0] = y
    xr = _write(tmp_path / "r.csv", [[t.strftime("%Y-%m-%d"), p] for t, p in zip(d, promo)], ["date", "promo"])
    res = run(ds, RunConfig(engine="python", method="arima_xreg", horizon=H, xreg_path=str(xr), output_dir=tmp_path / "runs",
                            write_xlsx=False))
    f = res.forecasts[0]
    np.testing.assert_allclose(f, y[-H:], atol=0.5)
    assert res.manifest["xreg"]["names"] == ["promo"] and not res.fallbacks


def test_arima_xreg_without_file_is_a_clear_error(tmp_path):
    _sf()
    with pytest.raises(RunError, match="needs external regressors"):
        run(_dataset(), RunConfig(engine="python", method="arima_xreg", horizon=6, output_dir=tmp_path))


def test_arima_xreg_future_needs_the_future_dates(tmp_path):
    _sf()
    d = pd.date_range("2020-01-06", periods=60, freq="7D")              # covers the data only, not the 6 dates after it
    xr = _write(tmp_path / "r.csv", [[t.strftime("%Y-%m-%d"), 1.0] for t in d], ["date", "promo"])
    with pytest.raises(RunError, match="forecast horizon"):
        run(_dataset(), RunConfig(engine="python", method="arima_xreg", horizon=6, mode="future", xreg_path=str(xr),
                                  output_dir=tmp_path))
