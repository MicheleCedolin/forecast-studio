"""Command-line helpers: `python -m tsfstudio <command>`.

  data-check   compares the presence and byte sizes of the bundled TSF files with the catalogue
  index        writes a summary of the existing files (number of series, length, share of missing/zero) to _index.json
  hash         produces SHA256SUMS.txt (data fingerprint; used in experiment manifests)
  template     writes the empty Excel template
  convert      converts Excel -> .tsf and prints the validation report
  engines      availability of the engine (the C++ engine, tsfcore) and of its optional libraries
  estimate     memory/time estimate for a run (without running)
  run          runs a model on a dataset: forecasts + error measures + Excel outputs + manifest
  doctor       environment check: Python, packages, memory, data; a quick live test of every method of the C++ engine
  app          starts the local web interface (opens in the browser; no extra installation needed)

The research commands of the full edition (golden, rank, reliability, instability, sweep) and its Python and R engines
are kept in the `python-edition` branch.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

from . import catalog as C


def _cmd_data_check(a) -> int:
    cat = C.load_catalog()
    rep = C.check_bundle(cat, a.data_dir)
    total = len(cat.entries)
    print(f"Data folder: {C._dir(a.data_dir).resolve()}")
    print(f"OK: {len(rep['ok'])}/{total} | missing: {len(rep['missing'])} | size mismatch: {len(rep['size_mismatch'])}")
    for k, label in (("missing", "MISSING"), ("size_mismatch", "SIZE MISMATCH")):
        for i in rep[k]:
            e = cat.get(i)
            print(f"  {label:14s} {e.id:30s} {e.file}  (expected {e.bytes:,} bytes)")
    if cat.not_bundled:
        print("Datasets mentioned in your code but not in the package:", ", ".join(m["id"] for m in cat.not_bundled))
    return 0 if (not a.strict or (not rep["missing"] and not rep["size_mismatch"])) else 1


def _cmd_index(a) -> int:
    def prog(i, k, n):
        print(f"[{k}/{n}] {i}", flush=True)
    idx = C.build_index(a.data_dir, a.ids or None, prog)
    print(f"{len(idx)} datasets summarised -> {C._dir(a.data_dir) / C.INDEX_FILENAME}")
    return 0


def _cmd_hash(a) -> int:
    d = C._dir(a.data_dir)
    lines = []
    for e in C.load_catalog().entries:
        p = d / e.file
        if not p.is_file():
            continue
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        lines.append(f"{h.hexdigest()}  {e.file}")
        print(lines[-1], flush=True)
    (d / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


def _cmd_template(a) -> int:
    from .excel import build_template
    print(build_template(a.out))
    return 0


def _cmd_convert(a) -> int:
    from .excel import excel_to_tsf
    ds, rep = excel_to_tsf(a.xlsx, a.out, fill_gaps=a.fill_gaps, lang=a.lang)
    if rep.text():
        print(rep.text())
    if ds is None:
        return 2
    print(f"Done: {ds.n_series} series, length {int(ds.lengths.min())}–{int(ds.lengths.max())}, frequency {ds.frequency}, horizon {ds.horizon} -> {a.out}")
    return 0


# ---------------------------------------------------------------------------------------------
# Run commands
# ---------------------------------------------------------------------------------------------
def _parse_params(items: list[str] | None) -> dict:
    out: dict = {}
    for it in items or []:
        if "=" not in it:
            raise SystemExit(f"--param must have the form 'key=value': {it!r}")
        k, v = it.split("=", 1)
        try:
            out[k.strip()] = json.loads(v)
        except ValueError:
            out[k.strip()] = v
    return out


def _load_for_run(a):
    from .runner import RunConfig
    from .tsf.reader import read_tsf

    entry = None
    if a.dataset:
        entry = C.load_catalog().get(a.dataset)
        if C.availability(entry, a.data_dir) != "ok":
            raise SystemExit(f"The data file of '{a.dataset}' was not found or does not match: run `data-check` first.")
        ds = C.load_entry(entry, a.data_dir, max_series=a.max_series)
    else:
        ds = read_tsf(a.file, max_series=a.max_series)
    cfg = RunConfig(engine=a.engine, task=a.task, method=a.method, horizon=a.horizon, lag=a.lag,
                    missing_policy=a.missing_policy, params=_parse_params(a.param), seed=a.seed, workers=a.workers,
                    max_series=a.max_series, output_dir=a.out, force=a.force,
                    integer_conversion={"auto": None, "on": True, "off": False}[a.integer_conversion])
    return ds, cfg, entry


def _print_preflight(rep, n_series: int) -> None:
    print(f"Number of series: {n_series}")
    if rep.memory:
        print("Memory :", rep.memory.message)
    if rep.runtime:
        print("Time   :", rep.runtime.message)
    for w in rep.warnings:
        print("WARNING:", w)


def _cmd_estimate(a) -> int:
    from .engines.registry import get_engine
    from .estimate import preflight
    from .runner import build_job, prepare

    ds, cfg, entry = _load_for_run(a)
    prep = prepare(ds, cfg, entry)
    job = build_job(prep, cfg, entry)
    eng = get_engine(cfg.engine)
    rep = preflight(job, engine=eng, probe=a.probe)
    _print_preflight(rep, len(prep.train))
    return 3 if rep.blocked else 0


def _cmd_run(a) -> int:
    from .engines.registry import get_engine
    from .estimate import preflight
    from .runner import RunError, build_job, prepare, run

    ds, cfg, entry = _load_for_run(a)
    prep = prepare(ds, cfg, entry)
    job = build_job(prep, cfg, entry)
    rep = preflight(job, engine=get_engine(cfg.engine))
    _print_preflight(rep, len(prep.train))
    if rep.blocked and not cfg.force:
        print("Run not started (memory). See the details above; you can force it with --force (not recommended).")
        return 3
    if rep.long_running and not a.yes:
        if sys.stdin.isatty():
            if input("This may take long. Continue? [y/N] ").strip().lower() not in ("y", "yes"):
                print("Cancelled.")
                return 1
        else:
            print("Long run: no interactive confirmation. Pass --yes to continue (or limit the number of series with --max-series).")
            return 1

    def prog(stage, done, total):
        print(f"[{stage}] {done}/{total}", flush=True)

    try:
        res = run(ds, cfg, entry=entry, dataset_id=a.dataset, engine=get_engine(cfg.engine), progress=prog)
    except RunError as exc:
        print("ERROR:", exc)
        return 2
    print(f"\nDone -> {res.run_dir}")
    print(res.summary.to_string(index=False, float_format=lambda x: f"{x:.4f}"))
    for w in res.manifest["warnings"]:
        print("WARNING:", w)
    return 0


def _csv_items(values) -> list[str]:
    """--x a,b --x c  ->  [a, b, c]"""
    return [v.strip() for item in (values or []) for v in str(item).split(",") if v.strip()]


def _cmd_reconcile(a) -> int:
    from . import hierarchy as HY
    from .engines.registry import get_engine
    from .runner import RunError

    ds, cfg, _ = _load_for_run(a)
    methods = tuple(_csv_items(a.rec)) or HY.METHODS
    try:
        out = HY.run(ds, cfg, _csv_items(a.levels), methods, engine=get_engine(cfg.engine), dataset_id=a.dataset,
                     progress=lambda st, d, t: print(f"[{st}] {d}/{t}", flush=True))
    except RunError as exc:
        print("ERROR:", exc)
        return 2
    print(f"\nDone -> {out['run_dir']}")
    s = out["summary"]
    print(s[s["level"] == "all"].to_string(index=False, float_format=lambda x: f"{x:.4f}"))
    for w in out["manifest"]["warnings"]:
        print("WARNING:", w)
    return 0


def _cmd_engines(a) -> int:
    from .engines import cpp_engine as CE
    from .engines.registry import engine_status
    for name, (ok, msg) in engine_status().items():
        print(f"{name:16s} {'AVAILABLE' if ok else 'MISSING':15s} {msg}")
    lgb, cb = CE.lightgbm_lib_path(), CE.catboost_paths()
    print(f"{'  lightgbm':16s} {'AVAILABLE' if lgb else 'MISSING':15s} {lgb or 'lib_lightgbm not found (pip install lightgbm, or TSFSTUDIO_LIGHTGBM_LIB)'}")
    print(f"{'  catboost':16s} {'AVAILABLE' if cb else 'MISSING':15s} {cb[0] if cb else 'CatBoost programs not found (third_party/catboost, see cpp/README.md)'}")
    return 0


def _doctor_engine(eng, train, versions_out: dict, train_intermittent=None) -> int:
    from .engines import EngineJob
    from .engines.common import INTERMITTENT

    bad = 0
    ok, msg = eng.available()
    print(f"\nEngine '{eng.name}': {'ok' if ok else 'MISSING'} — {msg}")
    if not ok:
        return 1
    import numpy as np
    for task, methods in (("local", eng.methods()["local"]), ("global", eng.methods()["global"])):
        for m in methods:
            try:
                tr = train_intermittent if (train_intermittent is not None and m in INTERMITTENT) else train
                seas = (6.0, 12.0) if m == "dshw" else (12.0,)          # dshw needs two nested seasonal periods
                r = eng.run(EngineJob(task=task, method=m, train=tr, horizon=6, seasonality=seas,
                                      lag=12 if task == "global" else None))
                fin = bool(np.isfinite(r.forecasts).all())
                note = f"fallback={len(r.fallbacks)}" + ("" if fin else " | NON-FINITE VALUE")
                if r.fallbacks:
                    note += f" ({r.fallbacks[0]['message'][:200]})"
                print(f"  {task}/{m:18s} ok     {r.elapsed_sec:6.2f} s   {note}")
                for n_ in [x for x in r.notes if "allback" not in x][:3]:
                    print(f"      i {n_[:200]}")
                bad += 0 if (fin and not r.fallbacks) else 1
                versions_out[eng.name] = r.versions
            except Exception as exc:  # noqa: BLE001
                first = str(exc).strip().splitlines()[0]
                if m == "catboost":
                    print(f"  {task}/{m:18s} WARNING: {first}")
                else:
                    print(f"  {task}/{m:18s} ERROR: {first}")
                    bad += 1
    return bad


def _cmd_doctor(a) -> int:
    """Environment check. Exit code 0: no critical problem. Every method of the C++ engine is tried on small series."""
    import platform

    import numpy as np

    from .engines import CppEngine
    from .estimate import available_memory_bytes

    print(f"Python {platform.python_version()} | numpy {np.__version__} | {platform.platform()}")
    print(f"CPU cores: {os.cpu_count()} | OPENBLAS_NUM_THREADS={os.environ.get('OPENBLAS_NUM_THREADS')}")
    mem = available_memory_bytes()
    print("Available memory:", f"{mem / 1024 ** 3:.1f} GB" if mem else "could not be read")
    rep = C.check_bundle(C.load_catalog(), a.data_dir)
    print(f"Data ({C._dir(a.data_dir).resolve()}): {len(rep['ok'])} ok, {len(rep['missing'])} missing, {len(rep['size_mismatch'])} mismatched")
    rng = np.random.default_rng(1)
    t = np.arange(120)
    train = [50 + 5 * np.sin(2 * np.pi * t / 12) + 0.05 * t + rng.normal(0, 1, 120) + 10 * i for i in range(3)]
    versions: dict = {}
    sparse = [np.where(rng.random(120) < 0.3, rng.poisson(4, 120) + 1.0, 0.0) for _ in range(3)]   # for the intermittent models
    bad = _doctor_engine(CppEngine(), train, versions, sparse)
    if versions:
        print("\nVersions:", json.dumps(versions, ensure_ascii=False))
    print("RESULT:", "no critical problem" if bad == 0 else f"{bad} problem(s) (see above)")
    return 0 if bad == 0 else 1


def _cmd_app(a) -> int:
    from .app.server import serve
    from .app.service import AppService
    svc = AppService(data_dir=a.data_dir, runs_dir=a.runs_dir, uploads_dir=a.uploads_dir)
    return serve(svc, port=a.port, open_browser=not a.no_browser)


def _safe_streams() -> None:
    """On Windows, when output is redirected to a pipe (| Tee-Object) or a file, Python uses the default encoding (cp1252) and
    CRASHES with UnicodeEncodeError on characters such as ı, ş, ğ, İ. To avoid a crash, characters that cannot be written become '?'."""
    for st in (sys.stdout, sys.stderr):
        try:
            st.reconfigure(errors="replace")
        except Exception:  # noqa: BLE001
            pass


def main(argv: list[str] | None = None) -> int:
    _safe_streams()
    p = argparse.ArgumentParser(prog="tsfstudio", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn, helptext in (("data-check", _cmd_data_check, "package status"), ("index", _cmd_index, "data summary"), ("hash", _cmd_hash, "SHA-256")):
        sp = sub.add_parser(name, help=helptext)
        sp.add_argument("--data-dir", default=None, help="default: $TSFSTUDIO_DATA_DIR or data/tsf")
        sp.set_defaults(fn=fn)
        if name == "data-check":
            sp.add_argument("--strict", action="store_true", help="exit with 1 if a file is missing or mismatched")
        if name == "index":
            sp.add_argument("--ids", nargs="*", help="only these datasets")
    sp = sub.add_parser("template", help="write an empty Excel template")
    sp.add_argument("out", type=Path)
    sp.set_defaults(fn=_cmd_template)
    sp = sub.add_parser("convert", help="Excel -> TSF")
    sp.add_argument("xlsx", type=Path)
    sp.add_argument("out", type=Path)
    sp.add_argument("--fill-gaps", action="store_true", help="fill missing dates with missing values")
    sp.add_argument("--lang", choices=("tr", "en"), default="en", help="language of the validation messages")
    sp.set_defaults(fn=_cmd_convert)
    sp = sub.add_parser("app", help="start the web interface")
    sp.add_argument("--port", type=int, default=8765, help="starting port (the next ones are tried if it is busy)")
    sp.add_argument("--no-browser", action="store_true", help="do not open the browser automatically")
    sp.add_argument("--data-dir", default=None, help="default: $TSFSTUDIO_DATA_DIR or data/tsf")
    sp.add_argument("--runs-dir", default=None, help="default: $TSFSTUDIO_RUNS_DIR or ./runs")
    sp.add_argument("--uploads-dir", default=None, help="default: $TSFSTUDIO_UPLOADS_DIR or ./uploads")
    sp.set_defaults(fn=_cmd_app)
    sp = sub.add_parser("engines", help="engine status")
    sp.set_defaults(fn=_cmd_engines)
    sp = sub.add_parser("doctor", help="environment check + quick live test of every method")
    sp.add_argument("--data-dir", default=None)
    sp.set_defaults(fn=_cmd_doctor)
    for name, fn, helptext in (("estimate", _cmd_estimate, "memory/time estimate"), ("run", _cmd_run, "run a model"),
                               ("reconcile", _cmd_reconcile, "hierarchical reconciliation: base forecasts on every level of a "
                                "hierarchy built from attribute columns, reconciled (bu, td, ols, wls_struct, mint_shrink)")):
        sp = sub.add_parser(name, help=helptext)
        g = sp.add_mutually_exclusive_group(required=True)
        g.add_argument("--dataset", help="catalogue id (e.g. nn5_weekly)")
        g.add_argument("--file", type=Path, help="direct path to a .tsf file")
        sp.add_argument("--data-dir", default=None)
        sp.add_argument("--engine", default="cpp", choices=("cpp",),
                        help="cpp (the C++ engine, the only engine of this edition)")
        sp.add_argument("--task", choices=("local", "global"), default="local")
        sp.add_argument("--method", required=True)
        sp.add_argument("--horizon", type=int, default=None)
        sp.add_argument("--lag", type=int, default=None)
        sp.add_argument("--max-series", type=int, default=None, help="only the first N series (quick trial)")
        sp.add_argument("--missing-policy", choices=("error", "zero", "locf", "interpolate"), default="error")
        sp.add_argument("--param", action="append", help="model parameter key=value (JSON); repeatable")
        sp.add_argument("--workers", type=int, default=1)
        sp.add_argument("--integer-conversion", choices=("auto", "on", "off"), default="auto",
                        help="round forecasts to integers: auto = the value in the catalogue (ON for count data such as car_parts and M5)")
        sp.add_argument("--seed", type=int, default=1)
        sp.add_argument("--out", default=None, help="output folder (default: $TSFSTUDIO_RUNS_DIR or ./runs)")
        sp.add_argument("--force", action="store_true", help="override the memory block (not recommended)")
        sp.set_defaults(fn=fn)
        if name == "estimate":
            sp.add_argument("--probe", action="store_true", help="measure the time by making a small trial run")
        elif name == "reconcile":
            sp.add_argument("--levels", action="append", required=True,
                            help="comma list of attribute columns, one level each; join columns with * for a grouped level "
                                 "(e.g. --levels state_id,store_id,cat_id*state_id)")
            sp.add_argument("--rec", action="append", help="comma list of reconciliation methods (default: all)")
        else:
            sp.add_argument("--yes", action="store_true", help="skip the long-run confirmation")
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
