"""Interface service layer: business logic independent of HTTP (testable).

Responsibilities: datasets (catalogue + uploads), model registry, configuration validation, pre-run check (memory/time), background
run (one job at a time; progress/cancel), past runs, series chart data, error distribution, Excel/TSF upload.

Security: the client never supplies a file PATH. A dataset is selected only by catalogue id or by a name in the uploads folder;
downloadable files are limited to the outputs listed in the run manifest.
"""
from __future__ import annotations

import json
import math
import os
import platform
import re
import subprocess
import sys
import threading
import time
import traceback
from collections import OrderedDict
from dataclasses import asdict
from pathlib import Path

import numpy as np

from .. import __version__
from .. import catalog as C
from ..engines.base import EngineCancelled, EngineError
from ..engines.registry import cpp_only, get_engine
from ..estimate import available_memory_bytes, preflight
from ..metrics import ALL_METRICS, DEFAULT_METRICS
from ..runner import MISSING_POLICIES, RunConfig, RunError, build_job, prepare_future, prepare_origins, run
from ..seasonality import FREQUENCIES, primary_period, seasonality_for
from ..tsf.reader import TSFDataset, read_tsf, read_tsf_header
from .. import xreg as XR
from . import models_info as MI
from .svc_common import (
    PREVIEW_SERIES, SPARK_SERIES, CACHE_MAX_BYTES, STATS_MAX_BYTES, MAX_UPLOAD, UPLOAD_PREFIX, QUICK_COUNT_BYTES,
    MAX_LIVE_TSF, SETTINGS_FILE, DEFAULT_SETTINGS, SOURCE_SUFFIX, FILE_NOTES, CPP_ONLY_NOTE, AppError, clean,
    _safe_name, Job,
)
from .svc_features import FeaturesMixin
from .svc_runs import RunsMixin

__all__ = [
    "AppService", "PREVIEW_SERIES", "SPARK_SERIES", "CACHE_MAX_BYTES", "STATS_MAX_BYTES", "MAX_UPLOAD",
    "UPLOAD_PREFIX", "QUICK_COUNT_BYTES", "MAX_LIVE_TSF", "SETTINGS_FILE", "DEFAULT_SETTINGS", "SOURCE_SUFFIX",
    "FILE_NOTES", "CPP_ONLY_NOTE", "AppError", "clean", "_safe_name", "Job",
]


class AppService(FeaturesMixin, RunsMixin):
    def __init__(self, data_dir: str | os.PathLike | None = None, runs_dir: str | os.PathLike | None = None,
                 uploads_dir: str | os.PathLike | None = None):
        self.data_dir = Path(data_dir) if data_dir else C.default_data_dir()
        self.runs_dir = Path(runs_dir) if runs_dir else Path(os.environ.get("TSFSTUDIO_RUNS_DIR", "runs"))
        self.uploads_dir = Path(uploads_dir) if uploads_dir else Path(os.environ.get("TSFSTUDIO_UPLOADS_DIR", "uploads"))
        self.catalog = C.load_catalog()
        self._lock = threading.RLock()
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._ds_cache: OrderedDict[tuple, TSFDataset] = OrderedDict()
        self._engine_cache: tuple[float, dict] | None = None
        self._run_cache: OrderedDict[str, dict] = OrderedDict()
        self._runs_index: dict[str, tuple[float, dict]] = {}
        self._stats_cache: dict[str, dict] = {}
        self._quick_cache: dict[str, tuple] = {}
        self._seq = 0
        self._queue: list[tuple[Job, tuple]] = []         # waiting jobs, oldest first: (job, (target, args))

    # ============================================================================================ sistem / motorlar
    def engines(self, refresh: bool = False) -> dict:
        with self._lock:
            if self._engine_cache and not refresh and time.time() - self._engine_cache[0] < 90:
                return self._engine_cache[1]
        out = {}
        for name in ("python", "r", "cpp"):
            if name == "python" and cpp_only():
                out[name] = {"available": False, "message": CPP_ONLY_NOTE, "methods": None}
                continue
            # A missing optional library makes an engine (or some of its methods) unavailable, never the page fail.
            try:
                eng = get_engine(name)
                ok, msg = eng.available()
                methods = eng.methods() if ok else None
            except Exception as exc:  # noqa: BLE001
                ok, msg, methods = False, f"{type(exc).__name__}: {exc}", None
            out[name] = {"available": bool(ok), "message": msg, "methods": methods}
        with self._lock:
            self._engine_cache = (time.time(), out)
        return out

    def system(self, refresh: bool = False) -> dict:
        mem = available_memory_bytes()
        eng = self.engines(refresh)
        cur = self.current_job()
        return {"version": __version__, "python": platform.python_version(), "platform": platform.platform(),
                "cpu": os.cpu_count(), "free_memory_gb": None if not mem else round(mem / 1024 ** 3, 2),
                "cpp_only": cpp_only(),
                "data_dir": str(self.data_dir.resolve()), "runs_dir": str(self.runs_dir.resolve()),
                "uploads_dir": str(self.uploads_dir.resolve()),
                "engines": {k: {"available": v["available"], "message": v["message"]} for k, v in eng.items()},
                "busy": cur is not None,
                "settings": self.settings(),
                # The running job itself, so a reloaded page can show its progress and Cancel again (UI review H2).
                "job": cur.view() if cur is not None else None,
                "queue": self.queue()}

    def _model_list(self) -> list[dict]:
        """The interface's model list. In the C++-only installation (the Windows package, or TSFSTUDIO_CPP_ONLY=1) a model
        that no available engine offers is left out altogether (owner's decision, 29 Nov 2026: the deep/foundation models
        and CatBoost cannot run there); a source installation lists every model and marks the unavailable ones."""
        eng = self.engines()
        cat = MI.build_catalog({k: (v["methods"] if v["available"] else None) for k, v in eng.items()})
        if cpp_only():
            cat = [m for m in cat if any(e["available"] for e in m["engines"].values())]
        return cat

    def learn(self) -> dict:
        """The Learn view: explanations and references of the models an available engine offers, every measure and the
        series features (the same builder as the browser edition's web/learn.json)."""
        from .learn import build_learn
        names = {"python": "Python", "r": "R", "cpp": "C++"}
        avail = {m["id"]: [names[k] for k, e in m["engines"].items() if e["available"]] for m in self._model_list()}
        avail = {k: v for k, v in avail.items() if v}

        def extra(mid: str) -> dict:
            info = MI.MODELS[mid]
            return {"task": info["task"], "engines": avail[mid], "cost": info.get("cost", "")}
        out = build_learn(avail, extra)
        out["cpp_only"] = cpp_only()
        return out

    def models(self) -> dict:
        cat = self._model_list()
        return {"groups": [{"id": g, "title": t, "text": x} for g, t, x in MI.GROUPS], "models": cat,
                "metrics": MI.METRICS_INFO, "metric_defaults": list(DEFAULT_METRICS),
                "metric_all": list(ALL_METRICS),
                "metric_refs": [dict(MI.REFS[k], key=k) for k in MI.METRIC_REFS],
                "ref_table": {k: dict(v, key=k) for k, v in MI.REFS.items()},
                "missing_policies": [
                    {"value": "error", "label": "Stop with an error (default)",
                     "help": "If the training part has missing values the run does not start; nothing is changed silently."},
                    {"value": "locf", "label": "Carry last value forward (LOCF)", "help": "A missing value is filled with the previous observation."},
                    {"value": "interpolate", "label": "Linear interpolation", "help": "Missing values are filled linearly between neighbouring observations."},
                    {"value": "zero", "label": "Fill with zero", "help": "Missing values are treated as 0 (only meaningful when missing means no demand)."}]}

    # ============================================================================================ settings
    def _settings_path(self) -> Path:
        return self.runs_dir / SETTINGS_FILE

    def settings(self) -> dict:
        """The app settings; anything missing or unreadable falls back to the defaults (the add-on is off)."""
        out = dict(DEFAULT_SETTINGS)
        try:
            saved = json.loads(self._settings_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return out
        if isinstance(saved, dict):
            for k, v in saved.items():
                if k in DEFAULT_SETTINGS and isinstance(v, type(DEFAULT_SETTINGS[k])):
                    out[k] = v
        return out

    def save_settings(self, payload: dict) -> dict:
        if not isinstance(payload, dict):
            raise AppError("Settings must be an object.")
        cur = self.settings()
        for k, v in payload.items():
            if k not in DEFAULT_SETTINGS:
                raise AppError(f"Unknown setting: {k}")
            if not isinstance(v, type(DEFAULT_SETTINGS[k])):
                raise AppError(f"Setting {k} must be {type(DEFAULT_SETTINGS[k]).__name__}.")
            cur[k] = v
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._settings_path().with_suffix(".tmp")
        tmp.write_text(json.dumps(cur, indent=2), encoding="utf-8")
        os.replace(tmp, self._settings_path())
        return cur

    # ============================================================================================ datasets
    def _upload_path(self, ds_id: str) -> Path:
        name = ds_id[len(UPLOAD_PREFIX):]
        if not re.fullmatch(r"[A-Za-z0-9_.\-]+", name or ""):
            raise AppError("Invalid uploaded dataset name.", 404)
        p = self.uploads_dir / f"{name}.tsf"
        if not p.is_file():
            raise AppError(f"Uploaded dataset not found: {name}", 404)
        return p

    def resolve(self, ds_id: str) -> tuple[C.DatasetEntry | None, Path]:
        if not isinstance(ds_id, str) or not ds_id:
            raise AppError("No dataset selected.")
        if ds_id.startswith(UPLOAD_PREFIX):
            return None, self._upload_path(ds_id)
        try:
            entry = self.catalog.get(ds_id)
        except KeyError:
            raise AppError(f"Unknown dataset: {ds_id}", 404) from None
        st = C.availability(entry, self.data_dir)
        if st != "ok":
            what = "was not found" if st == "missing" else "has a size that does not match the catalogue (possibly corrupted or a different version)"
            raise AppError(f"Data file for '{ds_id}' {what}: {self.data_dir / entry.file}")
        return entry, self.data_dir / entry.file

    # ---- external regressors (tsfstudio.xreg)
    def _xreg_store(self, ds_id: str) -> Path:
        """Where an uploaded regressor file of a dataset is kept: next to an uploaded .tsf, or in uploads/_xreg/ for a
        catalogue dataset (the data folder is never written to)."""
        if ds_id.startswith(UPLOAD_PREFIX):
            p = self._upload_path(ds_id)
            return p.with_name(p.stem + XR.SIDECAR_SUFFIX)
        return self.uploads_dir / "_xreg" / f"{_safe_name(ds_id + '.tsf')}{XR.SIDECAR_SUFFIX}"

    def xreg_path(self, ds_id: str) -> Path | None:
        """The regressor file of a dataset: the uploaded one, else <stem>.xreg.csv next to the data file."""
        _, path = self.resolve(ds_id)
        p = self._xreg_store(ds_id)
        return p if p.is_file() else XR.sidecar_for(path)

    def _xreg_info(self, ds_id: str, frequency: str | None) -> dict | None:
        p = self.xreg_path(ds_id)
        if p is None:
            return None
        try:
            return {**XR.read_xreg(p, frequency).describe(), "file": p.name, "error": None}
        except XR.XregError as exc:
            return {"names": [], "file": p.name, "error": str(exc)}

    def upload_xreg(self, ds_id: str, tmp_path: Path) -> dict:
        """Checks a regressor CSV against the dataset's frequency and keeps it as that dataset's regressor file."""
        _, path = self.resolve(ds_id)
        freq = read_tsf_header(path).frequency
        try:
            table = XR.read_xreg(tmp_path, freq)
        except XR.XregError as exc:
            return {"ok": False, "errors": [str(exc).replace(tmp_path.name, "the file")], "warnings": []}
        dest = self._xreg_store(ds_id)
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(tmp_path, dest)
        return {"ok": True, "id": ds_id, "errors": [], "warnings": [],
                "xreg": {**table.describe(), "source": dest.name, "file": dest.name, "error": None}}

    def _load(self, ds_id: str, max_series: int | None = None) -> tuple[TSFDataset, C.DatasetEntry | None]:
        entry, path = self.resolve(ds_id)
        key = (ds_id, max_series)
        with self._lock:
            if key in self._ds_cache:
                self._ds_cache.move_to_end(key)
                return self._ds_cache[key], entry
        ds = read_tsf(path, max_series=max_series)
        if path.stat().st_size <= CACHE_MAX_BYTES:
            with self._lock:
                self._ds_cache[key] = ds
                while len(self._ds_cache) > 3:
                    self._ds_cache.popitem(last=False)
        return ds, entry

    def _index(self) -> dict:
        try:
            return C.load_index(self.data_dir)
        except Exception:  # noqa: BLE001
            return {}

    def _quick_stats(self, e: C.DatasetEntry, st: str) -> dict:
        """Frequency and number of series without the full index (UI review L9): the header for frequency, a line count
        after @data for the series of files up to QUICK_COUNT_BYTES; cached by file size and time. Missing files get the
        frequency written in their catalogue file name, if any."""
        if st == "missing":
            stem = Path(e.file).stem
            freq = next((f for f in sorted(FREQUENCIES, key=len, reverse=True) if f in stem), None)
            return {"frequency": freq, "n_series": None}
        p = self.data_dir / e.file
        try:
            stt = p.stat()
        except OSError:
            return {}
        key = (str(p), stt.st_size, stt.st_mtime)
        hit = self._quick_cache.get(e.id)
        if hit and hit[0] == key:
            return hit[1]
        out: dict = {}
        try:
            out["frequency"] = read_tsf_header(p).frequency
            if stt.st_size <= QUICK_COUNT_BYTES:
                with open(p, "rb") as fh:
                    body = fh.read()
                at = body.lower().find(b"@data")
                if at >= 0:
                    out["n_series"] = sum(1 for ln in body[at:].splitlines()[1:] if ln.strip() and not ln.startswith(b"#"))
        except Exception:  # noqa: BLE001 - a broken file shows its status, not an error page
            out = {}
        self._quick_cache[e.id] = (key, out)
        return out

    def datasets(self) -> dict:
        idx = self._index()
        items = []
        for e in self.catalog.entries:
            st = C.availability(e, self.data_dir)
            s = idx.get(e.id) or self._quick_stats(e, st)
            items.append({
                "id": e.id, "kind": "catalog", "title": e.domain, "file": e.file, "bytes": e.bytes, "status": st,
                "source_url": e.source_url, "source_note": e.source_note,
                "frequency": s.get("frequency"), "n_series": s.get("n_series"), "len_median": s.get("len_median"),
                "horizon": e.horizon_override if e.horizon_override is not None else s.get("horizon"),
                "lag": e.lag, "lag_origin": e.lag_origin, "integer_conversion": e.integer_conversion,
                "local_methods": list(e.local_methods), "global_methods": list(e.global_methods)})
        for p in sorted(self.uploads_dir.glob("*.tsf")) if self.uploads_dir.is_dir() else []:
            try:
                h = read_tsf_header(p)
            except Exception:  # noqa: BLE001
                continue
            items.append({"id": f"{UPLOAD_PREFIX}{p.stem}", "kind": "upload", "title": h.relation or p.stem, "file": p.name,
                          "bytes": p.stat().st_size, "status": "user", "frequency": h.frequency, "n_series": None, "len_median": None,
                          "horizon": h.horizon, "lag": None, "lag_origin": None, "integer_conversion": False,
                          "local_methods": [], "global_methods": [],
                          "online": (self.uploads_dir / f"{p.stem}{SOURCE_SUFFIX}").is_file()})
        return {"items": items, "missing": sum(1 for i in items if i["status"] == "missing"),
                "data_dir": str(self.data_dir.resolve())}

    def open_data_folder(self) -> dict:
        """Opens the data folder in the file manager of this computer (the app runs locally); creates it if needed.
        The answer always carries the path, so the page can show it when no file manager could be started."""
        d = self.data_dir.resolve()
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise AppError(f"The data folder could not be created: {d} ({exc})") from exc
        opened = False
        try:
            if sys.platform.startswith("win"):
                os.startfile(str(d))  # type: ignore[attr-defined]  # noqa: S606
                opened = True
            else:
                tool = "open" if sys.platform == "darwin" else "xdg-open"
                subprocess.Popen([tool, str(d)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # noqa: S603
                opened = True
        except (OSError, AttributeError):
            opened = False
        return {"path": str(d), "opened": opened}

    @staticmethod
    def demand_profile(values: list[np.ndarray]) -> dict:
        """Syntetos-Boylan-Croston (2005) classification: thresholds ADI >= 1.32 and CV² >= 0.49."""
        counts = {"smooth": 0, "erratic": 0, "intermittent": 0, "lumpy": 0, "all_zero": 0}
        for v in values:
            x = np.asarray(v, dtype=float)
            x = x[~np.isnan(x)]
            nz = x[x != 0]
            if x.size == 0 or nz.size == 0:
                counts["all_zero"] += 1
                continue
            adi = x.size / nz.size
            cv2 = float((nz.std() / nz.mean()) ** 2) if nz.mean() != 0 else math.inf
            key = ("smooth" if cv2 < 0.49 else "erratic") if adi < 1.32 else ("intermittent" if cv2 < 0.49 else "lumpy")
            counts[key] += 1
        n = max(sum(counts.values()), 1)
        return {"n": sum(counts.values()), "counts": counts, "share": {k: v / n for k, v in counts.items()}}

    @staticmethod
    def _downsample(y: np.ndarray, max_points: int = 260) -> list:
        y = np.asarray(y, dtype=float)
        if y.size > max_points:
            idx = np.linspace(0, y.size - 1, max_points).round().astype(int)
            y = y[idx]
        return [None if not math.isfinite(v) else round(float(v), 4) for v in y]

    def dataset_detail(self, ds_id: str) -> dict:
        entry, path = self.resolve(ds_id)
        header = read_tsf_header(path)
        ds = read_tsf(path, max_series=PREVIEW_SERIES)
        freq = header.frequency
        seas = seasonality_for(freq)
        stats = (self._index().get(ds_id) if entry else None) or self._stats_cache.get(ds_id)
        stats_note = None
        if not stats:
            size = path.stat().st_size
            if size <= STATS_MAX_BYTES:
                full, _ = self._load(ds_id)
                stats = C.dataset_stats(full)
                self._stats_cache[ds_id] = stats
                if entry is not None:
                    try:
                        C.build_index(self.data_dir, [ds_id])
                    except Exception:  # noqa: BLE001
                        pass
            else:
                stats_note = ("File is large; the full summary was not computed. You can generate it once in a terminal with `python -m tsfstudio index --ids "
                              f"{ds_id}`.")
        lens = ds.lengths
        zero_share = float(np.mean([np.mean(v[~np.isnan(v)] == 0) if (~np.isnan(v)).any() else 0 for v in ds.values])) if ds.values else None
        horizon = (entry.effective_horizon(header) if entry else header.horizon)
        names = ds.series_names
        return clean({
            "id": ds_id, "kind": "catalog" if entry else "upload",       # UI review M5: the Settings lead depends on it
            "title": (entry.domain if entry else header.relation), "file": path.name, "bytes": path.stat().st_size,
            "frequency": freq, "header_horizon": header.horizon, "horizon": horizon,
            "seasonality": list(seas), "primary_period": primary_period(seas),
            "lag": entry.lag if entry else None, "lag_origin": entry.lag_origin if entry else None,
            "lag_suggestion": None if entry and entry.lag else max(2, min(primary_period(seas), 60)),
            "integer_conversion": bool(entry.integer_conversion) if entry else False,
            "recommended_local": list(entry.recommended_local_methods(header)) if entry else [],
            "recommended_global": list(entry.global_methods) if entry else [],
            "study_methods": list(entry.local_methods) if entry else [],
            "stats": stats, "stats_note": stats_note,
            "preview": {"n_read": ds.n_series, "len_min": int(lens.min()) if lens.size else None, "len_max": int(lens.max()) if lens.size else None,
                        "zero_share": zero_share, "profile": self.demand_profile(ds.values),
                        "series": [{"name": names[i], "n": int(len(ds.values[i])), "y": self._downsample(ds.values[i])}
                                   for i in range(min(SPARK_SERIES, ds.n_series))]},
            "consistency": ds.consistency_warnings(),
            "xreg": self._xreg_info(ds_id, freq),
            "data_source": None if entry else self.data_source(ds_id)})

    # ============================================================================================ configuration
    def parse_config(self, payload: dict) -> tuple[RunConfig, C.DatasetEntry | None, str]:
        if not isinstance(payload, dict):
            raise AppError("Invalid request body.")
        ds_id = payload.get("dataset")
        self.resolve(ds_id)                                          # existence check
        entry = None if str(ds_id).startswith(UPLOAD_PREFIX) else self.catalog.get(ds_id)
        method = payload.get("method")
        engine = payload.get("engine") or "python"
        if method not in MI.MODELS:
            raise AppError(f"Unknown method: {method!r}")
        if engine not in ("python", "r", "cpp"):
            raise AppError(f"Unknown engine: {engine!r}")
        info = MI.MODELS[method]
        if engine not in info["engines"]:
            raise AppError(f"'{info['name']}' is not available in the {engine} engine.")
        task = info["task"]

        def opt_int(key, lo=1):
            v = payload.get(key)
            if v in (None, ""):
                return None
            try:
                f = float(v)
            except (TypeError, ValueError):
                raise AppError(f"'{key}' must be a number.") from None
            if f != int(f) or int(f) < lo:
                raise AppError(f"'{key}' must be a whole number of at least {lo}.")
            return int(f)

        ic = payload.get("integer_conversion", "auto")
        if ic not in ("auto", "on", "off", None):
            raise AppError("integer_conversion must be 'auto', 'on' or 'off'.")
        mp = payload.get("missing_policy") or "error"
        if mp not in MISSING_POLICIES:
            raise AppError(f"Invalid missing-value policy: {mp}")
        metrics = payload.get("metrics") or list(DEFAULT_METRICS)
        if not isinstance(metrics, list) or not metrics or any(m not in ALL_METRICS for m in metrics):
            raise AppError("Invalid metric selection.")
        workers = opt_int("workers") or 1
        workers = min(workers, max(1, (os.cpu_count() or 1)))
        cfg = RunConfig(engine=engine, task=task, method=method, horizon=opt_int("horizon"), lag=opt_int("lag") if task == "global" else None,
                        integer_conversion={"auto": None, None: None, "on": True, "off": False}[ic], missing_policy=mp,
                        params=self._params(info, engine, payload.get("params") or {}), seed=opt_int("seed", 0) if payload.get("seed") not in (None, "") else 1,
                        workers=workers, max_series=opt_int("max_series"), metrics=tuple(metrics), output_dir=self.runs_dir,
                        origins=opt_int("origins") or 1, origin_step=opt_int("origin_step"),
                        intervals=self._levels(payload.get("intervals")), mode=self._mode(payload.get("mode")))
        if method in XR.XREG_METHODS:
            xp = self.xreg_path(ds_id)
            if xp is None:
                raise AppError(f"'{info['name']}' needs external regressors: upload a regressor file (CSV with a date column, an "
                               "optional series_name column and one column per regressor) in the Data step first.")
            cfg.xreg_path = str(xp)
        if cfg.mode == "future" and cfg.origins > 1:
            raise AppError("A forecast of the future has one origin, the end of the data; set Forecast origins to 1.")
        if cfg.origins > 50:
            raise AppError("At most 50 forecast origins.")
        return cfg, entry, ds_id

    @staticmethod
    def _mode(v) -> str:
        """UI review M8: "test" (hold out the last H observations and score) or "future" (forecast beyond the data)."""
        if v in (None, "", "test"):
            return "test"
        if v == "future":
            return "future"
        raise AppError("mode must be 'test' or 'future'.")

    @staticmethod
    def _levels(v) -> tuple[int, ...]:
        if v in (None, "", []):
            return ()
        if not isinstance(v, list):
            raise AppError("intervals must be a list of levels.")
        try:
            levels = sorted({int(x) for x in v})
        except (TypeError, ValueError):
            raise AppError("Prediction-interval levels must be whole numbers.") from None
        if any(not 50 <= lv <= 99 for lv in levels):
            raise AppError("Prediction-interval levels must be between 50 and 99.")
        return tuple(levels)

    @staticmethod
    def _scale_for_origins(rep, origins: int, intervals: bool = False) -> None:
        """A rolling-origin run fits the model once per origin: scale the one-origin time estimate."""
        fits = origins * (2 if intervals else 1)
        if fits > 1 and rep.runtime is not None and rep.runtime.seconds:
            rep.runtime.seconds *= fits
            why = []
            if origins > 1:
                why.append(f"{origins} forecast origins")
            if intervals:
                why.append("a calibration fit for the prediction intervals")
            rep.runtime.message = f"{rep.runtime.message} With {' and '.join(why)}: {fits} fits, about {fits} times as long."

    @staticmethod
    def _params(info: dict, engine: str, given: dict) -> dict:
        """Validates against the schema; parameters with a default are written EXPLICITLY (the manifest records the full set)."""
        if not isinstance(given, dict):
            raise AppError("params must be an object.")
        schema = {p["key"]: p for p in info["params"] if engine in p["engines"]}
        unknown = [k for k in given if k not in schema]
        if unknown:
            raise AppError(f"Unrecognised parameter for this method/engine: {', '.join(unknown)}")
        flat: dict = {}
        for k, p in schema.items():
            v = given.get(k, p["default"])
            if v in (None, ""):
                continue
            kind = p["kind"]
            try:
                if kind == "int":
                    f = float(v)
                    if f != int(f):
                        raise ValueError
                    v = int(f)
                elif kind == "float":
                    v = float(v)
                elif kind == "bool":
                    v = bool(v)
                elif kind == "choice":
                    if str(v) not in [c["value"] for c in p["choices"]]:
                        raise ValueError
                    v = str(v)
            except (TypeError, ValueError):
                raise AppError(f"Invalid value for '{p['label']}': {v!r}") from None
            if kind in ("int", "float"):
                if p["min"] is not None and v < p["min"]:
                    raise AppError(f"'{p['label']}' must be at least {p['min']}.")
                if p["max"] is not None and v > p["max"]:
                    raise AppError(f"'{p['label']}' must be at most {p['max']}.")
            flat[k] = v
        out: dict = {}
        for k, v in flat.items():                      # "catboost.depth" -> {"catboost": {"depth": ...}}
            if "." in k:
                a, b = k.split(".", 1)
                out.setdefault(a, {})[b] = v
            else:
                out[k] = v
        return out

    # ============================================================================================ pre-run check
    def estimate(self, payload: dict, probe: bool = False) -> dict:
        cfg, entry, ds_id = self.parse_config(payload)
        try:
            ds, _ = self._load(ds_id, cfg.max_series)
            if cfg.mode == "future":
                prep, step = prepare_future(ds, cfg, entry), None
            else:
                prep, _, step = prepare_origins(ds, cfg, entry)
            job = build_job(prep, cfg, entry)
        except RunError as exc:
            return {"ok": False, "error": str(exc)}
        eng = get_engine(cfg.engine)
        ok, msg = eng.available()
        if not ok:
            return {"ok": False, "error": f"Engine '{eng.name}' is not available: {msg}"}
        if not eng.supports(cfg.task, cfg.method):
            return {"ok": False, "error": f"Engine '{eng.name}' does not offer '{cfg.method}' right now (the library may not be installed). {msg}"}
        if probe and self.current_job() is not None:
            probe = False
        rep = preflight(job, engine=eng, probe=probe)
        self._scale_for_origins(rep, cfg.origins, bool(cfg.intervals))
        return clean({"ok": True, "mode": cfg.mode, "n_series_run": len(prep.train), "horizon": prep.horizon, "seasonality": list(prep.seasonality),
                      "origins": cfg.origins, "origin_step": step if cfg.origins > 1 else None, "intervals": list(cfg.intervals),
                      "integer_conversion": prep.integer_conversion, "lag": job.lag, "missing": prep.missing_info,
                      "excluded": len(prep.excluded), "warnings": list(prep.warnings) + list(rep.warnings),
                      "memory": None if rep.memory is None else asdict(rep.memory),
                      "runtime": None if rep.runtime is None else asdict(rep.runtime),
                      "blocked": rep.blocked, "long_running": rep.long_running, "probed": bool(probe),
                      "mean_length": float(np.mean([len(s) for s in prep.train])), "params": cfg.params})

    # ============================================================================================ run jobs
    def current_job(self) -> Job | None:
        with self._lock:
            for j in reversed(self._jobs.values()):
                if j.status == "running" and j.payload.get("kind") != "features":   # feature jobs run alongside
                    return j
        return None

    # ---- the queue: one run at a time; with queue=True a request made while another run is going waits its turn
    MAX_QUEUE = 20
    BUSY_MSG = ("Another run is in progress; wait for it to finish, cancel it, or add this run to the queue "
                "(this machine runs one job at a time).")

    def queue(self) -> list[dict]:
        with self._lock:
            return [dict(j.view(), position=k + 1) for k, (j, _) in enumerate(self._queue)]

    def _register(self, job: Job) -> None:
        self._jobs[job.id] = job
        live = {j.id for j, _ in self._queue} | {j.id for j in self._jobs.values() if j.status in ("running", "queued")}
        while len(self._jobs) > 30:                      # forget the oldest finished jobs, never a waiting or running one
            old = next((k for k in self._jobs if k not in live), None)
            if old is None:
                break
            self._jobs.pop(old)

    def _launch(self, job: Job, target, args: tuple, queue: bool) -> dict:
        """Starts the job now, or (queue=True while another run is going) puts it in the queue. Call with the lock held."""
        if self.current_job() is not None or self._queue:
            if not queue:
                raise AppError(self.BUSY_MSG, 409)
            if len(self._queue) >= self.MAX_QUEUE:
                raise AppError(f"The queue is full ({self.MAX_QUEUE} jobs).", 409)
            job.status, job.stage = "queued", "waiting"
            self._register(job)
            self._queue.append((job, (target, args)))
            return dict(job.view(), position=len(self._queue))
        self._register(job)
        job.t0 = time.time()
        threading.Thread(target=self._then_next, args=(target, args), daemon=True, name=f"tsfs-{job.id}").start()
        return job.view()

    def _then_next(self, target, args: tuple) -> None:
        try:
            target(*args)
        finally:
            self._start_next()

    def _start_next(self) -> None:
        with self._lock:
            if not self._queue or self.current_job() is not None:
                return
            job, (target, args) = self._queue.pop(0)
            job.status, job.stage, job.t0 = "running", "starting", time.time()
        threading.Thread(target=self._then_next, args=(target, args), daemon=True, name=f"tsfs-{job.id}").start()

    def start_run(self, payload: dict, confirm_long: bool = False, queue: bool = False) -> dict:
        with self._lock:
            if self.current_job() is not None and not queue:
                raise AppError(self.BUSY_MSG, 409)
            cfg, entry, ds_id = self.parse_config(payload)
            self._seq += 1
            job = Job(id=f"j{int(time.time())}-{self._seq}", payload={**payload, "dataset": ds_id})
            return self._launch(job, self._run_job, (job, cfg, entry, ds_id, confirm_long), queue)

    def _run_one(self, job: Job, cfg: RunConfig, entry, ds_id: str, confirm_long: bool) -> str:
        """One run inside a job (single run or one model of a study); returns the run id. Raises on failure."""
        def progress(stage, done, total):
            job.stage, job.done, job.total = stage, int(done), int(total)

        progress("loading", 0, 1)
        ds, _ = self._load(ds_id, cfg.max_series)
        if not confirm_long:
            prep, _, _ = prepare_origins(ds, cfg, entry) if cfg.mode != "future" else (prepare_future(ds, cfg, entry), 1, None)
            pre = preflight(build_job(prep, cfg, entry), engine=get_engine(cfg.engine))
            self._scale_for_origins(pre, cfg.origins, bool(cfg.intervals))
            if pre.long_running:
                raise RunError("Long run: the estimated time exceeds 15 minutes. Read the time estimate, tick the confirmation box and start again.")
        res = run(ds, cfg, entry=entry, dataset_id=ds_id, engine=get_engine(cfg.engine), progress=progress, cancel=job.cancel)
        self._record_data_source(res.run_dir, ds_id)
        return res.run_dir.name

    def _record_data_source(self, run_dir: Path, ds_id: str) -> None:
        """A run on data fetched from an online source: manifest.json gets "data_source" (source, request URLs, UTC fetch
        time), so the run says where its data came from (reproducibility)."""
        src = self.data_source(ds_id)
        if not src:
            return
        mf = run_dir / "manifest.json"
        m = json.loads(mf.read_text(encoding="utf-8"))
        m["data_source"] = src
        m.get("outputs", {}).pop("manifest", None)
        mf.write_text(json.dumps(m, indent=2, ensure_ascii=False, default=str), encoding="utf-8")

    def _log_error(self, job: Job) -> None:
        try:
            self.runs_dir.mkdir(parents=True, exist_ok=True)
            with open(self.runs_dir / "_app_errors.log", "a", encoding="utf-8") as fh:
                fh.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} {job.id} {json.dumps(job.payload, ensure_ascii=False, default=str)}\n")
                fh.write(traceback.format_exc())
        except OSError:
            pass

    @staticmethod
    def _error_text(exc: BaseException) -> str:
        if isinstance(exc, (RunError, EngineError)):
            return str(exc)
        if isinstance(exc, MemoryError):
            return "Out of memory. Reduce the number of series (Settings > Number of series) and close other applications."
        return f"{type(exc).__name__}: {exc}"

    def _run_job(self, job: Job, cfg: RunConfig, entry, ds_id: str, confirm_long: bool) -> None:
        try:
            job.run_id = self._run_one(job, cfg, entry, ds_id, confirm_long)
            job.status = "done"
        except EngineCancelled:
            job.status = "cancelled"
        except Exception as exc:  # noqa: BLE001
            job.status, job.error = "error", self._error_text(exc)
            if not isinstance(exc, (RunError, EngineError, MemoryError)):
                self._log_error(job)
        finally:
            job.t1 = time.time()

    # ============================================================================================ studies (UI review H1)
    MAX_STUDY = 30

    def start_study(self, configs: list, confirm_long: bool = False, queue: bool = False) -> dict:
        """Several (method, engine) pairs on one dataset with the same settings, run one after another as one job (the
        same progress, cancel and one-run-at-a-time rules as a single run). Every pair is validated before anything starts."""
        if not isinstance(configs, list) or not configs:
            raise AppError("A study needs at least one model.")
        if len(configs) > self.MAX_STUDY:
            raise AppError(f"A study can hold at most {self.MAX_STUDY} models.")
        with self._lock:
            if self.current_job() is not None and not queue:
                raise AppError(self.BUSY_MSG, 409)
            parsed = [self.parse_config(c) for c in configs]
            if len({p[2] for p in parsed}) != 1:
                raise AppError("All models of a study must use the same dataset.")
            keys = [(p[0].method, p[0].engine) for p in parsed]
            if len(set(keys)) != len(keys):
                raise AppError("The same method and engine appear twice in the study.")
            if len({p[0].mode for p in parsed}) != 1:
                raise AppError("All models of a study must use the same mode (test or future).")
            ds_id = parsed[0][2]
            self._seq += 1
            items = [{"method": c.method, "engine": c.engine, "status": "waiting", "run_id": None, "error": None} for c, _, _ in parsed]
            job = Job(id=f"s{int(time.time())}-{self._seq}",
                      payload={"kind": "study", "dataset": ds_id, "items": items, "i": 0, "mode": parsed[0][0].mode,
                               "method": items[0]["method"], "engine": items[0]["engine"]})
            return self._launch(job, self._study_job, (job, parsed, confirm_long), queue)

    def _study_job(self, job: Job, parsed: list, confirm_long: bool) -> None:
        items = job.payload["items"]
        cancelled = False
        try:
            for i, (cfg, entry, ds_id) in enumerate(parsed):
                if job.cancel.is_set():
                    cancelled = True
                    break
                it = items[i]
                job.payload.update(i=i + 1, method=cfg.method, engine=cfg.engine)
                it["status"] = "running"
                job.stage, job.done, job.total = "starting", 0, 0
                try:
                    it["run_id"] = self._run_one(job, cfg, entry, ds_id, confirm_long)
                    it["status"] = "done"
                    job.run_id = it["run_id"]
                except EngineCancelled:
                    it["status"] = "cancelled"
                    cancelled = True
                    break
                except Exception as exc:  # noqa: BLE001 - one failing model does not stop the others
                    it["status"], it["error"] = "error", self._error_text(exc)
                    if not isinstance(exc, (RunError, EngineError, MemoryError)):
                        self._log_error(job)
            for it in items:
                if it["status"] == "waiting":
                    it["status"] = "skipped"
            n_done = sum(it["status"] == "done" for it in items)
            if cancelled:
                job.status = "cancelled"
            elif n_done:
                job.status = "done"
                bad = [it for it in items if it["status"] == "error"]
                if bad:
                    job.error = f"{len(bad)} of {len(items)} models failed: " + "; ".join(f"{it['method']} ({it['engine']}): {it['error']}" for it in bad)
            else:
                job.status = "error"
                job.error = "No model of the study finished. " + "; ".join(f"{it['method']} ({it['engine']}): {it['error']}" for it in items if it["error"])
        except Exception as exc:  # noqa: BLE001
            job.status, job.error = "error", self._error_text(exc)
            self._log_error(job)
        finally:
            job.t1 = time.time()

    def job(self, job_id: str) -> dict:
        with self._lock:
            j = self._jobs.get(job_id)
        if j is None:
            raise AppError("Job not found.", 404)
        return j.view()

    def cancel_job(self, job_id: str) -> dict:
        with self._lock:
            j = self._jobs.get(job_id)
        if j is None:
            raise AppError("Job not found.", 404)
        with self._lock:
            if j.status == "queued":                     # a waiting job leaves the queue at once
                self._queue = [(q, t) for q, t in self._queue if q.id != j.id]
                j.status, j.t1 = "cancelled", time.time()
                return j.view()
        if j.status == "running":
            j.cancel.set()
            j.cancelling = True
        return j.view()

    # ============================================================================================ upload
    def upload(self, filename: str, tmp_path: Path, fill_gaps: bool = False) -> dict:
        ext = Path(filename).suffix.lower()
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        stem = _safe_name(filename)
        target = self.uploads_dir / f"{stem}.tsf"
        k = 2
        while target.exists():
            target = self.uploads_dir / f"{stem}-{k}.tsf"
            k += 1
        if ext == ".tsf":
            try:
                h = read_tsf_header(tmp_path)
                ds = read_tsf(tmp_path, max_series=5)
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "errors": [f"Could not read the TSF file: {exc}"], "warnings": []}
            if not h.frequency:
                return {"ok": False, "errors": ["The header has no @frequency; Forecast Studio requires frequency information."], "warnings": []}
            os.replace(tmp_path, target)
            return {"ok": True, "id": f"{UPLOAD_PREFIX}{target.stem}", "report": "", "errors": [], "warnings": ds.consistency_warnings(),
                    "info": {"frequency": h.frequency, "horizon": h.horizon}}
        if ext in (".xlsx", ".xlsm"):
            from ..excel import excel_to_tsf
            try:
                ds, rep = excel_to_tsf(tmp_path, target, fill_gaps=fill_gaps, lang="en")
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "errors": [f"Could not convert the Excel file: {type(exc).__name__}: {exc}"], "warnings": []}
            if ds is None or rep.errors:
                return {"ok": False, "errors": rep.errors, "warnings": rep.warnings}
            return {"ok": True, "id": f"{UPLOAD_PREFIX}{target.stem}", "report": rep.text(), "errors": [], "warnings": rep.warnings,
                    "info": clean(rep.info)}
        return {"ok": False, "errors": ["Only .tsf and .xlsx files can be uploaded."], "warnings": []}

    # ---- live data from open sources (owner's decision 29 Nov 2026)
    LIVE_KEYS = ("id", "title", "urls", "fetched_utc", "params", "licence", "notes")

    def data_source(self, ds_id: str) -> dict | None:
        """The sidecar of an upload made from an online source, or None."""
        if not isinstance(ds_id, str) or not ds_id.startswith(UPLOAD_PREFIX):
            return None
        name = ds_id[len(UPLOAD_PREFIX):]
        if not re.fullmatch(r"[A-Za-z0-9_.\-]+", name or ""):
            return None
        p = self.uploads_dir / f"{name}{SOURCE_SUFFIX}"
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def upload_live(self, payload: dict) -> dict:
        """A .tsf made in the page from an online source (shared/livedata.js) goes through the normal upload path; its
        source (id, request URLs, UTC fetch time, parameters, notes) is kept next to it and later copied into every
        run's manifest.json as "data_source"."""
        import hashlib
        import tempfile
        if not isinstance(payload, dict):
            raise AppError("Invalid request.")
        text, src, name = payload.get("text"), payload.get("source"), payload.get("name") or "live_data.tsf"
        if not isinstance(text, str) or not text.strip():
            raise AppError("The data is empty.")
        raw = text.encode("utf-8")
        if len(raw) > MAX_LIVE_TSF:
            raise AppError(f"The data is too large (at most {MAX_LIVE_TSF // 1_000_000} MB).", 413)
        if not isinstance(src, dict):
            raise AppError("The data source is missing.")
        source = {k: src.get(k) for k in self.LIVE_KEYS}
        if not isinstance(source["id"], str) or not isinstance(source["urls"], list) or not source["urls"] \
                or not all(isinstance(u, str) and re.match(r"https?://", u) for u in source["urls"]):
            raise AppError("The data source must name the source and its request URL(s).")
        if len(json.dumps(source, default=str)) > 200_000:
            raise AppError("The data source description is too large.")
        source["sha256"] = hashlib.sha256(raw).hexdigest()
        stem = Path(str(name)).stem or "live_data"
        fd, tmp = tempfile.mkstemp(suffix=".tsf", prefix="tsfs_live_")
        tmp_path = Path(tmp)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(raw)
            res = self.upload(f"{stem}.tsf", tmp_path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink()
        if res.get("ok"):
            up = res["id"][len(UPLOAD_PREFIX):]
            source["file"] = f"{up}.tsf"
            (self.uploads_dir / f"{up}{SOURCE_SUFFIX}").write_text(json.dumps(source, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
            res["data_source"] = source
        return res

    @staticmethod
    def fetch_csv(url: str) -> dict:
        """Server-side fetch of a public CSV address (fallback when the browser may not read it: CORS); see netfetch.py."""
        from .netfetch import FetchError, fetch_text
        try:
            return fetch_text(url)
        except FetchError as exc:
            raise AppError(str(exc), exc.status) from None

    @staticmethod
    def template_xlsx() -> bytes:
        from ..excel import build_template
        out = build_template(None)
        return out if isinstance(out, (bytes, bytearray)) else Path(out).read_bytes()
