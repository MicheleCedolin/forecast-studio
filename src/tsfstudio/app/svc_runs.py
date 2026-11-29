"""Past runs of the interface service: list, details, ranking, zip, errors, charts, files."""
from __future__ import annotations

import json
import math
import re
import zipfile
from io import BytesIO
from pathlib import Path

import numpy as np
import pandas as pd

from ..seasonality import timestamps
from ..tsf.reader import TSFDataset
from .svc_common import (
    FILE_NOTES, AppError, clean,
)


class RunsMixin:
    """Runs part of AppService (service.py); uses its caches, lock and folders."""

    # ============================================================================================ past runs
    def _run_dir(self, run_id: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_.\-]+", run_id or "") or run_id.startswith("."):
            raise AppError("Invalid run id.", 404)
        d = self.runs_dir / run_id
        if not (d / "manifest.json").is_file():
            raise AppError("Run not found.", 404)
        return d

    @staticmethod
    def _read_summary(d: Path) -> pd.DataFrame | None:
        p = d / "summary.csv"
        if p.is_file():
            return pd.read_csv(p)
        x = d / "metrics.xlsx"
        if x.is_file():
            try:
                return pd.read_excel(x, sheet_name="Summary")
            except Exception:  # noqa: BLE001
                return None
        return None

    def _manifest(self, d: Path) -> dict:
        return json.loads((d / "manifest.json").read_text(encoding="utf-8"))

    def runs(self) -> dict:
        out = []
        if self.runs_dir.is_dir():
            for d in self.runs_dir.iterdir():
                mf = d / "manifest.json"
                if not mf.is_file():
                    continue
                mt = mf.stat().st_mtime
                cached = self._runs_index.get(d.name)
                if cached and cached[0] == mt:
                    out.append(cached[1])
                    continue
                try:
                    m = self._manifest(d)
                    s = self._read_summary(d)
                    summ = {} if s is None else {r["Metric"]: {"mean": r["Mean"], "median": r["Median"], "n_valid": r["N_valid"]} for _, r in s.iterrows()}
                    cfg = m.get("config", {})
                    row = clean({
                        "run_id": d.name, "created": m.get("created_utc"), "dataset": m.get("dataset", {}).get("id"),
                        "engine": cfg.get("engine"), "method": cfg.get("method"), "task": cfg.get("task"),
                        "horizon": cfg.get("effective_horizon"), "n_series": m.get("dataset", {}).get("n_series_run"),
                        "fallbacks": m.get("fallbacks", {}).get("count"), "elapsed": m.get("engine", {}).get("elapsed_sec"),
                        "integer_conversion": cfg.get("effective_integer_conversion"), "max_series": cfg.get("max_series"),
                        "n_warnings": len(m.get("warnings") or []), "summary": summ, "mode": m.get("mode") or "test",
                        "origins": (m.get("split") or {}).get("origins") or 1})
                except Exception:  # noqa: BLE001
                    continue
                self._runs_index[d.name] = (mt, row)
                out.append(row)
        out.sort(key=lambda r: r.get("created") or "", reverse=True)
        rd = self.runs_dir.resolve()
        # UI review L3: the page shows the folder name; the full path only as a tooltip.
        return {"runs": out[:300], "runs_dir": str(rd), "runs_dir_name": rd.name}

    def _run_frames(self, run_id: str) -> dict:
        with self._lock:
            if run_id in self._run_cache:
                self._run_cache.move_to_end(run_id)
                return self._run_cache[run_id]
        d = self._run_dir(run_id)
        fc = pd.read_csv(d / "forecasts.csv")
        p = d / "errors_per_series.csv"
        if not (d / "test_actuals.csv").is_file():          # a forecast of the future: no actuals, no measures
            ac = fc.copy()
            ac.iloc[:, 1:] = np.nan
            er = fc[["series_name"]].copy()
        else:
            ac = pd.read_csv(d / "test_actuals.csv")
            if p.is_file():
                er = pd.read_csv(p)
            else:
                er = pd.read_excel(d / "metrics.xlsx", sheet_name="Errors_Per_Series")
        fr = {"fc": fc, "ac": ac, "er": er, "dir": d}
        with self._lock:
            self._run_cache[run_id] = fr
            while len(self._run_cache) > 2:
                self._run_cache.popitem(last=False)
        return fr

    @staticmethod
    def diagnostics(f: np.ndarray, a: np.ndarray) -> dict:
        ok = ~(np.isnan(f) | np.isnan(a))
        n_ok = int(ok.sum())
        if n_ok == 0:
            return {}
        fz = np.where(ok, f == 0, False)
        az = np.where(ok, a == 0, False)
        sum_a = float(np.where(ok, a, 0).sum())
        bias = float(np.where(ok, f - a, 0).sum()) / sum_a * 100 if sum_a > 0 else None
        series_ok = ok.any(axis=1)
        all_zero = [(f[i][ok[i]] == 0).all() for i in range(f.shape[0]) if series_ok[i]]
        return {"zero_forecast_share": float(fz.sum() / n_ok), "zero_actual_share": float(az.sum() / n_ok),
                "series_all_zero_forecast_share": float(np.mean(all_zero)) if all_zero else None,
                "bias_pct": bias, "mean_forecast": float(np.where(ok, f, 0).sum() / n_ok), "mean_actual": float(np.where(ok, a, 0).sum() / n_ok)}

    def run_detail(self, run_id: str) -> dict:
        d = self._run_dir(run_id)
        m = self._manifest(d)
        fr = self._run_frames(run_id)
        f = fr["fc"].drop(columns=["series_name"]).to_numpy(float)
        a = fr["ac"].drop(columns=["series_name"]).to_numpy(float)
        s = self._read_summary(d)
        fb_path = d / "fallbacks.csv"
        fb = pd.read_csv(fb_path) if fb_path.is_file() else pd.DataFrame()
        future = m.get("mode") == "future"
        files = [{"key": k, "name": v, "about": FILE_NOTES.get(k, "")} for k, v in (m.get("outputs") or {}).items()
                 if k != "manifest" and (d / v).is_file()]
        files.append({"key": "manifest", "name": "manifest.json", "about": FILE_NOTES["manifest"]})
        return clean({
            "run_id": run_id, "manifest": m, "future": future, "metrics_columns": [c for c in fr["er"].columns if c != "series_name"],
            "summary": [] if s is None else s.to_dict("records"), "diagnostics": {} if future else self.diagnostics(f, a),
            "n_series": int(f.shape[0]), "horizon": int(f.shape[1]),
            "fallbacks": fb.head(30).to_dict("records") if len(fb) else [], "files": files})

    # ============================================================================================ ranking (UI review H2)
    RANK_ALPHA = 0.05

    def rank(self, run_ids: list[str], metric: str = "MASE", benchmark: str | None = None) -> dict:
        """Mean ranks (per measure), Friedman p and Nemenyi critical difference (3 or more runs) or a Wilcoxon signed-rank test
        (2 runs), and relative measures against a benchmark run (geometric mean of the per-series ratios, as AvgRelMAE;
        Davydenko & Fildes 2013), wrapping tsfstudio.ranking. Only for comparable runs: the same dataset, horizon, number of
        forecast origins and series; otherwise {"comparable": False, "reason": ...}. Lower is better for every measure except
        ME and Percent bias (closest to 0) and Coverage (closest to its nominal level)."""
        from scipy import stats
        from .. import ranking as RK
        ids = list(dict.fromkeys(r for r in run_ids if r))
        if len(ids) < 2:
            raise AppError("Ranking needs at least two runs.")
        if len(ids) > 40:
            raise AppError("At most 40 runs can be ranked together.")
        info = {r["run_id"]: r for r in self.runs()["runs"]}
        rows = []
        for rid in ids:
            self._run_dir(rid)
            if rid not in info:
                raise AppError(f"Run not found: {rid}", 404)
            rows.append(info[rid])
        out = {"runs": [{"run_id": r["run_id"], "method": r["method"], "engine": r["engine"], "dataset": r["dataset"]} for r in rows],
               "alpha": self.RANK_ALPHA}

        def refuse(reason):
            return {**out, "comparable": False, "reason": reason}
        if any(r.get("mode") == "future" for r in rows):
            return refuse("A forecast of the future has no actual values, so it has no errors to rank.")
        if len({r["dataset"] for r in rows}) > 1:
            return refuse("The runs use different datasets; ranks are only meaningful on the same series.")
        if len({r["horizon"] for r in rows}) > 1:
            return refuse("The runs have different forecast horizons.")
        if len({r.get("origins") or 1 for r in rows}) > 1:
            return refuse("The runs have different numbers of forecast origins.")
        frames = {rid: self._run_errors_frame(rid) for rid in ids}
        names = [set(f.index) for f in frames.values()]
        if any(n != names[0] for n in names[1:]):
            return refuse("The runs cover different series (a series limit or excluded series differ); run them on the same series.")
        common = [c for c in frames[ids[0]].columns if all(c in f.columns for f in frames.values())]
        if not common:
            return refuse("The runs share no error measure.")
        index = sorted(names[0])

        def loss(c):                                       # series x runs, oriented so that smaller is better
            df = pd.DataFrame({rid: frames[rid][c].reindex(index).astype(float) for rid in ids})
            if c in ("ME", "PBias"):
                return df.abs()
            mm = re.fullmatch(r"Coverage(\d+)", c)
            if mm:
                return (df - int(mm.group(1)) / 100).abs()
            return df

        measures, relative = {}, {}
        k = len(ids)
        for c in common:
            e = loss(c)
            try:
                mr = RK.mean_ranks(e)
            except ValueError as exc:
                measures[c] = {"error": str(exc)}
                continue
            comp = e[np.isfinite(e.to_numpy()).all(axis=1)]
            n_blocks = int(len(comp))
            rec = {"mean_rank": {rid: float(mr[rid]) for rid in ids}, "n_blocks": n_blocks, "n_dropped": int(len(e) - n_blocks),
                   "order": list(mr.index), "p_value": None, "test": None, "cd": None, "significant": False}
            if k >= 3:
                try:
                    fr = RK.friedman(e)
                    rec.update(p_value=fr.p_value, test="friedman", cd=float(RK.nemenyi_cd(k, n_blocks, self.RANK_ALPHA)))
                except ValueError:
                    pass
                if rec["p_value"] is not None and rec["p_value"] < self.RANK_ALPHA:
                    r_sorted = sorted(rec["mean_rank"].values())
                    rec["significant"] = bool(r_sorted[1] - r_sorted[0] > rec["cd"])
            else:
                a, b = comp.iloc[:, 0].to_numpy(), comp.iloc[:, 1].to_numpy()
                if n_blocks >= 6 and np.any(a != b):
                    try:
                        rec.update(p_value=float(stats.wilcoxon(a, b).pvalue), test="wilcoxon")
                    except ValueError:
                        pass
                rec["significant"] = bool(rec["p_value"] is not None and rec["p_value"] < self.RANK_ALPHA)
            rec["leader"] = rec["order"][0]
            measures[c] = rec
        bench = benchmark if benchmark in ids else next((r["run_id"] for r in rows if r["method"] == "snaive"), None)
        if bench:
            for c in common:
                if c in ("ME", "PBias") or c.startswith("Coverage"):
                    continue
                df = pd.DataFrame({rid: frames[rid][c].reindex(index).astype(float) for rid in ids})
                try:
                    rel = RK.avg_rel_mae(df, bench)
                    relative[c] = {rid: float(rel[rid]) for rid in ids}
                except ValueError:
                    continue
        if metric not in measures:
            metric = "MASE" if "MASE" in measures else next(iter(measures))
        return clean({**out, "comparable": True, "n_series": len(index), "metric": metric, "measures": measures,
                      "benchmark": bench, "relative": relative})

    def run_zip(self, run_id: str) -> tuple[bytes, str]:
        """Every output file of a run (those listed in its manifest) in one zip, plus a README with one line per file
        (UI review M8)."""
        d = self._run_dir(run_id)
        m = self._manifest(d)
        outs = dict(m.get("outputs") or {})
        outs["manifest"] = "manifest.json"
        buf = BytesIO()
        lines = [f"Forecast Studio run {run_id}", ""]
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for key, name in outs.items():
                fp = d / name
                if not fp.is_file() or Path(name).name != name:
                    continue
                z.write(fp, f"{run_id}/{name}")
                lines.append(f"{name}: {FILE_NOTES.get(key, '')}".rstrip(": "))
            z.writestr(f"{run_id}/README.txt", "\n".join(lines) + "\n")
        return buf.getvalue(), f"{run_id}.zip"

    def run_errors(self, run_id: str, sort: str | None, desc: bool, q: str, offset: int, limit: int) -> dict:
        er = self._run_frames(run_id)["er"]
        if q:
            er = er[er["series_name"].astype(str).str.contains(q, case=False, regex=False)]
        if sort and sort in er.columns:
            er = er.sort_values(sort, ascending=not desc, na_position="last", kind="stable")
        total = len(er)
        page = er.iloc[offset: offset + max(1, min(limit, 200))]
        return clean({"total": total, "columns": list(er.columns), "rows": page.to_dict("records")})

    def run_hist(self, run_id: str, metric: str, bins: int = 28) -> dict:
        er = self._run_frames(run_id)["er"]
        if metric not in er.columns or metric == "series_name":
            raise AppError("Unknown measure.")
        v = er[metric].to_numpy(float)
        v = v[np.isfinite(v)]
        if v.size == 0:
            return {"metric": metric, "counts": [], "edges": [], "n": 0, "clipped": 0}
        lo, hi = float(v.min()), float(np.percentile(v, 98))
        if hi <= lo:
            hi = lo + (abs(lo) * 0.1 or 1.0)
        clipped = int((v > hi).sum())
        counts, edges = np.histogram(v[v <= hi], bins=max(5, min(bins, 60)), range=(lo, hi))     # above the 98th percentile not counted (reported as clipped)
        return clean({"metric": metric, "counts": counts.tolist(), "edges": edges.tolist(), "n": int(v.size), "clipped": clipped,
                      "mean": float(v.mean()), "median": float(np.median(v))})

    def run_series(self, run_id: str, name: str) -> dict:
        fr = self._run_frames(run_id)
        names = fr["fc"]["series_name"].astype(str).tolist()
        if name not in names:
            raise AppError("Series not found.", 404)
        i = names.index(name)
        m = self._manifest(fr["dir"])
        H = int(m["config"]["effective_horizon"])
        f = fr["fc"].drop(columns=["series_name"]).iloc[i].to_numpy(float)
        a = fr["ac"].drop(columns=["series_name"]).iloc[i].to_numpy(float)
        future = m.get("mode") == "future"
        hist: list = []
        hist_note = None
        dates = None
        try:
            ds_id = m["dataset"]["id"]
            ds, _ = self._load(ds_id, m["config"].get("max_series"))
            snames = ds.series_names
            if name in snames:
                j = snames.index(name)
                y = np.asarray(ds.values[j], float)
                tr = y if future else (y[:-H] if len(y) > H else y)
                k = int(min(len(tr), max(5 * H, 48), 700))
                hist = [None if not math.isfinite(x) else round(float(x), 4) for x in tr[-k:]]
                dates = self._series_dates(ds, j, len(tr) - k, k + H)
        except Exception as exc:  # noqa: BLE001
            hist_note = f"Past data could not be read ({type(exc).__name__}); showing only the {'forecast' if future else 'test and forecast'}."
        errs = fr["er"][fr["er"]["series_name"].astype(str) == name]
        band = None
        ivp = fr["dir"] / "intervals.csv"
        if ivp.is_file():                                  # the widest requested interval, as a band in the chart
            try:
                iv = pd.read_csv(ivp)
                iv = iv[iv["series_name"].astype(str) == name]
                if len(iv):
                    lo_q, hi_q = iv["quantile"].min(), iv["quantile"].max()
                    cols = [c for c in iv.columns if c.startswith("h")]
                    band = {"level": round((hi_q - lo_q) * 100),
                            "lower": iv[iv["quantile"] == lo_q][cols].iloc[0].to_numpy(float).tolist(),
                            "upper": iv[iv["quantile"] == hi_q][cols].iloc[0].to_numpy(float).tolist()}
            except (OSError, ValueError, KeyError):
                band = None
        return clean({"name": name, "index": i, "horizon": H, "history": hist, "test": [] if future else a.tolist(), "forecast": f.tolist(),
                      "band": band, "future": future, "dates": dates,
                      "errors": {} if errs.empty else {k: v for k, v in errs.iloc[0].to_dict().items() if k != "series_name"}, "note": hist_note,
                      "names_count": len(names)})

    @staticmethod
    def _series_dates(ds: TSFDataset, j: int, first: int, n: int) -> list[str] | None:
        """ISO dates of positions first .. first+n-1 of series j (0 = its first observation), from its start_timestamp and
        the frequency (UI review M1); None when the data has no timestamps."""
        attrs = ds.attrs
        if attrs is None or "start_timestamp" not in attrs.columns or not ds.frequency:
            return None
        start = attrs["start_timestamp"].iloc[j]
        if start is None or (isinstance(start, float) and math.isnan(start)):
            return None
        try:
            ts = timestamps(pd.Timestamp(start), first + n, ds.frequency)[first:]
        except (KeyError, ValueError, TypeError, OverflowError):
            return None
        fmt = "%Y-%m-%d %H:%M" if ds.frequency in ("4_seconds", "minutely", "10_minutes", "15_minutes", "half_hourly", "hourly") else "%Y-%m-%d"
        return [t.strftime(fmt) for t in ts]

    def run_report(self, run_id: str, n_first: int = 4) -> tuple[bytes, str]:
        """The one-page HTML report of a run (app/report.py): settings, accuracy, warnings, fallbacks and charts of the
        first series plus, in a test run, the best and the worst series by the main measure."""
        from . import report as R
        d = self._run_dir(run_id)
        m = self._manifest(d)
        s = self._read_summary(d)
        fb_path = d / "fallbacks.csv"
        fb = pd.read_csv(fb_path).to_dict("records") if fb_path.is_file() else []
        fr = self._run_frames(run_id)
        names = fr["fc"]["series_name"].astype(str).tolist()
        er = fr["er"]
        main = next((c for c in ("MASE", "SMAPE", "MAE") if c in er.columns), None)
        picks: list[tuple[str, str]] = [(n, "") for n in names[:n_first]]
        if main and m.get("mode") != "future":
            v = pd.to_numeric(er[main], errors="coerce")
            if v.notna().any():
                for idx, why in ((v.idxmin(), "(best)"), (v.idxmax(), "(worst)")):
                    nm = str(er["series_name"].iloc[idx])
                    picks = [(n, w) for n, w in picks if n != nm] + [(nm, why)]
        series = []
        for nm, why in picks:
            try:
                series.append({**self.run_series(run_id, nm), "why": why})
            except AppError:
                continue
        html = R.build(m, [] if s is None else clean(s.to_dict("records")), clean(fb), series, main)
        return html.encode("utf-8"), f"{run_id}__report.html"

    def run_series_names(self, run_id: str, limit: int = 5000) -> list[str]:
        return self._run_frames(run_id)["fc"]["series_name"].astype(str).tolist()[:limit]

    def run_file(self, run_id: str, key: str) -> tuple[Path, str]:
        d = self._run_dir(run_id)
        m = self._manifest(d)
        outs = dict(m.get("outputs") or {})
        outs["manifest"] = "manifest.json"
        if key not in outs:
            raise AppError("File not found.", 404)
        p = d / outs[key]
        if not p.is_file():
            raise AppError("File not found.", 404)
        return p, f"{run_id}__{p.name}"
