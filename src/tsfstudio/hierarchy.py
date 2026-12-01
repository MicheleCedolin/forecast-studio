"""Hierarchical (cross-sectional) forecast reconciliation.

The bottom series of a dataset (e.g. M5 items) are aggregated along attribute columns of the .tsf file into a hierarchy:
the total, then one level per entry of `levels`. An entry is one attribute (``state_id``) or several joined by ``*`` for
a grouped level (``state_id*cat_id``). Base forecasts are made for every series of every level by one method, then
reconciled so that they add up:

    reconciled = S G base,   S: summing matrix (all series x bottom series), G: the method's mapping

Methods (Hyndman & Athanasopoulos, FPP3, ch. 11; Wickramasuriya, Athanasopoulos & Hyndman 2019):
  bu           bottom-up: G takes the bottom rows of the base forecasts.
  td           top-down with historical proportions: each bottom series gets the share of the total it had on average
               over the training data (Gross & Sohl 1990, method of average historical proportions).
  ols          G = (S'S)^-1 S'.
  wls_struct   weighted least squares with structural scaling, W = diag(S 1) (each series weighted by the number of
               bottom series it sums).
  mint_shrink  MinT with the shrinkage covariance (Schäfer & Strimmer 2005) of base-forecast errors. Here the errors are
               those of the same method fitted one horizon earlier and scored on the H observations before the test
               window (validation errors), not the one-step in-sample residuals of the original paper.

The bottom series must have equal length and end at the same time (the aggregation adds them position by position)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

METHODS = ("bu", "td", "ols", "wls_struct", "mint_shrink")


class HierarchyError(ValueError):
    """A problem with the hierarchy definition or the data, explained for the user."""


@dataclass
class Hierarchy:
    S: np.ndarray                  # (m, n) summing matrix; the last n rows are the identity (bottom series)
    names: list[str]               # m series names: "total", "<level>=<value>", ..., then the bottom names
    level_of: list[str]            # m level labels: "total", the level spec, ..., "bottom"
    n_bottom: int

    @property
    def m(self) -> int:
        return self.S.shape[0]


def build(attrs: pd.DataFrame, bottom_names: list[str], levels: list[str]) -> Hierarchy:
    """Summing matrix for the bottom series `bottom_names` (rows of `attrs` matched by series_name)."""
    if "series_name" not in attrs.columns:
        raise HierarchyError("The data have no series_name attribute.")
    a = attrs.assign(series_name=attrs["series_name"].astype(str)).drop_duplicates("series_name").set_index("series_name")
    missing = [n for n in bottom_names if n not in a.index]
    if missing:
        raise HierarchyError(f"No attributes for series {missing[:3]}.")
    a = a.loc[[str(n) for n in bottom_names]]
    n = len(bottom_names)
    rows, names, level_of = [np.ones(n)], ["total"], ["total"]
    for spec in levels:
        cols = [c.strip() for c in spec.split("*") if c.strip()]
        bad = [c for c in cols if c not in a.columns]
        if not cols or bad:
            raise HierarchyError(f"Level '{spec}': unknown attribute(s) {bad or spec}; available: {', '.join(map(str, a.columns))}.")
        key = a[cols].astype(str).agg("/".join, axis=1).to_numpy()
        for v in pd.unique(key):
            rows.append((key == v).astype(float))
            names.append(f"{spec}={v}")
            level_of.append(spec)
    S = np.vstack(rows + [np.eye(n)])
    return Hierarchy(S=S, names=names + [str(b) for b in bottom_names], level_of=level_of + ["bottom"] * n, n_bottom=n)


def shrink_cov(E: np.ndarray) -> np.ndarray:
    """Schäfer-Strimmer shrinkage of the error covariance towards its diagonal; E is (m series, T errors)."""
    E = np.asarray(E, dtype=np.float64)
    E = E[:, np.all(np.isfinite(E), axis=0)]
    T = E.shape[1]
    if T < 2:
        raise HierarchyError("MinT needs at least two error columns (validation errors) without missing values.")
    X = E - E.mean(axis=1, keepdims=True)
    W = X @ X.T / T
    sd = np.sqrt(np.diag(W))
    sd = np.where(sd > 0, sd, 1.0)
    Xs = X / sd[:, None]
    R = Xs @ Xs.T / T
    # variance of the correlation estimates (off-diagonal) and the shrinkage intensity
    w2 = (Xs ** 2) @ (Xs ** 2).T / T
    var_r = (w2 - R ** 2) * T / (T - 1) ** 2
    off = ~np.eye(len(R), dtype=bool)
    denom = float(np.sum(R[off] ** 2))
    lam = 0.0 if denom == 0 else float(np.clip(np.sum(var_r[off]) / denom, 0.0, 1.0))
    Rs = (1 - lam) * R
    np.fill_diagonal(Rs, 1.0)
    return Rs * np.outer(sd, sd)


def mapping(h: Hierarchy, method: str, *, errors: np.ndarray | None = None, history: np.ndarray | None = None) -> np.ndarray:
    """G (n x m) of the method. `errors` (m x T) for mint_shrink; `history` (n x T, bottom training data) for td."""
    S, n, m = h.S, h.n_bottom, h.m
    if method == "bu":
        G = np.zeros((n, m))
        G[:, m - n:] = np.eye(n)
        return G
    if method == "td":
        if history is None:
            raise HierarchyError("Top-down needs the bottom training data.")
        tot = float(np.nansum(np.nanmean(history, axis=1)))
        if tot == 0:
            raise HierarchyError("Top-down: the total is zero on average over the training data.")
        p = np.nanmean(history, axis=1) / tot
        G = np.zeros((n, m))
        G[:, 0] = p
        return G
    if method == "ols":
        Winv = np.eye(m)
    elif method == "wls_struct":
        Winv = np.diag(1.0 / S.sum(axis=1))
    elif method == "mint_shrink":
        if errors is None:
            raise HierarchyError("MinT needs base-forecast errors.")
        Winv = np.linalg.pinv(shrink_cov(errors))
    else:
        raise HierarchyError(f"Unknown reconciliation method {method!r} (valid: {', '.join(METHODS)}).")
    A = S.T @ Winv @ S
    return np.linalg.solve(A, S.T @ Winv)


def reconcile(h: Hierarchy, base: np.ndarray, method: str, **kw) -> np.ndarray:
    """Reconciled forecasts of every series (m x H) from base forecasts of every series (m x H)."""
    base = np.asarray(base, dtype=np.float64)
    if base.shape[0] != h.m:
        raise HierarchyError(f"Base forecasts for {base.shape[0]} series, the hierarchy has {h.m}.")
    return h.S @ (mapping(h, method, **kw) @ base)


def aggregate(h: Hierarchy, bottom: np.ndarray) -> np.ndarray:
    """All series of the hierarchy (m x T) from the bottom series (n x T)."""
    return h.S @ np.asarray(bottom, dtype=np.float64)


SUMMARY_METRICS = ("MASE", "RMSSE", "SMAPE", "MAE")


def run(dataset, cfg, levels: list[str], methods: tuple[str, ...] = METHODS, *, engine=None, dataset_id: str | None = None,
        progress=None) -> dict:
    """Test-split evaluation of reconciliation: base forecasts of every series of the hierarchy by `cfg.method` (a local
    method), reconciled by each of `methods`, scored against the held-out last H observations of every series.

    Writes <runs>/<id>/: hierarchy_summary.csv (mean of each measure per level and variant), forecasts_<variant>.csv
    (all series), series.csv (name and level of every series) and manifest.json. Returns {"run_dir", "summary"}."""
    import json
    import platform
    from datetime import datetime, timezone
    from pathlib import Path

    from . import __version__
    from .engines.base import EngineJob
    from .engines.registry import get_engine
    from .metrics import compute_error_table
    from .runner import RunError, _new_run_dir, _sha256, prepare

    bad = [m for m in methods if m not in METHODS]
    if bad:
        raise RunError(f"Unknown reconciliation method(s) {bad} (valid: {', '.join(METHODS)}).")
    if cfg.task != "local":
        raise RunError("Reconciliation runs one local method on every series of the hierarchy; choose a local method.")
    prep = prepare(dataset, cfg)
    if prep.excluded or len({len(t) for t in prep.train}) != 1:
        raise RunError("Reconciliation needs bottom series of equal length without exclusions (the levels are sums by position).")
    try:
        h = build(dataset.attrs, prep.names, levels)
    except HierarchyError as exc:
        raise RunError(str(exc)) from None
    H = prep.horizon
    Ytr, Yte = np.vstack(prep.train), prep.test
    all_tr, all_te = aggregate(h, Ytr), aggregate(h, Yte)
    eng = engine or get_engine(cfg.engine)
    ok, msg = eng.available()
    if not ok or not eng.supports("local", cfg.method):
        raise RunError(f"Engine '{eng.name}' cannot run '{cfg.method}': {msg if not ok else 'method not offered'}.")

    def job(train):
        return EngineJob(task="local", method=cfg.method, train=list(train), horizon=H, seasonality=prep.seasonality,
                         params=cfg.params, seed=cfg.seed, workers=cfg.workers)

    if progress:
        progress("base forecasts", 0, h.m)
    res = eng.run(job(all_tr), progress=progress)
    base = res.forecasts
    errors = None
    if "mint_shrink" in methods:
        if all_tr.shape[1] <= 2 * H + 2 or H < 2:
            raise RunError("MinT needs a horizon of at least 2 and training data longer than 2 horizons (validation window).")
        if progress:
            progress("validation forecasts (MinT)", 0, h.m)
        r_c = eng.run(job(all_tr[:, :-H]), progress=progress)
        errors = r_c.forecasts - all_tr[:, -H:]
    variants = {"base": base}
    for meth in methods:
        try:
            variants[meth] = reconcile(h, base, meth, errors=errors, history=Ytr)
        except (HierarchyError, np.linalg.LinAlgError) as exc:
            raise RunError(f"{meth}: {exc}") from None

    rows = []
    level_order = list(dict.fromkeys(h.level_of))
    for name, F in variants.items():
        tab = compute_error_table(F, all_te, list(all_tr), prep.seasonality, series_names=h.names,
                                  metrics=tuple(m for m in SUMMARY_METRICS if m in cfg.metrics) or ("MASE", "SMAPE"))
        tab = tab.assign(level=h.level_of)
        for lev in level_order + ["all"]:
            part = tab if lev == "all" else tab[tab["level"] == lev]
            row = {"variant": name, "level": lev, "n_series": int(len(part))}
            for c in tab.columns:
                if c != "level":
                    v = pd.to_numeric(part[c], errors="coerce")
                    row[c] = float(v[np.isfinite(v)].mean()) if np.isfinite(v).any() else np.nan
            rows.append(row)
    summary = pd.DataFrame(rows)

    label = dataset_id or (Path(dataset.source).stem if dataset.source else "dataset")
    cfg_r = type(cfg)(**{**cfg.__dict__, "method": f"{cfg.method}-reconciled"})
    run_id, run_dir = _new_run_dir(cfg_r, label)
    summary.to_csv(run_dir / "hierarchy_summary.csv", index=False)
    cols = [f"h{k}" for k in range(1, H + 1)]
    outputs = {"hierarchy_summary_csv": "hierarchy_summary.csv"}
    for name, F in variants.items():
        df = pd.DataFrame(F, columns=cols)
        df.insert(0, "series_name", h.names)
        df.to_csv(run_dir / f"forecasts_{name}.csv", index=False)
        outputs[f"forecasts_{name}_csv"] = f"forecasts_{name}.csv"
    pd.DataFrame({"series_name": h.names, "level": h.level_of}).to_csv(run_dir / "series.csv", index=False)
    outputs["series_csv"] = "series.csv"
    src = Path(dataset.source) if dataset.source else None
    manifest = {
        "schema": 1, "run_id": run_id, "mode": "reconciliation",
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "config": {**cfg.to_dict(), "effective_horizon": H, "effective_seasonality": list(prep.seasonality)},
        "dataset": {"id": label, "source": str(src) if src else None, "sha256": _sha256(src) if src and src.is_file() else None,
                    "frequency": dataset.frequency, "n_bottom": h.n_bottom, "n_series_hierarchy": h.m},
        "hierarchy": {"levels": list(levels), "methods": list(methods),
                      "mint_errors": "validation errors of the same method fitted one horizon earlier" if errors is not None else None},
        "engine": {"name": eng.name, "versions": res.versions, "elapsed_sec": res.elapsed_sec,
                   "fallbacks": len(res.fallbacks)},
        "software": {"tsfstudio": __version__, "python": platform.python_version(), "numpy": np.__version__,
                     "pandas": pd.__version__, "platform": platform.platform()},
        "warnings": (["Rounding to integers is not applied: rounded forecasts would no longer add up."] if prep.integer_conversion else [])
                    + list(res.notes),
        "outputs": outputs,
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return {"run_dir": run_dir, "summary": summary, "manifest": manifest}
