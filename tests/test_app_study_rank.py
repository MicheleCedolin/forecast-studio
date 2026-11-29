"""Local interface, UI review 28 Nov 2026: studies (several models as one job, H1), ranking API (H2), forecast of the future
and the run zip (M8), dataset kind (M5), runs folder name (L3), quick data-list stats (L9)."""
from __future__ import annotations

import io
import json
import zipfile

import numpy as np
import pandas as pd
import pytest

from test_app_server import CFG, TOKEN, _make_tsf, _wait, app  # noqa: F401  (fixture; pytest puts tests/ on sys.path)


# ------------------------------------------------------------------------------------------------ synthetic runs
def _fake_run(runs_dir, run_id, method, errors: dict[str, list[float]], dataset="d", horizon=6, names=None, created="2026-11-28T10:00:00+00:00",
              mode="test"):
    d = runs_dir / run_id
    d.mkdir(parents=True)
    n = len(next(iter(errors.values())))
    names = names or [f"S{i + 1}" for i in range(n)]
    er = pd.DataFrame({"series_name": names, **errors})
    er.to_csv(d / "errors_per_series.csv", index=False)
    pd.DataFrame([{"Metric": k, "Mean": float(np.mean(v)), "Median": float(np.median(v)), "N_valid": n, "N_excluded": 0}
                  for k, v in errors.items()]).to_csv(d / "summary.csv", index=False)
    m = {"run_id": run_id, "created_utc": created, "mode": mode, "dataset": {"id": dataset, "n_series_run": n},
         "config": {"engine": "python", "method": method, "task": "local", "effective_horizon": horizon},
         "split": {"origins": 1}, "engine": {"elapsed_sec": 0.1}, "fallbacks": {"count": 0}, "warnings": [],
         "outputs": {"errors_per_series_csv": "errors_per_series.csv", "summary_csv": "summary.csv"}}
    (d / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    return run_id


def test_rank_synthetic_clear_winner(app):
    rd = app.service.runs_dir
    rng = np.random.default_rng(0)
    base = rng.uniform(1, 2, 40)
    # A is always best, B always second, C always worst: every series ranks them 1, 2, 3
    _fake_run(rd, "rA", "theta", {"MASE": list(base * 0.5), "ME": list(-base * 0.1)})
    _fake_run(rd, "rB", "ets", {"MASE": list(base * 0.8), "ME": list(base * 0.3)})
    _fake_run(rd, "rC", "snaive", {"MASE": list(base), "ME": list(base * 0.2)})
    st, r = app.call("rank?runs=rA,rB,rC&metric=MASE")
    assert st == 200 and r["comparable"] is True and r["n_series"] == 40 and r["metric"] == "MASE"
    mm = r["measures"]["MASE"]
    assert mm["mean_rank"] == {"rA": 1.0, "rB": 2.0, "rC": 3.0} and mm["order"] == ["rA", "rB", "rC"]
    assert mm["test"] == "friedman" and mm["p_value"] < 1e-10 and mm["cd"] == pytest.approx(0.524, abs=0.01)  # q=2.343*sqrt(12/240)
    assert mm["significant"] is True and mm["leader"] == "rA"
    # ME: closest to 0 is best -> A (|0.1 b|), C (0.2 b), B (0.3 b)
    assert r["measures"]["ME"]["order"] == ["rA", "rC", "rB"]
    # default benchmark: the seasonal naive run; relative MASE = geometric mean of the per-series ratios
    assert r["benchmark"] == "rC"
    assert r["relative"]["MASE"]["rC"] == pytest.approx(1.0) and r["relative"]["MASE"]["rA"] == pytest.approx(0.5)
    assert r["relative"]["MASE"]["rB"] == pytest.approx(0.8) and "ME" not in r["relative"]
    st, r2 = app.call("rank?runs=rA,rB,rC&benchmark=rA")
    assert r2["benchmark"] == "rA" and r2["relative"]["MASE"]["rC"] == pytest.approx(2.0)


def test_rank_ties_are_not_significant_and_two_runs_use_wilcoxon(app):
    rd = app.service.runs_dir
    rng = np.random.default_rng(1)
    x = rng.uniform(1, 2, 30)
    noise = rng.normal(0, 0.01, 30)
    _fake_run(rd, "t1", "theta", {"SMAPE": list(x)})
    _fake_run(rd, "t2", "ets", {"SMAPE": list(x + noise)})
    st, r = app.call("rank?runs=t1,t2&metric=SMAPE")
    mm = r["measures"]["SMAPE"]
    assert st == 200 and mm["test"] == "wilcoxon" and mm["cd"] is None and mm["significant"] is False and mm["p_value"] > 0.05
    assert sum(mm["mean_rank"].values()) == pytest.approx(3.0)
    assert r["benchmark"] is None and r["relative"] == {}


def test_rank_refuses_incomparable_runs(app):
    rd = app.service.runs_dir
    _fake_run(rd, "a1", "theta", {"MASE": [1, 2, 3]})
    _fake_run(rd, "a2", "ets", {"MASE": [1, 2, 3]}, dataset="other")
    _fake_run(rd, "a3", "ets", {"MASE": [1, 2, 4]}, names=["S1", "S2", "X"])
    _fake_run(rd, "a4", "ets", {"MASE": [1, 2, 4]}, horizon=8)
    _fake_run(rd, "a5", "ets", {"MASE": [1, 2, 4]}, mode="future")
    for other, word in (("a2", "datasets"), ("a3", "series"), ("a4", "horizons"), ("a5", "future")):
        st, r = app.call(f"rank?runs=a1,{other}")
        assert st == 200 and r["comparable"] is False and word in r["reason"], (other, r)
    st, r = app.call("rank?runs=a1")
    assert st == 400
    st, r = app.call("rank?runs=a1,nope")
    assert st == 404


def test_study_runs_models_in_turn_then_ranks(app):
    cfgs = [dict(CFG, method=m) for m in ("ses", "naive", "snaive")]
    st, j = app.call("study", {"configs": cfgs})
    assert st == 200 and j["kind"] == "study" and j["study"]["n"] == 3
    st, j2 = app.call("run", {"config": CFG})                         # one job at a time, studies included
    assert st == 409
    j = _wait(app, j["id"], timeout=120)
    assert j["status"] == "done", j
    items = j["study"]["items"]
    assert [it["method"] for it in items] == ["ses", "naive", "snaive"] and all(it["status"] == "done" for it in items)
    ids = j["study"]["run_ids"]
    assert len(ids) == 3 and j["run_id"] == ids[-1]
    st, r = app.call("rank?runs=" + ",".join(ids))
    assert st == 200 and r["comparable"] is True and r["benchmark"] == ids[2]
    assert set(r["measures"]) == {"SMAPE", "MASE", "MAE"}
    assert sum(r["measures"]["MASE"]["mean_rank"].values()) == pytest.approx(6.0)
    st, runs = app.call("runs")
    assert {x["run_id"] for x in runs["runs"]} >= set(ids) and runs["runs_dir_name"] == "runs"


def test_study_validation(app):
    st, r = app.call("study", {"configs": []})
    assert st == 400
    st, r = app.call("study", {"configs": [CFG, dict(CFG)]})
    assert st == 400 and "twice" in r["error"]
    st, r = app.call("study", {"configs": [CFG, dict(CFG, method="nope")]})
    assert st == 400 and "Unknown method" in r["error"]
    st, r = app.call("study", {"configs": [CFG, dict(CFG, method="naive", mode="future")]})
    assert st == 400 and "mode" in r["error"]


def test_study_failure_of_one_model_keeps_the_others(app):
    bad = dict(CFG, method="naive", horizon=500)                        # every series too short: this model fails
    st, j = app.call("study", {"configs": [CFG, bad]})
    j = _wait(app, j["id"], timeout=120)
    assert j["status"] == "done" and [it["status"] for it in j["study"]["items"]] == ["done", "error"]
    assert "1 of 2 models failed" in j["error"]


def test_future_run_detail_zip_and_files(app):
    st, j = app.call("run", {"config": dict(CFG, method="naive", mode="future", intervals=[80, 95])})
    assert st == 200
    j = _wait(app, j["id"], timeout=120)
    assert j["status"] == "done", j
    rid = j["run_id"]
    st, d = app.call("runs/" + rid)
    assert st == 200 and d["future"] is True and d["summary"] == [] and d["diagnostics"] == {} and d["metrics_columns"] == []
    keys = {f["key"]: f for f in d["files"]}
    assert {"forecasts_csv", "forecast_table_csv", "intervals_csv", "manifest"} <= set(keys)
    assert all(f["about"] for f in d["files"])
    st, sr = app.call(f"runs/{rid}/series?name=S1")
    assert st == 200 and sr["future"] is True and sr["test"] == [] and len(sr["forecast"]) == 6 and sr["band"]["level"] == 95
    assert sr["history"][-1] is not None                                 # the history runs to the end of the data
    st, hdr, body = app.raw("GET", f"/api/runs/{rid}/zip?t={TOKEN}")
    assert st == 200 and hdr["Content-Type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(body))
    names = set(z.namelist())
    assert f"{rid}/forecast_table.csv" in names and f"{rid}/manifest.json" in names and f"{rid}/README.txt" in names
    assert "forecast_table.csv: Long table" in z.read(f"{rid}/README.txt").decode()
    st, e = app.call("estimate", {"config": dict(CFG, mode="future")})
    assert st == 200 and e["ok"] and e["mode"] == "future"
    st, e = app.call("estimate", {"config": dict(CFG, mode="future", origins=3)})
    assert st == 400
    st, e = app.call("estimate", {"config": dict(CFG, mode="sometime")})
    assert st == 400


def test_zip_requires_token_and_a_real_run(app):
    st, _, _ = app.raw("GET", "/api/runs/nope/zip")
    assert st == 403
    st, _, _ = app.raw("GET", f"/api/runs/nope/zip?t={TOKEN}")
    assert st == 404


def test_dataset_kind_and_quick_stats(app, tmp_path):
    st, d = app.call("dataset/upload:demo")
    assert st == 200 and d["kind"] == "upload"
    # a catalogue file in the data folder: frequency and series count come without the full index (UI review L9)
    e = app.service.catalog.get("nn5_weekly")
    out = app.service._quick_stats(e, "missing")
    assert out["frequency"] == "weekly" and out["n_series"] is None
    p = app.service.data_dir / e.file
    _make_tsf(p, n=7)
    q = app.service._quick_stats(e, "ok")
    assert q == {"frequency": "monthly", "n_series": 7}
