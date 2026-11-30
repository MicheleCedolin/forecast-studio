"""Series features of the interface service: background job, table, PCA map, CSV."""
from __future__ import annotations

import math
import os
import threading
import time
import traceback
from pathlib import Path

import numpy as np
import pandas as pd

from ..seasonality import primary_period, seasonality_for
from .svc_common import (
    AppError, clean, _safe_name, Job,
)


class FeaturesMixin:
    """Features part of AppService (service.py); uses its caches, lock and folders."""

    # ============================================================================================ series features
    def _feat_spec(self, payload: dict) -> tuple[str, tuple[str, ...], bool]:
        from .. import features as F
        ds_id = payload.get("dataset")
        self.resolve(ds_id)
        sets = payload.get("sets") or list(F.FEATURE_SETS)
        if isinstance(sets, str):
            sets = [s for s in sets.split(",") if s]
        bad = [s for s in sets if s not in F.FEATURE_SETS]
        if bad or not sets:
            raise AppError(f"Unknown feature set: {', '.join(bad) or '(none)'}")
        sets = tuple(s for s in F.FEATURE_SETS if s in sets)          # canonical order
        return ds_id, sets, bool(payload.get("study_fft")) and "catch22" in sets

    def _feat_path(self, ds_id: str, sets: tuple[str, ...], study_fft: bool) -> Path:
        tag = "+".join(sets) + ("_studyfft" if study_fft else "")
        return self.runs_dir / "_features" / f"{_safe_name(ds_id.replace(':', '_'))}__{tag}.csv"

    def start_features(self, payload: dict) -> dict:
        ds_id, sets, study_fft = self._feat_spec(payload)
        with self._lock:
            for j in self._jobs.values():
                if j.status == "running" and j.payload.get("kind") == "features":
                    raise AppError("Features are already being computed; wait for that job to finish or cancel it.", 409)
            self._seq += 1
            job = Job(id=f"f{int(time.time())}-{self._seq}",
                      payload={"kind": "features", "dataset": ds_id, "sets": list(sets), "study_fft": study_fft})
            self._jobs[job.id] = job
        threading.Thread(target=self._features_job, args=(job, ds_id, sets, study_fft), daemon=True,
                         name=f"tsfs-{job.id}").start()
        return job.view()

    def _features_job(self, job: Job, ds_id: str, sets: tuple[str, ...], study_fft: bool) -> None:
        from .. import features as F

        def progress(stage, done, total):
            job.stage, job.done, job.total = stage, int(done), int(total)

        try:
            progress("loading", 0, 1)
            ds, _ = self._load(ds_id)
            from .. import tsfeat
            m = primary_period(seasonality_for(ds.frequency))
            starts = list(ds.attrs["start_timestamp"]) if "start_timestamp" in ds.attrs.columns else None
            df = F.compute(ds.values, m=m, sets=sets, study_fft=study_fft, names=list(ds.series_names),
                           progress=progress, cancel=job.cancel, periods=tsfeat.study_periods(ds.frequency),
                           starts=starts)
            p = self._feat_path(ds_id, sets, study_fft)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            df.to_csv(tmp, float_format="%.17g")
            os.replace(tmp, p)
            job.status = "done"
        except F.FeaturesCancelled:
            job.status = "cancelled"
        except F.FeatureError as exc:
            job.status, job.error = "error", str(exc)
        except Exception as exc:  # noqa: BLE001
            job.status, job.error = "error", f"{type(exc).__name__}: {exc}"
            try:
                self.runs_dir.mkdir(parents=True, exist_ok=True)
                with open(self.runs_dir / "_app_errors.log", "a", encoding="utf-8") as fh:
                    fh.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} {job.id} features {ds_id}\n{traceback.format_exc()}")
            except OSError:
                pass
        finally:
            job.t1 = time.time()

    def _feat_frame(self, payload: dict) -> tuple[pd.DataFrame | None, Path]:
        ds_id, sets, study_fft = self._feat_spec(payload)
        p = self._feat_path(ds_id, sets, study_fft)
        if not p.is_file():
            return None, p
        return pd.read_csv(p, index_col=0, keep_default_na=True), p

    def features(self, payload: dict, max_rows: int = 5000) -> dict:
        """The stored feature table of a dataset (computed earlier with start_features), with a per-feature summary."""
        from .. import features as F
        df, p = self._feat_frame(payload)
        if df is None:
            return {"status": "none"}
        num = df.select_dtypes(include=[np.number])
        summary = []
        for c in df.columns:
            if c in num.columns:
                v = num[c].to_numpy(float)
                f = v[np.isfinite(v)]
                summary.append({"name": c, "missing": int(v.size - f.size),
                                "mean": f.mean() if f.size else None, "sd": f.std(ddof=1) if f.size > 1 else None,
                                "min": f.min() if f.size else None, "median": np.median(f) if f.size else None,
                                "max": f.max() if f.size else None, "distinct": int(np.unique(f).size)})
            else:
                vc = df[c].value_counts(dropna=True)
                summary.append({"name": c, "missing": int(df[c].isna().sum()), "levels": {str(k): int(v) for k, v in vc.items()}})
        groups = {"basic": [c for c in F.BASIC_NAMES if c in df.columns],
                  "catch22": [c for c in F.CATCH22_NAMES if c in df.columns]}
        rest = [c for c in df.columns if c not in groups["basic"] and c not in groups["catch22"]]
        if rest:
            groups["tsfeatures"] = rest
        rows = df.head(max_rows)
        return clean({"status": "ready", "n_series": int(len(df)), "columns": list(df.columns), "groups": groups,
                      "summary": summary, "updated": p.stat().st_mtime, "truncated": len(df) > max_rows,
                      "index": [str(i) for i in rows.index],
                      "rows": [[None if (isinstance(x, float) and not math.isfinite(x)) else x for x in r]
                               for r in rows.itertuples(index=False, name=None)]})

    def _run_errors_frame(self, run_id: str) -> pd.DataFrame:
        d = self._run_dir(run_id)
        p = d / "errors_per_series.csv"
        er = pd.read_csv(p) if p.is_file() else pd.read_excel(d / "metrics.xlsx", sheet_name="Errors_Per_Series")
        er["series_name"] = er["series_name"].astype(str)
        return er.drop_duplicates("series_name").set_index("series_name")

    def _pca_color(self, df: pd.DataFrame, ds_id: str, color: str, runs: list[dict]) -> dict | None:
        names = df.index.astype(str)
        if not color:
            return None
        kind, _, rest = color.partition(":")
        if kind == "feature":
            if rest not in df.columns:
                raise AppError(f"Unknown feature: {rest}")
            col = df[rest]
            if not pd.api.types.is_numeric_dtype(col):       # object (pandas 2) or the string dtype (pandas 3)
                return {"kind": "cat", "label": rest, "values": [None if pd.isna(v) else str(v) for v in col]}
            return {"kind": "num", "label": rest, "values": col.to_numpy(float).tolist()}
        if kind == "run":
            run_id, _, metric = rest.rpartition(":")
            if run_id not in {r["run_id"] for r in runs}:
                raise AppError("That run is not on this dataset.", 404)
            er = self._run_errors_frame(run_id)
            if metric not in er.columns:
                raise AppError(f"Unknown measure: {metric}")
            v = er[metric].reindex(names).to_numpy(float)
            r = next(x for x in runs if x["run_id"] == run_id)
            return {"kind": "num", "label": f"{metric} of {r['method']} ({r['engine']})", "values": v.tolist(),
                    "matched": int(np.isfinite(v).sum())}
        if kind == "best":
            metric = rest
            seen, cols, labels = set(), [], []
            for r in runs:                                    # newest first: one run per method and engine
                key = (r["method"], r["engine"])
                if key in seen:
                    continue
                try:
                    er = self._run_errors_frame(r["run_id"])
                except (AppError, OSError, ValueError, KeyError):
                    continue
                if metric not in er.columns:
                    continue
                seen.add(key)
                cols.append(er[metric].reindex(names).to_numpy(float))
                labels.append(f"{r['method']} ({r['engine']})")
            if len(cols) < 2:
                raise AppError("Colouring by the best model needs at least two runs with this measure on this dataset.")
            M = np.column_stack(cols)
            if metric in ("ME", "PBias"):
                M = np.abs(M)
            ok = np.isfinite(M).any(axis=1)
            best = np.where(ok, np.nanargmin(np.where(np.isfinite(M), M, np.inf), axis=1), -1)
            return {"kind": "cat", "label": f"lowest {metric} among {len(labels)} models",
                    "values": [labels[b] if b >= 0 else None for b in best], "models": labels}
        raise AppError(f"Unknown colouring: {color}")

    def features_pca(self, payload: dict, color: str = "") -> dict:
        from .. import features as F
        df, _ = self._feat_frame(payload)
        if df is None:
            return {"status": "none"}
        ds_id = payload["dataset"]
        try:
            res = F.pca(df)
        except ValueError as exc:
            raise AppError(f"PCA not possible: {exc}") from None
        runs = [r for r in self.runs()["runs"] if r.get("dataset") == ds_id]
        cat_cols = [c for c in df.columns if df[c].dtype == object]
        return clean({
            "status": "ready", "names": [str(i) for i in df.index], "scores": res["scores"].round(6).tolist(),
            "explained": res["explained"].tolist(), "features": res["features"], "dropped": res["dropped"],
            "loadings": res["loadings"].tolist(),
            "options": {"categorical": cat_cols, "numeric": res["features"],
                        "runs": [{"run_id": r["run_id"], "method": r["method"], "engine": r["engine"],
                                  "created": r.get("created"), "metrics": list((r.get("summary") or {}).keys())}
                                 for r in runs]},
            "color": self._pca_color(df, ds_id, color, runs)})

    def features_file(self, payload: dict) -> tuple[bytes, str]:
        df, p = self._feat_frame(payload)
        if df is None:
            raise AppError("No features computed for this dataset yet.", 404)
        return p.read_bytes(), p.name
