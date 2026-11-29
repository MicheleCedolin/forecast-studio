/* Forecast Studio shared number, date and metric formatting (both editions; UI review 28 Nov 2026, H4 and M4).

   Plain ES2017, no build step, no DOM. Load it with a classic <script src=".../shared/format.js"> in a page, or with
   importScripts(".../shared/format.js") in a Web Worker; it defines one global, `TsfFormat` (and module.exports under
   Node, for tests). The canonical copy is src/tsfstudio/app/static/shared/format.js; tools/sync_shared_ui.py rewrites
   the generated METRICS block below from tsfstudio.app.models_info.METRICS_INFO and copies this file to web/shared/
   (tests/test_app_shared_ui.py checks that both copies are identical and that the table is current). Edit the
   canonical copy only, then run `python tools/sync_shared_ui.py`.

   API (every function returns a string; null, undefined and NaN give "—"):
     TsfFormat.MINUS                     the true minus sign U+2212 used for every negative number
     TsfFormat.DASH                      "—", the placeholder for a missing value
     TsfFormat.num(v, decimals)          fixed decimals with thousands separators: num(-3.14159, 2) = "−3.14"
     TsfFormat.sig(v, digits = 4)        significant digits (readouts, axis labels): sig(0.056741) = "0.05674"
     TsfFormat.int(v)                    whole number with thousands separators
     TsfFormat.pct(share, decimals = 1)  a share 0..1 as a percentage: pct(0.117) = "11.7%"
     TsfFormat.signedPct(v, decimals=1)  a value already in percent with its sign: "+3.2%", "−3.2%"
     TsfFormat.metric(key, v)            a measure in its display form (fmtM): percent measures with "%", coverage
                                         shares as "%", scale-free measures with 3 decimals, data-unit measures with
                                         2 decimals (0 from 1000 up)
     TsfFormat.fmtM                      alias of metric (the name used in the local app)
     TsfFormat.column(values, opts)      a formatter for one table column: the decimals are chosen once from the
                                         column's typical magnitude so the numbers line up; opts.metric = key uses
                                         metric() instead; returns v => string
     TsfFormat.duration(seconds)         "< 0.1 s", "4.2 s", "42 s", "3:07"
     TsfFormat.isoDate(t)                "2026-11-28" (t: Date, milliseconds since 1970, or an ISO string)
     TsfFormat.isoDateTime(t, utc=false) "2026-11-28 07:42" (local time unless utc)
     TsfFormat.METRICS                   {key: {name, unit, kind}}; kind is "percent", "share", "ratio" or "data"
     TsfFormat.metricName(key)           display name ("nRMSE (mean)", "Percent bias"); the key when unknown
     TsfFormat.metricUnit(key)           unit text ("percent", "scale-free", "data unit", ...); "" when unknown
     TsfFormat.SIGNED                    measures where closer to 0 is better (ME, PBias); lower is better elsewhere
     TsfFormat.better(key, a, b)         true when value a is better than b for that measure
     TsfFormat.TERMS                     the canonical interface vocabulary (Measures, Excluded, Series features, ...)
*/
(function (root) {
  "use strict";

  // @generated-begin METRICS (tools/sync_shared_ui.py from tsfstudio.app.models_info.METRICS_INFO; do not edit by hand)
  const METRICS = {
    "Coverage80": {"name": "Coverage (80%)", "unit": "share", "kind": "share"},
    "Coverage95": {"name": "Coverage (95%)", "unit": "share", "kind": "share"},
    "MSIS": {"name": "MSIS", "unit": "scale-free", "kind": "ratio"},
    "WQL": {"name": "Weighted quantile loss", "unit": "ratio", "kind": "ratio"},
    "SMAPE": {"name": "SMAPE", "unit": "ratio (0–2)", "kind": "ratio"},
    "mSMAPE": {"name": "mSMAPE", "unit": "ratio", "kind": "ratio"},
    "MASE": {"name": "MASE", "unit": "scale-free", "kind": "ratio"},
    "MAE": {"name": "MAE", "unit": "data unit", "kind": "data"},
    "RMSE": {"name": "RMSE", "unit": "data unit", "kind": "data"},
    "WAPE": {"name": "WAPE", "unit": "percent", "kind": "percent"},
    "nRMSE_Mean": {"name": "nRMSE (mean)", "unit": "ratio", "kind": "ratio"},
    "nRMSE_Range": {"name": "nRMSE (range)", "unit": "ratio", "kind": "ratio"},
    "RMSSE": {"name": "RMSSE", "unit": "scale-free", "kind": "ratio"},
    "MSE": {"name": "MSE", "unit": "data unit²", "kind": "data"},
    "MAPE": {"name": "MAPE", "unit": "percent", "kind": "percent"},
    "MAAPE": {"name": "MAAPE", "unit": "radians (0–π/2)", "kind": "ratio"},
    "MedAE": {"name": "MedAE", "unit": "data unit", "kind": "data"},
    "RMSLE": {"name": "RMSLE", "unit": "log ratio", "kind": "ratio"},
    "ME": {"name": "ME (bias)", "unit": "data unit", "kind": "data"},
    "PBias": {"name": "Percent bias", "unit": "percent", "kind": "percent"},
  };
  // @generated-end METRICS

  const MINUS = "−", DASH = "—";
  const missing = v => v == null || (typeof v === "number" && Number.isNaN(v)) || v === "";
  const cache = {};
  const nf = (min, max) => {
    const k = min + ":" + max;
    return cache[k] || (cache[k] = new Intl.NumberFormat("en-US", { minimumFractionDigits: min, maximumFractionDigits: max }));
  };
  const nfSig = {};
  const minus = s => s.replace(/^-/, MINUS);

  function num(v, decimals) {
    if (missing(v)) return DASH;
    const d = decimals == null ? 2 : decimals;
    const s = nf(d, d).format(+v);
    return /^-0(\.0*)?$/.test(s) ? s.slice(1) : minus(s);        // no "−0.00"
  }
  function sig(v, digits) {
    if (missing(v)) return DASH;
    const k = digits || 4;
    const f = nfSig[k] || (nfSig[k] = new Intl.NumberFormat("en-US", { maximumSignificantDigits: k }));
    return minus(f.format(+v));
  }
  const int = v => (missing(v) ? DASH : minus(nf(0, 0).format(Math.round(+v))));
  const pct = (share, decimals) => (missing(share) ? DASH : num(share * 100, decimals == null ? 1 : decimals) + "%");
  function signedPct(v, decimals) {
    if (missing(v)) return DASH;
    const s = num(v, decimals == null ? 1 : decimals);
    return (v > 0 && s !== num(0, decimals == null ? 1 : decimals) ? "+" : "") + s + "%";
  }

  function metricKind(key) {
    const m = METRICS[key];
    if (m) return m.kind;
    if (/^Coverage\d+$/.test(key)) return "share";
    return "data";
  }
  function metric(key, v) {
    if (missing(v)) return DASH;
    switch (metricKind(key)) {
      case "share": return num(v * 100, 1) + "%";
      case "percent": return num(v, 1) + "%";
      case "ratio": return num(v, 3);
      default: return Math.abs(v) >= 1000 ? num(v, 0) : num(v, 2);
    }
  }
  function column(values, opts) {
    const o = opts || {};
    if (o.metric) return v => metric(o.metric, v);
    const a = (values || []).filter(v => typeof v === "number" && Number.isFinite(v)).map(Math.abs).filter(v => v > 0).sort((x, y) => x - y);
    if (!a.length) return v => (typeof v === "number" ? num(v, 0) : (missing(v) ? DASH : String(v)));
    const typical = a[Math.floor(a.length / 2)];
    const ints = (values || []).every(v => !(typeof v === "number") || !Number.isFinite(v) || Number.isInteger(v));
    const d = ints ? 0 : Math.max(0, Math.min(o.maxDecimals == null ? 4 : o.maxDecimals, 3 - Math.floor(Math.log10(typical))));
    return v => (typeof v === "number" ? num(v, d) : (missing(v) ? DASH : String(v)));
  }
  function duration(s) {
    if (missing(s)) return DASH;
    if (s < 0.05) return "< 0.1 s";
    if (s < 10) return num(s, 1) + " s";
    if (s < 60) return Math.round(s) + " s";
    const t = Math.round(s);
    return Math.floor(t / 60) + ":" + String(t % 60).padStart(2, "0");
  }
  const pad = n => String(n).padStart(2, "0");
  function toDate(t) {
    if (t == null || t === "") return null;
    const d = t instanceof Date ? t : new Date(typeof t === "number" ? t : String(t));
    return Number.isNaN(d.getTime()) ? null : d;
  }
  function isoDate(t, utc) {
    const d = toDate(t); if (!d) return DASH;
    return utc ? `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}` : `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  }
  function isoDateTime(t, utc) {
    const d = toDate(t); if (!d) return DASH;
    return isoDate(d, utc) + " " + (utc ? `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}` : `${pad(d.getHours())}:${pad(d.getMinutes())}`);
  }
  const metricName = k => (METRICS[k] ? METRICS[k].name : (/^Coverage(\d+)$/.test(k) ? `Coverage (${k.slice(8)}%)` : k));
  const metricUnit = k => (METRICS[k] ? METRICS[k].unit : (/^Coverage\d+$/.test(k) ? "share" : ""));
  const SIGNED = ["ME", "PBias"];
  function better(key, a, b) {
    if (missing(a)) return false;
    if (missing(b)) return true;
    return SIGNED.includes(key) ? Math.abs(a) < Math.abs(b) : a < b;
  }
  // The canonical vocabulary of the interface (the local app's terms; the browser edition adopts them).
  const TERMS = {
    measures: "Measures", measure: "Measure", excluded: "Excluded", seriesFeatures: "Series features", validSeries: "Valid series",
    series: "Series", horizon: "Forecast horizon", results: "Results", pastRuns: "Past runs", mean: "Mean", median: "Median",
    unit: "Unit", fallback: "Fallback forecasts", testMethod: "Test a method", forecastFuture: "Forecast the future",
  };

  const api = { MINUS, DASH, num, sig, int, pct, signedPct, metric, fmtM: metric, metricKind, column, duration, isoDate, isoDateTime,
    METRICS, metricName, metricUnit, SIGNED, better, TERMS };
  root.TsfFormat = api;
  if (typeof module === "object" && module.exports) module.exports = api;
})(typeof self !== "undefined" ? self : typeof globalThis !== "undefined" ? globalThis : this);
