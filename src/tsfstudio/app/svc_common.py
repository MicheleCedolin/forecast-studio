"""Constants, errors, JSON cleaning and the job record shared by the service modules."""
from __future__ import annotations

import math
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np


PREVIEW_SERIES = 200            # number of leading series read for the data preview/profile
SPARK_SERIES = 6                # number of sparklines
CACHE_MAX_BYTES = 40_000_000    # larger files are not cached in memory (8 GB machines)
STATS_MAX_BYTES = 60_000_000    # without an index, the full summary is computed only for files smaller than this
MAX_UPLOAD = 400_000_000
UPLOAD_PREFIX = "upload:"
QUICK_COUNT_BYTES = 30_000_000   # the data list counts the series of files up to this size (UI review L9)
MAX_LIVE_TSF = 60_000_000        # a .tsf made from an online source (POST /api/upload_live)
# App settings, kept in <runs folder>/_settings.json so they follow the runs folder (owner's decision 29 Nov 2026: one model,
# one run by default; the multi-model comparison is an add-on the user turns on).
SETTINGS_FILE = "_settings.json"
DEFAULT_SETTINGS = {"comparison_addon": False}
SOURCE_SUFFIX = ".source.json"   # sidecar of an upload fetched from an online source: where it came from and when
# One line per output file, shown next to the download links and written to the zip's README (UI review M8 / 22 Nov L11).
FILE_NOTES = {
    "forecasts_csv": "Point forecasts: one row per series, columns h1 … hH.",
    "forecasts_xlsx": "The same point forecasts as an Excel sheet.",
    "test_actuals_csv": "The held-out actual values (the last H observations of every series) the forecasts are scored against.",
    "metrics_xlsx": "Excel workbook with the summary, the errors per series and the run information.",
    "fallbacks_csv": "Series that received the seasonal-naive fallback forecast instead of the method, and why.",
    "summary_csv": "Mean, median, valid and excluded series for every measure (the Summary table).",
    "errors_per_series_csv": "Every measure for every series (the Errors by series table).",
    "intervals_csv": "Prediction-interval bounds: one block of series rows per quantile.",
    "forecast_table_csv": "Long table of the forecast: one row per series and step, with the date and the interval bounds.",
    "wrmsse_csv": "WRMSSE per level of the M5 hierarchy.",
    "forecasts_by_origin_csv": "Rolling origin: the forecasts of every origin (origin 1 = oldest).",
    "test_actuals_by_origin_csv": "Rolling origin: the actual values of every origin.",
    "errors_by_origin_csv": "Rolling origin: every measure per series and origin.",
    "summary_by_origin_csv": "Rolling origin: the summary table of every origin.",
    "manifest": "Everything needed to reproduce the run: settings, data file SHA-256, seed, engine and package versions, warnings.",
}


# Owner's decision (29 Nov 2026): the standalone Windows package ships the C++ engine only. In a frozen build (or with
# TSFSTUDIO_CPP_ONLY=1, which makes a source installation behave like the package) the Python engine is reported as not part
# of this installation, so the Model step offers the C++ engine (and R, if this computer has it) and nothing that cannot work.
CPP_ONLY_NOTE = ("Not part of the Windows package, which contains the C++ engine only. The Python engine (statsforecast, "
                 "CatBoost, LightGBM, deep learning) works from a source installation: see the README.")


class AppError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def clean(obj):
    """For JSON: NaN/Inf -> None, numpy -> python."""
    if isinstance(obj, dict):
        return {str(k): clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [clean(v) for v in obj]
    if isinstance(obj, (np.floating, float)):
        v = float(obj)
        return v if math.isfinite(v) else None
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, Path):
        return str(obj)
    return obj


def _safe_name(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_.\-]", "_", Path(name).stem)
    return s.strip("._") or "veri"


# ----------------------------------------------------------------------------------------------------
@dataclass
class Job:
    id: str
    payload: dict
    status: str = "running"          # running | done | error | cancelled
    stage: str = "starting"
    done: int = 0
    total: int = 0
    t0: float = field(default_factory=time.time)
    t1: float | None = None
    error: str | None = None
    run_id: str | None = None
    cancel: threading.Event = field(default_factory=threading.Event)
    cancelling: bool = False

    def view(self) -> dict:
        end = self.t1 if self.t1 else time.time()
        out = {"id": self.id, "status": self.status, "stage": self.stage, "done": self.done, "total": self.total,
               "elapsed": end - self.t0, "error": self.error, "run_id": self.run_id, "cancelling": self.cancelling,
               "method": self.payload.get("method"), "engine": self.payload.get("engine"), "dataset": self.payload.get("dataset"),
               "kind": self.payload.get("kind", "run"), "mode": self.payload.get("mode") or "test"}
        if self.payload.get("kind") == "study":          # UI review H1: "model i of n" and each model's outcome
            items = [dict(it) for it in self.payload["items"]]
            out["study"] = {"i": self.payload.get("i", 0), "n": len(items), "items": items,
                            "run_ids": [it["run_id"] for it in items if it.get("run_id")]}
        return out
