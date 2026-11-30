"""Golden test: tsfstudio.metrics reproduces the study's real R error outputs (NN5 weekly, 111 series).

Source: `R Errors/nn5_weekly_<model>_errors.xlsx` written by the study's R code (smape, msmape, mase, mae, rmse).
Real data: test set 8 steps; training 105 weeks; seasonality = 365.25/7 -> MASE lag 52.
"""
from pathlib import Path

import numpy as np
import pytest

from tsfstudio.metrics import mae, mase, msmape, rmse, smape
from tsfstudio.seasonality import seasonality_for

G = Path(__file__).parent / "golden" / "nn5_weekly"
MODELS = ["ses", "ets", "theta", "tbats", "arima", "dhr_arima"]


@pytest.fixture(scope="module")
def data():
    train = np.loadtxt(G / "train.csv", delimiter=",")
    act = np.loadtxt(G / "actuals.csv", delimiter=",")
    return train, act


def test_fixture_shapes(data):
    train, act = data
    assert train.shape == (111, 105) and act.shape == (111, 8)


@pytest.mark.parametrize("model", MODELS)
def test_metrics_match_user_r_errors(data, model):
    train, act = data
    f = np.loadtxt(G / f"forecasts_{model}.csv", delimiter=",")
    ref = np.loadtxt(G / f"r_errors_{model}.csv", delimiter=",")
    seas = seasonality_for("weekly")
    mine = np.column_stack([smape(f, act), msmape(f, act), mase(f, act, list(train), seas), mae(f, act), rmse(f, act)])
    assert mine.shape == ref.shape
    np.testing.assert_allclose(mine, ref, rtol=1e-10, atol=1e-12)


DAILY = Path(__file__).parent / "golden" / "nn5_daily"


@pytest.mark.parametrize("model", ["ses", "ets", "theta", "tbats", "arima"])
def test_daily_metrics_match_user_r_errors(model):
    """The same check on NN5 daily (111 series, training 735, horizon 56, MASE lag 7)."""
    train = np.loadtxt(DAILY / "train.csv.gz", delimiter=",")
    act = np.loadtxt(DAILY / "actuals.csv.gz", delimiter=",")
    f = np.loadtxt(DAILY / f"forecasts_{model}.csv.gz", delimiter=",")
    ref = np.loadtxt(DAILY / f"r_errors_{model}.csv.gz", delimiter=",")
    tr = [r[~np.isnan(r)] for r in train]
    mine = np.column_stack([smape(f, act), msmape(f, act), mase(f, act, tr, seasonality_for("daily")), mae(f, act), rmse(f, act)])
    assert mine.shape == ref.shape
    np.testing.assert_allclose(mine, ref, rtol=1e-10, atol=1e-12)
