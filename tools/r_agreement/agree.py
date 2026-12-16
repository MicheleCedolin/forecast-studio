"""Agreement of the C++ library with R, series by series (run by .github/workflows/r-agreement.yml).

    python agree.py prepare   --dataset m1_yearly --work work          download the data set, write R's input
    python agree.py cpp       --dataset m1_yearly --method bats --work work [--workers 4]
    (Rscript ref_forecast.R work/prepared/m1_yearly bats work/r/m1_yearly/bats 300 4)
    python agree.py compare   --dataset m1_yearly --method bats --work work    -> work/result/m1_yearly__bats.csv
    python agree.py summarise --results <folder with *.csv of all jobs> --out <folder>

The C++ side is the released package (`python -m tsfstudio run`); the R side is ref_forecast.R. Both receive the same
training values: the split is made by the package itself.

Per series: disc_pct = mean over the horizon of |a - b| / ((|a| + |b|) / 2) in percent (0 where both are 0), and the
MASE of both forecasts. A pair is called identical when disc_pct < 1e-6 (the rule of the validation study of the
software) and the two MASE values are compared by their relative difference.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
IDENTICAL_PCT = 1e-6
GLOBAL = ("pooled_regression",)
# Number of lags of the global models: the value of the package's catalogue for each dataset (the Monash benchmark's).
LAG = {"m1_yearly": 2, "m3_yearly": 2, "tourism_yearly": 2, "m3_other": 2, "m1_quarterly": 5, "m3_quarterly": 5,
       "tourism_quarterly": 5, "m1_monthly": 15, "m3_monthly": 15, "tourism_monthly": 15, "fred_md": 15,
       "hospital": 15, "cif_2016": 15, "nn5_weekly": 65, "m4_weekly": 65}


def datasets() -> dict:
    return {r["dataset"]: r for r in pd.read_csv(HERE / "datasets.csv", dtype=str).fillna("").to_dict("records")}


def fetch(ds: dict, dest: Path) -> Path:
    f = dest / ds["file"]
    if not f.is_file():
        dest.mkdir(parents=True, exist_ok=True)
        url = f"https://zenodo.org/records/{ds['zenodo_record']}/files/{Path(ds['file']).stem}.zip?download=1"
        req = urllib.request.Request(url, headers={"User-Agent": "r-agreement-check"})
        with urllib.request.urlopen(req, timeout=300) as fh:
            z = zipfile.ZipFile(io.BytesIO(fh.read()))
        f.write_bytes(z.read(next(n for n in z.namelist() if n.endswith(".tsf"))))
    sha = hashlib.sha256(f.read_bytes()).hexdigest()
    if sha != ds["sha256"]:
        raise SystemExit(f"{f.name}: SHA-256 {sha} is not the one of the study ({ds['sha256']})")
    return f


def prepare_cmd(a) -> None:
    from tsfstudio.runner import RunConfig, prepare
    from tsfstudio.tsf.reader import read_tsf
    ds = datasets()[a.dataset]
    f = fetch(ds, Path(a.work) / "data")
    prep = prepare(read_tsf(f), RunConfig(engine="cpp", method="snaive", horizon=int(ds["horizon"]),
                                          integer_conversion=False), None)
    out = Path(a.work) / "prepared" / a.dataset
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "train.bin", "wb") as fh:
        for s in prep.train:
            np.ascontiguousarray(s, dtype="<f8").tofile(fh)
    names = [str(n) for n in prep.names]
    (out / "lengths.txt").write_text("\n".join(str(len(s)) for s in prep.train) + "\n", encoding="utf-8")
    (out / "names.txt").write_text("\n".join(names) + "\n", encoding="utf-8")
    seas = ",".join(repr(float(x)) for x in prep.seasonality)
    (out / "spec.txt").write_text(f"horizon={prep.horizon}\nseasonality={seas}\nn_series={len(names)}\n", encoding="utf-8")
    print(f"{a.dataset}: {len(names)} series, horizon {prep.horizon}, seasonal periods {seas}")


def cpp_cmd(a) -> None:
    ds = datasets()[a.dataset]
    out = Path(a.work) / "cpp" / a.dataset / a.method
    cmd = [sys.executable, "-m", "tsfstudio", "run", "--file", str(Path(a.work) / "data" / ds["file"]),
           "--method", a.method, "--workers", str(a.workers), "--horizon", ds["horizon"],
           "--integer-conversion", "off", "--out", str(out), "--yes"]
    if a.method in GLOBAL:                      # one model for all series
        cmd += ["--task", "global", "--lag", str(LAG[a.dataset])]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:                       # e.g. a method that needs a seasonal period on yearly data
        out.mkdir(parents=True, exist_ok=True)
        (out / "not_run.txt").write_text((p.stderr or p.stdout).strip()[-2000:], encoding="utf-8")
        print(f"{a.dataset} {a.method}: the C++ run did not finish: {(p.stderr or p.stdout).strip().splitlines()[-1][:200]}")
    else:
        print(f"{a.dataset} {a.method}: C++ run finished")


def lag_cmd(a) -> None:
    """Prints the lag the C++ run of a global method used (from its manifest), for the reference script."""
    runs = [d for d in (Path(a.work) / "cpp" / a.dataset / a.method).glob("*") if (d / "manifest.json").is_file()]
    if not runs:
        raise SystemExit(f"{a.dataset} {a.method}: no C++ run")
    print(int(json.loads((runs[0] / "manifest.json").read_text(encoding="utf-8"))["config"]["lag"]))


def compare_cmd(a) -> None:
    res = Path(a.work) / "result"
    res.mkdir(parents=True, exist_ok=True)
    cdir = Path(a.work) / "cpp" / a.dataset / a.method
    rdir = Path(a.work) / "r" / a.dataset / a.method
    info = {"dataset": a.dataset, "method": a.method, "n_series": int(datasets()[a.dataset]["n_series_in_file"])}
    runs = [d for d in cdir.glob("*") if (d / "manifest.json").is_file()]
    if (rdir / "worker.txt").is_file():
        info.update(dict(line.split("=", 1) for line in (rdir / "worker.txt").read_text().splitlines() if "=" in line))
    if not runs or not (rdir / "forecasts.csv").is_file():
        info["status"] = "C++ run did not finish" if not runs else "R run did not finish"
        (res / f"{a.dataset}__{a.method}.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
        print(info)
        return
    run = runs[0]
    info["tsfstudio_manifest"] = json.loads((run / "manifest.json").read_text(encoding="utf-8")).get("versions", "")
    fc_c = pd.read_csv(run / "forecasts.csv", dtype={"series_name": str}).set_index("series_name")
    act = pd.read_csv(run / "test_actuals.csv", dtype={"series_name": str}).set_index("series_name")
    err = pd.read_csv(run / "errors_per_series.csv", dtype={"series_name": str}).set_index("series_name")
    fb_c = set(pd.read_csv(run / "fallbacks.csv", dtype=str)["series_name"]) if (run / "fallbacks.csv").is_file() else set()
    fc_r = pd.read_csv(rdir / "forecasts.csv", dtype={"series_name": str}).set_index("series_name")
    fb_r = set(pd.read_csv(rdir / "fallbacks.csv", dtype=str)["series_name"])
    info["cpp_fallbacks"], info["r_no_forecast"] = len(fb_c), len(fb_r)
    info["both_no_forecast"] = len(fb_c & fb_r)
    info["only_cpp_fallback"], info["only_r_no_forecast"] = len((fb_c - fb_r) & (set(fc_r.index) | fb_r)), len(fb_r - fb_c)
    common = [s for s in fc_r.index if s in fc_c.index and s not in fb_c]
    A, B, Y = fc_c.loc[common].to_numpy(float), fc_r.loc[common].to_numpy(float), act.loc[common].to_numpy(float)
    den = (np.abs(A) + np.abs(B)) / 2
    with np.errstate(divide="ignore", invalid="ignore"):
        disc = np.where(den > 0, np.abs(A - B) / den, 0.0).mean(axis=1) * 100
    mae_c, mae_r = np.abs(A - Y).mean(axis=1), np.abs(B - Y).mean(axis=1)
    mase_c = err.loc[common, "MASE"].to_numpy(float)
    with np.errstate(divide="ignore", invalid="ignore"):
        scale = mae_c / mase_c                                   # the in-sample scale the package used
        mase_r = mae_r / scale
        rel = np.abs(mase_c - mase_r) / np.abs(mase_r)
    rel = np.where(np.isfinite(rel), rel, np.where(mae_c == mae_r, 0.0, np.nan))
    tab = pd.DataFrame({"dataset": a.dataset, "method": a.method, "series_name": common, "disc_pct": disc,
                        "mase_cpp": mase_c, "mase_r": mase_r, "mase_rel_diff": rel})
    tab.to_csv(res / f"{a.dataset}__{a.method}.csv", index=False, float_format="%.12g")
    info.update({"status": "compared", "n_compared": len(common),
                 "n_identical": int((disc < IDENTICAL_PCT).sum()), "n_within_0.1pct": int((disc < 0.1).sum()),
                 "n_within_1pct": int((disc < 1).sum()), "max_disc_pct": float(disc.max()) if len(disc) else 0.0})
    (res / f"{a.dataset}__{a.method}.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    print({k: info[k] for k in ("dataset", "method", "n_series", "n_compared", "n_identical", "n_within_1pct", "max_disc_pct")})


def summarise_cmd(a) -> None:
    src, out = Path(a.results), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    infos = [json.loads(f.read_text(encoding="utf-8")) for f in sorted(src.rglob("*.json"))]
    units = pd.DataFrame(infos)
    units.to_csv(out / "r_agreement_units.csv", index=False)
    parts = [pd.read_csv(f, dtype={"series_name": str}) for f in sorted(src.rglob("*__*.csv"))]
    if not parts:
        raise SystemExit("no comparison found")
    t = pd.concat(parts, ignore_index=True)
    t.to_csv(out / "r_agreement_per_series.csv.gz", index=False)
    rows = []
    for m, g in t.groupby("method", sort=False):
        u = units[(units["method"] == m) & (units["status"] == "compared")]
        d = g["disc_pct"].to_numpy()
        r = g["mase_rel_diff"].to_numpy()
        dm = g.groupby("dataset")[["mase_cpp", "mase_r"]].mean()
        rows.append({"method": m, "datasets": g["dataset"].nunique(),
                     "datasets_complete": int((u["complete"] == "yes").sum()) if "complete" in u else "",
                     "series_in_datasets": int(pd.to_numeric(u["n_series"]).sum()), "series_compared": len(g),
                     "identical": int((d < IDENTICAL_PCT).sum()), "within_0.1pct": int((d < 0.1).sum()),
                     "within_1pct": int((d < 1).sum()), "median_disc_pct": float(np.median(d)),
                     "p95_disc_pct": float(np.quantile(d, 0.95)), "max_disc_pct": float(d.max()),
                     "mase_identical_1e-8": int((r < 1e-8).sum()), "mase_within_1pct": int((r < 1e-2).sum()),
                     "mean_mase_cpp": float(dm["mase_cpp"].mean()), "mean_mase_r": float(dm["mase_r"].mean()),
                     "max_rel_diff_dataset_mean": float((dm["mase_cpp"] / dm["mase_r"] - 1).abs().max()),
                     "only_one_side_without_forecast": int(u.get("only_cpp_fallback", pd.Series(dtype=float)).fillna(0).sum()
                                                           + u.get("only_r_no_forecast", pd.Series(dtype=float)).fillna(0).sum())})
    s = pd.DataFrame(rows)
    s.to_csv(out / "r_agreement_by_method.csv", index=False, float_format="%.10g")
    L = ["| Method | Datasets (complete) | Series compared | Identical | Within 0.1% | Within 1% | Largest | Mean MASE C++ "
         f"| Mean MASE {a.reference} |",
         "|:--|--:|--:|--:|--:|--:|--:|--:|--:|"]
    for x in rows:
        L.append(f"| {x['method']} | {x['datasets']} ({x['datasets_complete']}) | {x['series_compared']:,} of {x['series_in_datasets']:,} "
                 f"| {x['identical']:,} | {x['within_0.1pct']:,} | {x['within_1pct']:,} | {x['max_disc_pct']:.3g}% "
                 f"| {x['mean_mase_cpp']:.4f} | {x['mean_mase_r']:.4f} |")
    (out / "r_agreement_by_method.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("prepare", "cpp", "compare", "lag"):
        p = sub.add_parser(name)
        p.add_argument("--dataset", required=True)
        p.add_argument("--work", default="work")
        if name != "prepare":
            p.add_argument("--method", required=True)
        if name == "cpp":
            p.add_argument("--workers", type=int, default=4)
    p = sub.add_parser("summarise")
    p.add_argument("--results", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--reference", default="R", help="name of the reference in the table heading")
    a = ap.parse_args()
    {"prepare": prepare_cmd, "cpp": cpp_cmd, "compare": compare_cmd, "lag": lag_cmd, "summarise": summarise_cmd}[a.cmd](a)


if __name__ == "__main__":
    main()
