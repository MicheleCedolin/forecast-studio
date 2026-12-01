"""Hierarchical reconciliation: summing matrix, the methods' algebra, and the end-to-end run / CLI."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tsfstudio import hierarchy as HY
from tsfstudio.runner import RunConfig, RunError
from tsfstudio.tsf import TSFDataset, TSFHeader


def _attrs():
    return pd.DataFrame({"series_name": ["a1", "a2", "b1", "b2", "b3"], "state": ["A", "A", "B", "B", "B"],
                         "cat": ["x", "y", "x", "y", "y"]})


def test_summing_matrix():
    h = HY.build(_attrs(), ["a1", "a2", "b1", "b2", "b3"], ["state"])
    assert h.names[:3] == ["total", "state=A", "state=B"] and h.names[-5:] == ["a1", "a2", "b1", "b2", "b3"]
    np.testing.assert_array_equal(h.S[:3], [[1, 1, 1, 1, 1], [1, 1, 0, 0, 0], [0, 0, 1, 1, 1]])
    np.testing.assert_array_equal(h.S[3:], np.eye(5))
    g = HY.build(_attrs(), ["a1", "a2", "b1", "b2", "b3"], ["state*cat"])
    assert set(g.names[1:5]) == {"state*cat=A/x", "state*cat=A/y", "state*cat=B/x", "state*cat=B/y"}


def test_unknown_level_is_named():
    with pytest.raises(HY.HierarchyError, match="unknown attribute"):
        HY.build(_attrs(), ["a1", "a2", "b1", "b2", "b3"], ["region"])


@pytest.mark.parametrize("method", ["bu", "td", "ols", "wls_struct", "mint_shrink"])
def test_every_method_gives_coherent_forecasts(method):
    rng = np.random.default_rng(0)
    h = HY.build(_attrs(), ["a1", "a2", "b1", "b2", "b3"], ["state", "cat"])
    base = rng.normal(10, 3, (h.m, 6))
    rec = HY.reconcile(h, base, method, errors=rng.normal(0, 1, (h.m, 12)), history=rng.uniform(1, 5, (5, 30)))
    bottom = rec[-h.n_bottom:]
    np.testing.assert_allclose(rec, h.S @ bottom, atol=1e-9)        # every aggregate is the sum of its bottom series


def test_method_algebra():
    rng = np.random.default_rng(1)
    h = HY.build(_attrs(), ["a1", "a2", "b1", "b2", "b3"], ["state"])
    bottom = rng.normal(10, 2, (5, 4))
    coherent = h.S @ bottom
    for m in ("bu", "ols", "wls_struct"):                          # coherent base forecasts are left unchanged
        np.testing.assert_allclose(HY.reconcile(h, coherent, m), coherent, atol=1e-9)
    base = rng.normal(10, 2, (h.m, 4))
    np.testing.assert_allclose(HY.reconcile(h, base, "bu")[-5:], base[-5:])
    G = HY.mapping(h, "ols")                                       # OLS: an orthogonal projection onto the coherent space
    P = h.S @ G
    np.testing.assert_allclose(P @ P, P, atol=1e-9)
    np.testing.assert_allclose(P, P.T, atol=1e-9)
    hist = np.array([[1.0] * 10, [3.0] * 10, [2.0] * 10, [2.0] * 10, [2.0] * 10])
    td = HY.reconcile(h, base, "td", history=hist)
    np.testing.assert_allclose(td[-5:, 0], base[0, 0] * np.array([1, 3, 2, 2, 2]) / 10)


def test_shrinkage_covariance_is_positive_definite():
    rng = np.random.default_rng(2)
    E = rng.normal(0, 1, (8, 5))                                    # fewer errors than series: the sample covariance is singular
    W = HY.shrink_cov(E)
    assert np.all(np.linalg.eigvalsh(W) > 0)


def _dataset(n_per_state=3, length=60, seed=4):
    rng = np.random.default_rng(seed)
    names, states, vals = [], [], []
    for s in ("A", "B"):
        for k in range(n_per_state):
            names.append(f"{s}{k}")
            states.append(s)
            vals.append(20 + 5 * np.sin(np.arange(length) * 2 * np.pi / 12) + rng.normal(0, 1, length))
    hdr = TSFHeader(relation="h", attributes=[("series_name", "string"), ("state", "string")], frequency="monthly",
                    horizon=6, missing=False, equal_length=True)
    return TSFDataset(header=hdr, attrs=pd.DataFrame({"series_name": names, "state": states}), values=vals)


def test_end_to_end_run(tmp_path):
    out = HY.run(_dataset(), RunConfig(engine="python", method="theta", output_dir=tmp_path), ["state"])
    s = out["summary"]
    assert set(s["variant"]) == {"base", *HY.METHODS}
    assert set(s["level"]) == {"total", "state", "bottom", "all"}
    bu = s[(s["variant"] == "bu") & (s["level"] == "bottom")]["MASE"].iloc[0]
    base = s[(s["variant"] == "base") & (s["level"] == "bottom")]["MASE"].iloc[0]
    assert bu == pytest.approx(base)                               # bottom-up keeps the bottom forecasts
    d = out["run_dir"]
    assert (d / "hierarchy_summary.csv").is_file() and (d / "forecasts_mint_shrink.csv").is_file()
    f = pd.read_csv(d / "forecasts_ols.csv").set_index("series_name")
    np.testing.assert_allclose(f.loc["total"], f.loc[["A0", "A1", "A2", "B0", "B1", "B2"]].sum(), rtol=1e-9)
    assert out["manifest"]["hierarchy"]["levels"] == ["state"]


def test_run_refuses_global_methods(tmp_path):
    with pytest.raises(RunError, match="local method"):
        HY.run(_dataset(), RunConfig(engine="python", task="global", method="pooled_regression", output_dir=tmp_path), ["state"])


def test_cli(tmp_path, capsys):
    from tsfstudio.cli import main
    from tsfstudio.tsf.writer import write_dataset
    p = write_dataset(tmp_path / "h.tsf", _dataset())
    rc = main(["reconcile", "--file", str(p), "--engine", "python", "--method", "theta", "--levels", "state",
               "--rec", "bu,ols", "--out", str(tmp_path / "runs")])
    out = capsys.readouterr().out
    assert rc == 0 and "Done ->" in out and "ols" in out
