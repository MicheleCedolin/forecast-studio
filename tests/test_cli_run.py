"""CLI `run` / `estimate` / `engines` / `doctor` with the C++ engine, on a TSF made from the NN5 weekly fixture."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from tsfstudio.cli import main
from tsfstudio.engines import cpp_engine as C
from tsfstudio.tsf.writer import write_tsf

needs_cpp = pytest.mark.skipif(C.load_lib() is None, reason="native library tsfcore not built")

G = Path(__file__).parent / "golden" / "nn5_weekly"


@pytest.fixture(scope="module")
def nn5_tsf(tmp_path_factory):
    train = np.loadtxt(G / "train.csv", delimiter=",")
    act = np.loadtxt(G / "actuals.csv", delimiter=",")
    full = np.hstack([train, act])
    p = tmp_path_factory.mktemp("nn5") / "nn5_weekly_test.tsf"
    write_tsf(p, relation="nn5_weekly", attributes=[("series_name", "string")],
              attr_rows=[(f"T{i + 1}",) for i in range(len(full))], values=list(full),
              frequency="weekly", horizon=8, missing=False, equal_length=True)
    return p


def test_engines_command(capsys):
    assert main(["engines"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("cpp") and "lightgbm" in out and "catboost" in out


def test_research_commands_are_not_in_this_edition(capsys):
    for cmd in ("golden", "rank", "reliability", "instability", "sweep"):
        with pytest.raises(SystemExit):
            main([cmd])
    capsys.readouterr()


@needs_cpp
def test_run_snaive_on_nn5_matches_golden_metrics(nn5_tsf, tmp_path, capsys):
    rc = main(["run", "--file", str(nn5_tsf), "--engine", "cpp", "--method", "snaive",
               "--out", str(tmp_path / "out")])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Done ->" in out and "SMAPE" in out
    run_dir = next((tmp_path / "out").iterdir())
    m = pd.read_excel(run_dir / "metrics.xlsx", sheet_name="Summary").set_index("Metric")
    # SNaive (period 52) on the 111 NN5 weekly series: an integrity/ballpark check and the number of complete series only
    assert m.loc["SMAPE", "N_valid"] == 111 and 0 < m.loc["SMAPE", "Mean"] < 1
    assert (run_dir / "manifest.json").is_file()


@needs_cpp
def test_estimate_command_prints_prior(nn5_tsf, capsys):
    assert main(["estimate", "--file", str(nn5_tsf), "--engine", "cpp", "--method", "snaive"]) == 0
    out = capsys.readouterr().out
    assert "Number of series: 111" in out and "Time" in out


@needs_cpp
def test_long_run_requires_confirmation_when_not_interactive(nn5_tsf, tmp_path, capsys, monkeypatch):
    # The TBATS estimate for 111 series x length 105 is ~12 min (< 15 min), so it does not count as long; more series
    # cannot be faked, so the logic is tested by lowering the threshold.
    import tsfstudio.estimate as E
    monkeypatch.setattr(E.PreflightReport, "long_running", property(lambda self: True))
    rc = main(["run", "--file", str(nn5_tsf), "--engine", "cpp", "--method", "snaive", "--out", str(tmp_path / "o")])
    assert rc == 1 and "--yes" in capsys.readouterr().out
    rc = main(["run", "--file", str(nn5_tsf), "--engine", "cpp", "--method", "snaive", "--out", str(tmp_path / "o"), "--yes"])
    assert rc == 0


@needs_cpp
def test_doctor_runs_every_cpp_method(tmp_path, capsys):
    assert main(["doctor", "--data-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "Engine 'cpp': ok" in out and "local/ses" in out and "local/croston_classic" in out
    assert "RESULT: no critical problem" in out


def test_doctor_uses_intermittent_series_for_intermittent_methods_and_prints_reasons(monkeypatch, capsys):
    import numpy as np

    from tsfstudio import cli
    from tsfstudio.engines import EngineResult
    from tsfstudio.engines.base import Engine

    seen = {}

    class Fake(Engine):
        name = "fake"
        LOCAL_METHODS = ("tsb", "ses")

        def available(self):
            return True, "sahte"

        def run(self, job, progress=None, cancel=None):
            seen[job.method] = float(np.mean([np.mean(s == 0) for s in job.train]))
            fb = [{"index": 0, "message": "ses: ValueError: kaboom"}] if job.method == "ses" else []
            return EngineResult(np.ones((len(job.train), job.horizon)), 0.0, fallbacks=fb, notes=["2 series: seasonality dropped"])

    train = [np.arange(1.0, 100.0)]
    sparse = [np.zeros(100)]
    bad = cli._doctor_engine(Fake(), train, {}, sparse)
    out = capsys.readouterr().out
    assert seen["tsb"] == 1.0 and seen["ses"] == 0.0           # the intermittent method was probed on an intermittent series
    assert bad == 1 and "kaboom" in out and "seasonality dropped" in out


@needs_cpp
def test_integer_conversion_flag_overrides_catalog(nn5_tsf, tmp_path):
    import json
    for flag, expected in (("on", True), ("off", False)):
        out = tmp_path / flag
        assert main(["run", "--file", str(nn5_tsf), "--engine", "cpp", "--method", "snaive",
                     "--integer-conversion", flag, "--out", str(out)]) == 0
        man = json.loads((next(out.iterdir()) / "manifest.json").read_text(encoding="utf-8"))
        assert man["config"]["effective_integer_conversion"] is expected
