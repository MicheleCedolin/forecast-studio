"""One-page run report: a self-contained HTML page (no scripts, no external files) that can be printed or saved as PDF
from the browser. It holds the run's settings, data, engine and versions, the summary of every measure, warnings and
fallbacks, and charts of a few series (the first ones, plus the best and the worst by the main measure).

Everything that comes from the data or the run (series names, dataset titles, warnings) is HTML-escaped."""
from __future__ import annotations

import math
from html import escape

CSS = """
body{font:13px/1.45 "Segoe UI",system-ui,sans-serif;color:#1d232b;margin:28px auto;max-width:960px;padding:0 18px}
h1{font-size:21px;margin:0 0 2px}h2{font-size:15px;margin:22px 0 6px;border-bottom:1px solid #d5dbe1;padding-bottom:3px}
.sub{color:#5b6670;margin:0 0 14px}table{border-collapse:collapse;width:100%;margin:4px 0}
th,td{text-align:left;padding:3px 8px;border-bottom:1px solid #e6eaee;vertical-align:top}th{color:#5b6670;font-weight:600}
td.n{text-align:right;font-variant-numeric:tabular-nums}dl{display:grid;grid-template-columns:200px 1fr;gap:2px 12px;margin:0}
dt{color:#5b6670}dd{margin:0;overflow-wrap:anywhere}.warn{background:#fff6dd;border-left:3px solid #d9a400;padding:6px 10px;margin:4px 0}
.charts{display:grid;grid-template-columns:1fr 1fr;gap:14px}.chart{break-inside:avoid}.chart p{margin:2px 0;color:#5b6670;font-size:12px}
.key{font-size:12px;color:#5b6670}.key i{display:inline-block;width:14px;height:3px;vertical-align:middle;margin:0 4px 0 10px}
footer{margin-top:26px;color:#8a949d;font-size:11px}@media print{body{margin:0}h2{break-after:avoid}}
"""
INK, FC, ACT = "#1d232b", "#2c6fbb", "#c2552d"


def _num(v, digits: int = 4) -> str:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return escape(str(v)) if v is not None else "–"
    if not math.isfinite(x):
        return "–"
    if x != 0 and (abs(x) >= 1e6 or abs(x) < 1e-3):
        return f"{x:.3e}"
    return f"{x:.{digits}g}" if abs(x) >= 1 else f"{x:.{digits}f}".rstrip("0").rstrip(".")


def _chart(s: dict, w: int = 440, h: int = 150) -> str:
    """Inline SVG: history (ink), test actuals (orange), forecast (blue), interval band when present."""
    hist = [v for v in (s.get("history") or [])]
    test, fc = list(s.get("test") or []), list(s.get("forecast") or [])
    n_h, H = len(hist), len(fc)
    vals = [v for v in hist + test + fc if v is not None and math.isfinite(v)]
    band = s.get("band")
    if band:
        vals += [v for v in band["lower"] + band["upper"] if v is not None and math.isfinite(v)]
    if not vals:
        return "<p>No values to draw.</p>"
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1.0
    n = n_h + H
    X = lambda i: 6 + (w - 12) * i / max(1, n - 1)                       # noqa: E731
    Y = lambda v: h - 8 - (h - 16) * (v - lo) / span                      # noqa: E731

    def path(points):
        d, pen = [], False
        for i, v in points:
            if v is None or not math.isfinite(v):
                pen = False
                continue
            d.append(f"{'L' if pen else 'M'}{X(i):.1f} {Y(v):.1f}")
            pen = True
        return " ".join(d)

    parts = [f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="{escape(str(s.get("name")))}">',
             f'<rect x="{X(n_h - 0.5) if n_h else 0:.1f}" y="0" width="{w - (X(n_h - 0.5) if n_h else 0):.1f}" height="{h}" fill="#f2f5f8"/>']
    if band:
        up = [(n_h + k, v) for k, v in enumerate(band["upper"])]
        dn = [(n_h + k, v) for k, v in enumerate(band["lower"])][::-1]
        pts = [(i, v) for i, v in up + dn if v is not None and math.isfinite(v)]
        if pts:
            parts.append('<polygon fill="#cfe0f3" points="' + " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in pts) + '"/>')
    parts.append(f'<path d="{path(enumerate(hist))}" fill="none" stroke="{INK}" stroke-width="1.2"/>')
    if test:
        parts.append(f'<path d="{path([(n_h + k, v) for k, v in enumerate(test)])}" fill="none" stroke="{ACT}" stroke-width="1.4"/>')
    parts.append(f'<path d="{path([(n_h + k, v) for k, v in enumerate(fc)])}" fill="none" stroke="{FC}" stroke-width="1.6"/>')
    parts.append("</svg>")
    return "".join(parts)


def build(m: dict, summary: list[dict], fallbacks: list[dict], series: list[dict], main_metric: str | None) -> str:
    cfg, ds, eng = m.get("config") or {}, m.get("dataset") or {}, m.get("engine") or {}
    future = m.get("mode") == "future"
    title = f"{cfg.get('method')} on {ds.get('id')}"
    rows = [("Run", m.get("run_id")), ("Created (UTC)", m.get("created_utc")),
            ("Mode", "forecast of the future" if future else "test (the last H observations held out)"),
            ("Dataset", f"{ds.get('id')}, {ds.get('n_series_run')} of {ds.get('n_series_total')} series, frequency {ds.get('frequency')}"),
            ("Data file SHA-256", ds.get("sha256")), ("Method", f"{cfg.get('method')} ({cfg.get('task')})"),
            ("Engine", f"{eng.get('name')}: " + ", ".join(f"{k} {v}" for k, v in (eng.get("versions") or {}).items() if v)),
            ("Horizon", cfg.get("effective_horizon")), ("Seasonality", ", ".join(_num(x, 6) for x in cfg.get("effective_seasonality") or [])),
            ("Seed", cfg.get("seed")), ("Parameters", ", ".join(f"{k}={v}" for k, v in (cfg.get("params") or {}).items()) or "defaults"),
            ("Forecast origins", (m.get("split") or {}).get("origins")),
            ("Interval levels", ", ".join(str(x) for x in (m.get("split") or {}).get("interval_levels") or []) or "none"),
            ("Missing values", (m.get("missing") or {}).get("policy")),
            ("Fallbacks", f"{(m.get('fallbacks') or {}).get('count', 0)} series"),
            ("Engine time", f"{_num((eng.get('elapsed_sec') or 0), 3)} s")]
    if m.get("xreg"):
        rows.append(("External regressors", ", ".join(m["xreg"].get("names") or [])))
    if m.get("data_source"):
        rows.append(("Data source", f"{m['data_source'].get('title') or m['data_source'].get('id')}, fetched {m['data_source'].get('fetched_utc')}"))
    out = ["<!doctype html><html lang='en'><head><meta charset='utf-8'>",
           f"<title>{escape(title)} · Forecast Studio report</title><style>{CSS}</style></head><body>",
           f"<h1>{escape(title)}</h1><p class='sub'>Forecast Studio run report · {escape(str(m.get('run_id')))}</p>",
           "<h2>Run</h2><dl>" + "".join(f"<dt>{escape(k)}</dt><dd>{escape(str(v)) if v not in (None, '') else '–'}</dd>" for k, v in rows) + "</dl>"]
    if summary and not future:
        cols = [c for c in ("Metric", "Mean", "Median", "N_valid", "N_excluded") if c in summary[0]]
        out.append("<h2>Accuracy</h2><table><tr>" + "".join(f"<th>{escape(c.replace('_', ' '))}</th>" for c in cols) + "</tr>")
        for r in summary:
            out.append("<tr>" + "".join(f"<td class='{'' if c == 'Metric' else 'n'}'>{escape(str(r.get(c))) if c == 'Metric' else _num(r.get(c))}</td>"
                                        for c in cols) + "</tr>")
        out.append("</table><p class='key'>Means and medians over the series with a finite value; SMAPE is a ratio between 0 and 2.</p>")
    warns = m.get("warnings") or []
    if warns:
        out.append("<h2>Warnings</h2>" + "".join(f"<div class='warn'>{escape(str(w))}</div>" for w in warns))
    if fallbacks:
        out.append("<h2>Fallbacks</h2><table><tr><th>Series</th><th>Reason</th></tr>"
                   + "".join(f"<tr><td>{escape(str(f.get('series_name')))}</td><td>{escape(str(f.get('message'))[:300])}</td></tr>" for f in fallbacks[:15])
                   + "</table>" + (f"<p class='key'>{len(fallbacks) - 15} more in fallbacks.csv.</p>" if len(fallbacks) > 15 else ""))
    if series:
        out.append("<h2>Series</h2><p class='key'><i style='background:" + INK + "'></i>History"
                   + ("" if future else "<i style='background:" + ACT + "'></i>Actual (test)") + "<i style='background:" + FC + "'></i>Forecast"
                   + " &nbsp;·&nbsp; The shaded part is the horizon.</p><div class='charts'>")
        for s in series:
            err = s.get("errors") or {}
            label = f"{main_metric} {_num(err.get(main_metric))}" if main_metric and main_metric in err else ""
            why = s.get("why", "")
            out.append(f"<div class='chart'>{_chart(s)}<p><b>{escape(str(s.get('name')))}</b> {escape(why)} {escape(label)}</p></div>")
        out.append("</div>")
    out.append("<footer>Everything needed to repeat the run is in its manifest.json. Generated by Forecast Studio "
               f"{escape(str((m.get('software') or {}).get('tsfstudio', '')))}.</footer></body></html>")
    return "".join(out)
