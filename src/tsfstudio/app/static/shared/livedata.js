/* Forecast Studio live data from open sources (both editions; owner's decision of 29 Nov 2026).

   Plain ES2017, no build step, no framework. The data part (sources, request URLs, fetching, parsing, .tsf writing) uses
   no DOM and runs in a page, in a Web Worker (importScripts) and under Node (module.exports, for the tests). The picker
   part (LiveData.picker) needs a DOM and is used by the pages only. The canonical copy is
   src/tsfstudio/app/static/shared/livedata.js; tools/sync_shared_ui.py copies it to web/shared/ (tests/test_app_shared_ui.py
   checks that both copies are identical). Edit the canonical copy only, then run `python tools/sync_shared_ui.py`.

   Sources (all answer browsers with Access-Control-Allow-Origin: *; checked 29 Nov 2026):
     fx         ECB euro reference rates through Frankfurter   https://api.frankfurter.dev/v1/<start>..<end>?base=..&symbols=..
     crypto     CoinGecko public API, daily prices              https://api.coingecko.com/api/v3/coins/<id>/market_chart?...
                (free tier: at most the last 365 days; more is refused with HTTP 401, too many requests give HTTP 429)
     worldbank  World Bank indicators (annual, paginated)       https://api.worldbank.org/v2/country/<ISO3;..>/indicator/<id>?format=json
     eurostat   Eurostat dissemination API, JSON-stat 2.0       https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/<code>?...
     csv        any CSV address; in a browser only when its server allows CORS (the desktop app then fetches it itself)

   API (data part):
     LiveData.SOURCES                          [{id, title, short, licence, home}]
     LiveData.HORIZON                          default @horizon per frequency: daily 30, weekly 13, monthly 18, quarterly 8, yearly 6
     LiveData.requestUrls(source, params)      the request URL(s) for those parameters (World Bank: the first page)
     LiveData.fetchData(source, params, opts)  -> Promise<Result>; opts: { fetch, fetchText(url) -> Promise<string>, now: Date }
     LiveData.parse.fx(json, params)           -> {series, frequency, notes}     (the parsers, exported for the tests)
     LiveData.parse.crypto(json, params)       -> {series, frequency, notes}
     LiveData.parse.worldbank(pages, params)   -> {series, frequency, notes}     pages: the JSON of every page
     LiveData.parse.eurostat(json, params)     -> {series, frequency, notes}
     LiveData.parse.csv(text, params)          -> {series, frequency, notes}     params: {dateColumn, valueColumns, frequency}
     LiveData.csvColumns(text)                 -> {columns, dateColumn, valueColumns, rows}: the header and a first guess
     LiveData.toTsf(result)                    -> {name, text}: a valid .tsf with a comment header recording the source
     LiveData.Error                            errors carry .kind: offline | rate_limit | range | http | cors | parse | input
   Result = { source: {id, title, urls, fetched_utc, params, licence, notes}, series: [{name, start, values}],
              frequency, horizon, name, tsf: {name, text} }      start: "YYYY-MM-DD" (UTC); values: numbers, NaN = missing

   Gaps and frequencies (documented choice):
     fx         The ECB publishes no rate on weekends and TARGET holidays. The series is made calendar-daily (frequency daily,
                seasonality 7, horizon 30 days) and a day without a rate carries the last published rate forward, as the ECB
                reference rate stays in force until the next one; how many days were filled is recorded in the .tsf
                header and in source.json. Dates of forecasts are therefore true calendar dates.
     crypto     daily points at 00:00 UTC; the extra "now" point CoinGecko appends is dropped, missing days are missing values.
     worldbank  yearly; leading and trailing empty years are dropped, empty years inside a series are missing values (?).
     eurostat   monthly (YYYY-MM), quarterly (YYYY-Qn), yearly (YYYY), weekly (YYYY-Wnn) or daily; absent cells are missing.
     csv        frequency from the dates (or chosen); dates absent inside a series are missing values, nothing is invented.
*/
(function (root) {
  "use strict";

  class LiveDataError extends Error {
    constructor(message, kind, status) { super(message); this.kind = kind || "parse"; this.status = status || null; }
  }

  const DAY = 86400000;
  const HORIZON = { daily: 30, weekly: 13, monthly: 18, quarterly: 8, yearly: 6 };
  const STEP_MONTHS = { monthly: 1, quarterly: 3, yearly: 12 };
  const STEP_SECONDS = { hourly: 3600, half_hourly: 1800, "15_minutes": 900, "10_minutes": 600, minutely: 60, daily: 86400, weekly: 604800 };
  const FREQUENCIES = ["minutely", "10_minutes", "15_minutes", "half_hourly", "hourly", "daily", "weekly", "monthly", "quarterly", "yearly"];
  const MAX_SERIES = 500;
  const CG_MAX_DAYS = 365;      // CoinGecko public API: "limited to querying historical data within the past 365 days"

  const SOURCES = [
    { id: "fx", title: "Exchange rates (ECB, via Frankfurter)", short: "ECB exchange rates", home: "https://frankfurter.dev",
      licence: "Euro foreign exchange reference rates of the European Central Bank, served by Frankfurter (frankfurter.dev)." },
    { id: "crypto", title: "Crypto prices (CoinGecko)", short: "CoinGecko", home: "https://www.coingecko.com",
      licence: "Data provided by CoinGecko (public API, free tier: the last 365 days)." },
    { id: "worldbank", title: "World Bank indicators", short: "World Bank", home: "https://data.worldbank.org",
      licence: "World Bank Open Data, CC BY 4.0." },
    { id: "eurostat", title: "Eurostat", short: "Eurostat", home: "https://ec.europa.eu/eurostat",
      licence: "Eurostat, European Union; reuse authorised with acknowledgement of the source." },
    { id: "csv", title: "CSV file from a web address", short: "CSV address", home: "", licence: "As stated by the publisher of the file." },
  ];
  const sourceInfo = (id) => SOURCES.find((s) => s.id === id);

  // ---- curated choices (small on purpose: the app is not an API explorer)
  const CURRENCIES = ["EUR", "USD", "GBP", "JPY", "CHF", "CNY", "TRY", "SEK", "NOK", "DKK", "PLN", "CZK", "HUF", "AUD", "CAD", "INR", "KRW", "BRL", "MXN", "ZAR"];
  const COINS = [["bitcoin", "Bitcoin"], ["ethereum", "Ethereum"], ["solana", "Solana"], ["ripple", "XRP"], ["binancecoin", "BNB"],
                 ["cardano", "Cardano"], ["dogecoin", "Dogecoin"], ["litecoin", "Litecoin"]];
  const WB_INDICATORS = [["NY.GDP.MKTP.KD.ZG", "GDP growth (annual %)"], ["NY.GDP.MKTP.CD", "GDP (current US$)"],
                         ["FP.CPI.TOTL.ZG", "Inflation, consumer prices (annual %)"], ["SL.UEM.TOTL.ZS", "Unemployment (% of labour force, ILO estimate)"],
                         ["SP.POP.TOTL", "Population, total"]];
  const ES_DATASETS = [
    { id: "hicp", code: "prc_hicp_minr", label: "HICP inflation, annual rate of change (%), monthly", frequency: "monthly", filters: { coicop18: "TOTAL", unit: "RCH_A" } },
    { id: "unemp", code: "une_rt_m", label: "Unemployment rate (% of labour force, seasonally adjusted), monthly", frequency: "monthly", filters: { s_adj: "SA", age: "TOTAL", sex: "T", unit: "PC_ACT" } },
    { id: "indprod", code: "sts_inpr_m", label: "Industrial production index (2021 = 100, calendar and seasonally adjusted), monthly", frequency: "monthly", filters: { nace_r2: "B-D", s_adj: "SCA", unit: "I21" } },
    { id: "gdp", code: "namq_10_gdp", label: "GDP growth on the previous quarter (%, chain-linked volumes), quarterly", frequency: "quarterly", filters: { na_item: "B1GQ", s_adj: "SCA", unit: "CLV_PCH_PRE" } },
  ];
  const ES_GEOS = [["EU27_2020", "EU (27)"], ["EA21", "Euro area (21)"], ["DE", "Germany"], ["FR", "France"], ["IT", "Italy"], ["ES", "Spain"],
                   ["NL", "Netherlands"], ["PL", "Poland"], ["TR", "Türkiye"]];

  // ------------------------------------------------------------------------------------------------ small helpers
  const pad = (n, w) => String(n).padStart(w || 2, "0");
  const isoDay = (ms) => { const d = new Date(ms); return d.getUTCFullYear() + "-" + pad(d.getUTCMonth() + 1) + "-" + pad(d.getUTCDate()); };
  const dayMs = (s) => { const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(s)); return m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) : NaN; };
  const ascii = (s) => String(s).normalize("NFKD").replace(/[̀-ͯ]/g, "").replace(/ı/g, "i").replace(/İ/g, "I");
  function safeName(s, fallback) {
    const n = ascii(s).trim().replace(/\s+/g, "_").replace(/[^A-Za-z0-9_.\-]/g, "_").replace(/_+/g, "_").replace(/^_|_$/g, "");
    return n || fallback || "series";
  }
  function uniqueNames(series) {
    const seen = new Map();
    for (const s of series) {
      let n = safeName(s.name, "series"), k = seen.get(n) || 0;
      seen.set(n, k + 1);
      if (k) n = n + "_" + (k + 1);
      s.name = n;
    }
    return series;
  }
  function trimNaN(values) {
    let a = 0, b = values.length;
    while (a < b && !Number.isFinite(values[a])) a++;
    while (b > a && !Number.isFinite(values[b - 1])) b--;
    return { a, b };
  }
  function advance(ms, k, frequency) {
    if (frequency in STEP_MONTHS) {
      const d = new Date(ms), m = d.getUTCFullYear() * 12 + d.getUTCMonth() + k * STEP_MONTHS[frequency];
      return Date.UTC(Math.floor(m / 12), ((m % 12) + 12) % 12, 1);
    }
    return ms + k * STEP_SECONDS[frequency] * 1000;
  }
  // series on a regular grid from (time ms, value) points -> {startMs, values} ; values NaN where a period has no point
  function onGrid(points, frequency, label) {
    if (!points.length) return null;
    points.sort((x, y) => x[0] - y[0]);
    const idx = [];
    const t0 = points[0][0];
    let base;
    if (frequency in STEP_MONTHS) {
      const st = STEP_MONTHS[frequency], mi = (ms) => { const d = new Date(ms); return Math.floor((d.getUTCFullYear() * 12 + d.getUTCMonth()) / st); };
      base = mi(t0);
      for (const p of points) idx.push(mi(p[0]) - base);
      const m0 = base * st;
      base = Date.UTC(Math.floor(m0 / 12), m0 % 12, 1);
    } else {
      const step = STEP_SECONDS[frequency] * 1000;
      const norm = (ms) => (step >= DAY ? Math.floor(ms / DAY) * DAY : ms);
      base = norm(t0);
      for (const p of points) {
        const k = (norm(p[0]) - base) / step;
        if (Math.abs(k - Math.round(k)) > 1e-6)
          throw new LiveDataError((label ? label + ": " : "") + "the dates do not follow a " + frequency.replace("_", " ") + " rhythm (" +
            isoDay(p[0]) + "). Choose another frequency.", "parse");
        idx.push(Math.round(k));
      }
    }
    const len = idx[idx.length - 1] + 1;
    if (len > 2e6 || len > 200 * points.length + 1000)
      throw new LiveDataError((label ? label + ": " : "") + "the dates span " + len + " periods for " + points.length + " values; the frequency is probably wrong.", "parse");
    const values = new Array(len).fill(NaN), seen = new Uint8Array(len);
    points.forEach((p, i) => {
      if (seen[idx[i]]) throw new LiveDataError((label ? label + ": " : "") + "two values fall in the same period (" + isoDay(p[0]) + "). Choose a finer frequency.", "parse");
      seen[idx[i]] = 1;
      values[idx[i]] = p[1];
    });
    return { startMs: base, values };
  }
  function finish(list, frequency) {        // trim, drop empty, name, cap -> [{name, start, values}]
    const out = [];
    let dropped = 0;
    for (const s of list) {
      if (!s || !s.values) { dropped++; continue; }
      const { a, b } = trimNaN(s.values);
      if (b <= a) { dropped++; continue; }
      out.push({ name: s.name, start: isoDay(advance(s.startMs, a, frequency)), values: s.values.slice(a, b) });
    }
    if (out.length > MAX_SERIES) throw new LiveDataError("The answer holds " + out.length + " series; at most " + MAX_SERIES + " are taken. Narrow the request.", "input");
    return { series: uniqueNames(out), dropped };
  }

  // ------------------------------------------------------------------------------------------------ request URLs
  const FX_BASE = "https://api.frankfurter.dev/v1/";
  const CG_BASE = "https://api.coingecko.com/api/v3/coins/";
  const WB_BASE = "https://api.worldbank.org/v2/country/";
  const ES_BASE = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/";
  const WB_PAGE = 1000;
  const enc = encodeURIComponent;
  const codeList = (v) => (Array.isArray(v) ? v : String(v || "").split(/[\s,;]+/)).map((x) => String(x).trim()).filter(Boolean);

  function checkDate(s, what) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(String(s || "")) || Number.isNaN(dayMs(s))) throw new LiveDataError(what + " must be a date (YYYY-MM-DD).", "input");
    return s;
  }
  function fxParams(p) {
    const base = String(p.base || "EUR").toUpperCase();
    const symbols = codeList(p.symbols).map((x) => x.toUpperCase()).filter((x) => x !== base);
    if (!/^[A-Z]{3}$/.test(base)) throw new LiveDataError("The base currency must be a three-letter code.", "input");
    if (!symbols.length) throw new LiveDataError("Choose at least one currency other than the base currency.", "input");
    if (symbols.length > 8) throw new LiveDataError("Choose at most 8 currencies.", "input");
    for (const s of symbols) if (!/^[A-Z]{3}$/.test(s)) throw new LiveDataError("'" + s + "' is not a currency code.", "input");
    const start = checkDate(p.start, "The first date"), end = checkDate(p.end, "The last date");
    if (dayMs(end) <= dayMs(start)) throw new LiveDataError("The last date must come after the first date.", "input");
    return { base, symbols, start, end };
  }
  function cryptoParams(p) {
    const coins = codeList(p.coins || p.coin).map((x) => x.toLowerCase());
    if (!coins.length) throw new LiveDataError("Choose a coin.", "input");
    if (coins.length > 3) throw new LiveDataError("Choose at most 3 coins (the free API allows only a few requests a minute).", "input");
    for (const c of coins) if (!/^[a-z0-9-]{2,60}$/.test(c)) throw new LiveDataError("'" + c + "' is not a CoinGecko coin id.", "input");
    const days = Math.round(Number(p.days || 365));
    if (!(days >= 2)) throw new LiveDataError("Days must be a number of 2 or more.", "input");
    return { coins, vs: String(p.vs || "usd").toLowerCase().replace(/[^a-z]/g, "") || "usd", days: Math.min(days, CG_MAX_DAYS), capped: days > CG_MAX_DAYS };
  }
  function wbParams(p) {
    const countries = codeList(p.countries).map((x) => x.toUpperCase());
    if (!countries.length) throw new LiveDataError("Enter at least one country code (ISO3, e.g. USA, DEU) or ALL.", "input");
    if (countries.length > 30) throw new LiveDataError("Enter at most 30 country codes (or ALL).", "input");
    for (const c of countries) if (!/^[A-Z0-9]{2,3}$/.test(c) && c !== "ALL") throw new LiveDataError("'" + c + "' is not a country code (ISO3, e.g. DEU).", "input");
    const indicator = String(p.indicator || "").trim();
    if (!/^[A-Za-z0-9._]{3,60}$/.test(indicator)) throw new LiveDataError("Enter an indicator id such as NY.GDP.MKTP.KD.ZG.", "input");
    const y0 = Math.round(Number(p.from || 1960)), y1 = Math.round(Number(p.to || new Date().getUTCFullYear()));
    if (!(y0 >= 1900 && y1 >= y0 && y1 <= 2100)) throw new LiveDataError("Check the years (first year ≤ last year).", "input");
    return { countries: countries.includes("ALL") ? ["all"] : countries, indicator, from: y0, to: y1 };
  }
  function esParams(p) {
    const preset = ES_DATASETS.find((d) => d.id === p.dataset);
    const code = preset ? preset.code : String(p.code || "").trim();
    if (!/^[A-Za-z0-9_$]{3,40}$/.test(code)) throw new LiveDataError("Enter a Eurostat dataset code such as une_rt_m.", "input");
    const filters = Object.assign({}, preset ? preset.filters : {});
    if (!preset && p.filters) {
      for (const part of String(p.filters).split(/[&\s]+/).filter(Boolean)) {
        const m = /^([A-Za-z0-9_]+)=([A-Za-z0-9_.\-]+)$/.exec(part);
        if (!m) throw new LiveDataError("Filters are written as dimension=code, separated by &, e.g. unit=PC_ACT&sex=T.", "input");
        filters[m[1]] = filters[m[1]] ? [].concat(filters[m[1]], m[2]) : m[2];
      }
    }
    const geos = codeList(p.geos).map((x) => x.toUpperCase());
    for (const g of geos) if (!/^[A-Z0-9_]{2,12}$/.test(g)) throw new LiveDataError("'" + g + "' is not a Eurostat area code.", "input");
    const since = p.since ? Math.round(Number(p.since)) : null;
    if (since != null && !(since >= 1900 && since <= 2100)) throw new LiveDataError("The first year must be a year.", "input");
    return { dataset: preset ? preset.id : "other", code, filters, geos, since, label: preset ? preset.label : code };
  }
  function csvParams(p) {
    const url = String(p.url || "").trim();
    if (!/^https?:\/\/[^\s/]+/i.test(url)) throw new LiveDataError("Enter a web address that starts with http:// or https://.", "input");
    return { url, dateColumn: p.dateColumn, valueColumns: p.valueColumns ? [].concat(p.valueColumns) : null, frequency: p.frequency || "" };
  }
  const PARAMS = { fx: fxParams, crypto: cryptoParams, worldbank: wbParams, eurostat: esParams, csv: csvParams };

  function urlsFor(source, q) {
    if (source === "fx") return [FX_BASE + q.start + ".." + q.end + "?base=" + q.base + "&symbols=" + q.symbols.join(",")];
    if (source === "crypto") return q.coins.map((c) => CG_BASE + enc(c) + "/market_chart?vs_currency=" + q.vs + "&days=" + q.days + "&interval=daily");
    if (source === "worldbank") return [wbUrl(q, 1)];
    if (source === "eurostat") {
      const parts = [];
      for (const [k, v] of Object.entries(q.filters)) for (const x of [].concat(v)) parts.push(enc(k) + "=" + enc(x));
      for (const g of q.geos) parts.push("geo=" + enc(g));
      if (q.since) parts.push("sinceTimePeriod=" + q.since);
      parts.push("format=JSON", "lang=EN");
      return [ES_BASE + enc(q.code) + "?" + parts.join("&")];
    }
    if (source === "csv") return [q.url];
    throw new LiveDataError("Unknown source '" + source + "'.", "input");
  }
  function wbUrl(q, page) {
    return WB_BASE + q.countries.map(enc).join(";") + "/indicator/" + enc(q.indicator) + "?format=json&per_page=" + WB_PAGE +
      "&date=" + q.from + ":" + q.to + "&page=" + page;
  }
  function requestUrls(source, params) {
    const f = PARAMS[source];
    if (!f) throw new LiveDataError("Unknown source '" + source + "'.", "input");
    return urlsFor(source, f(params || {}));
  }

  // ------------------------------------------------------------------------------------------------ parsers
  function parseFx(json, q) {
    if (!json || typeof json.rates !== "object") throw new LiveDataError("Frankfurter sent no rates" + (json && json.message ? " (" + json.message + ")" : "") + ".", "parse");
    const days = Object.keys(json.rates).filter((d) => !Number.isNaN(dayMs(d))).sort();
    if (!days.length) throw new LiveDataError("Frankfurter has no rates for these dates.", "parse");
    const symbols = q && q.symbols ? q.symbols : [...new Set(days.flatMap((d) => Object.keys(json.rates[d])))].sort();
    const base = (json.base || (q && q.base) || "EUR").toUpperCase();
    const first = dayMs(days[0]), last = dayMs(days[days.length - 1]), len = Math.round((last - first) / DAY) + 1;
    const list = [];
    let filledMax = 0;
    for (const sym of symbols) {
      const values = new Array(len).fill(NaN);
      for (const d of days) { const v = json.rates[d][sym]; if (typeof v === "number" && Number.isFinite(v)) values[Math.round((dayMs(d) - first) / DAY)] = v; }
      let filled = 0;      // a day without a rate keeps the last published rate (weekends, TARGET holidays)
      for (let i = 1; i < len; i++) if (!Number.isFinite(values[i]) && Number.isFinite(values[i - 1])) { values[i] = values[i - 1]; filled++; }
      filledMax = Math.max(filledMax, filled);
      list.push({ name: base + "_" + sym, startMs: first, values });
    }
    const { series, dropped } = finish(list, "daily");
    const notes = ["ECB reference rates, 1 " + base + " in each currency; " + days.length + " publication days from " + days[0] + " to " + days[days.length - 1] + ".",
      "Calendar-daily series: " + filledMax + " days without a published rate (weekends, TARGET holidays) carry the last rate forward."];
    if (dropped) notes.push(dropped + " currencies had no rate in this period and were left out.");
    return { series, frequency: "daily", notes, filled: filledMax };
  }

  function parseCrypto(json, q, coin) {
    const pts = json && Array.isArray(json.prices) ? json.prices : null;
    if (!pts) throw new LiveDataError("CoinGecko sent no prices" + (json && json.error ? " (" + (json.error.status ? json.error.status.error_message : json.error) + ")" : "") + ".", "parse");
    const byDay = new Map();
    let dropped = 0;
    for (const p of pts) {
      if (!Array.isArray(p) || typeof p[0] !== "number" || typeof p[1] !== "number") continue;
      if (p[0] % DAY !== 0) { dropped++; continue; }      // the live "now" point at the end (not a daily close)
      byDay.set(p[0], p[1]);
    }
    const g = onGrid([...byDay.entries()], "daily", coin);
    const { series } = finish([{ name: (coin || "coin") + "_" + ((q && q.vs) || "usd"), startMs: g ? g.startMs : 0, values: g ? g.values : null }], "daily");
    if (!series.length) throw new LiveDataError("CoinGecko sent no daily prices for " + coin + ".", "parse");
    return { series, frequency: "daily", notes: ["Daily prices at 00:00 UTC in " + ((q && q.vs) || "usd").toUpperCase() + (dropped ? "; the intraday 'now' point was left out." : ".")] };
  }

  function wbError(json) {
    if (Array.isArray(json) && json[0] && json[0].message) {
      const m = [].concat(json[0].message)[0] || {};
      return new LiveDataError("World Bank: " + (m.value || m.key || "request refused") + " (check the country codes and the indicator id).", "http");
    }
    return null;
  }
  function parseWorldBank(pages, q) {
    const rows = [];
    let indicatorName = null;
    for (const json of pages) {
      const err = wbError(json);
      if (err) throw err;
      if (!Array.isArray(json) || json.length < 2) throw new LiveDataError("World Bank sent an unexpected answer.", "parse");
      for (const r of json[1] || []) rows.push(r);
    }
    if (!rows.length) throw new LiveDataError("World Bank has no values for this indicator and these countries.", "parse");
    const by = new Map();
    for (const r of rows) {
      const key = r.countryiso3code || (r.country && r.country.id) || "?";
      if (!indicatorName && r.indicator) indicatorName = r.indicator.value;
      const y = parseInt(r.date, 10);
      if (!Number.isFinite(y)) continue;
      if (!by.has(key)) by.set(key, { label: r.country ? r.country.value : key, pts: [] });
      if (typeof r.value === "number" && Number.isFinite(r.value)) by.get(key).pts.push([Date.UTC(y, 0, 1), r.value]);
    }
    const list = [], empty = [];
    for (const [key, v] of by) {
      if (!v.pts.length) { empty.push(key); continue; }
      const g = onGrid(v.pts, "yearly", key);
      list.push({ name: key, startMs: g.startMs, values: g.values });
    }
    const { series } = finish(list, "yearly");
    if (!series.length) throw new LiveDataError("World Bank has only empty values for this request.", "parse");
    const notes = [(indicatorName || q.indicator) + " (" + q.indicator + "), yearly, one series per country."];
    if (empty.length) notes.push(empty.length + (empty.length === 1 ? " country" : " countries") + (empty.length === 1 ? " without any value was" : " without any value were") + " left out" + (empty.length <= 6 ? " (" + empty.join(", ") + ")" : "") + ".");
    return { series, frequency: "yearly", notes, label: indicatorName };
  }

  function timeLabel(s) {      // -> [ms, frequency] of a Eurostat / JSON-stat time code
    let m;
    s = String(s);
    if ((m = /^(\d{4})$/.exec(s))) return [Date.UTC(+m[1], 0, 1), "yearly"];
    if ((m = /^(\d{4})-?Q([1-4])$/.exec(s))) return [Date.UTC(+m[1], (+m[2] - 1) * 3, 1), "quarterly"];
    if ((m = /^(\d{4})-?M?(\d{2})$/.exec(s))) return [Date.UTC(+m[1], +m[2] - 1, 1), "monthly"];
    if ((m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s))) return [Date.UTC(+m[1], +m[2] - 1, +m[3]), "daily"];
    if ((m = /^(\d{4})-?W(\d{2})$/.exec(s))) {        // ISO week -> its Monday
      const jan4 = Date.UTC(+m[1], 0, 4), dow = (new Date(jan4).getUTCDay() + 6) % 7;
      return [jan4 - dow * DAY + (+m[2] - 1) * 7 * DAY, "weekly"];
    }
    return [NaN, null];
  }
  function parseEurostat(json, q) {
    if (json && json.error) {
      const e = [].concat(json.error)[0] || {};
      throw new LiveDataError("Eurostat: " + (e.label || "request refused") + ".", e.status === 413 ? "range" : "http", e.status);
    }
    if (!json || !Array.isArray(json.id) || !Array.isArray(json.size) || !json.dimension) throw new LiveDataError("Eurostat sent an unexpected answer (not JSON-stat 2.0).", "parse");
    const ids = json.id, size = json.size, ti = ids.indexOf("time");
    if (ti < 0) throw new LiveDataError("The Eurostat answer has no time dimension.", "parse");
    const codes = ids.map((d) => {
      const idx = json.dimension[d].category.index;
      if (Array.isArray(idx)) return idx;
      const arr = [];
      for (const k in idx) arr[idx[k]] = k;
      return arr;
    });
    const times = codes[ti].map(timeLabel);
    const freqs = new Set(times.map((t) => t[1]));
    if (freqs.has(null)) throw new LiveDataError("The time codes of this dataset (e.g. " + codes[ti].find((c, i) => !times[i][1]) + ") are not supported.", "parse");
    if (freqs.size !== 1) throw new LiveDataError("This answer mixes frequencies; filter it with freq=M, freq=Q or freq=A.", "input");
    const frequency = [...freqs][0];
    const val = json.value || {};
    const get = Array.isArray(val) ? (i) => val[i] : (i) => val[String(i)];
    const n = size.reduce((a, b) => a * b, 1);
    if (!(n > 0)) throw new LiveDataError("Eurostat has no values for these filters.", "parse");
    const strides = size.map((_, i) => size.slice(i + 1).reduce((a, b) => a * b, 1));
    const vary = ids.map((d, i) => i !== ti && (size[i] > 1 || d === "geo"));     // the area is always in the name
    const nSeries = n / size[ti];
    if (nSeries > MAX_SERIES) throw new LiveDataError("These filters give " + nSeries + " series; add filters (dimension=code) to narrow them.", "input");
    const list = [];
    for (let s = 0; s < nSeries; s++) {
      const pos = [];          // the position of series s in the non-time dimensions
      let rest = s;
      for (let i = ids.length - 1; i >= 0; i--) { if (i === ti) { pos[i] = 0; continue; } pos[i] = rest % size[i]; rest = Math.floor(rest / size[i]); }
      let base = 0;
      for (let i = 0; i < ids.length; i++) if (i !== ti) base += pos[i] * strides[i];
      const pts = [];
      for (let t = 0; t < size[ti]; t++) { const v = get(base + t * strides[ti]); if (typeof v === "number" && Number.isFinite(v)) pts.push([times[t][0], v]); }
      if (!pts.length) continue;
      const nameParts = ids.map((d, i) => (vary[i] ? codes[i][pos[i]] : null)).filter((x) => x != null);
      const g = onGrid(pts, frequency, nameParts.join("_"));
      list.push({ name: nameParts.join("_") || (q && q.code) || "series", startMs: g.startMs, values: g.values });
    }
    const { series } = finish(list, frequency);
    if (!series.length) throw new LiveDataError("Eurostat has no values for these filters.", "parse");
    const notes = [(json.label || (q && q.code)) + " (" + ((q && q.code) || "") + "), " + frequency + "; last update " + (json.updated || "?") + "."];
    const fixed = ids.filter((d, i) => i !== ti && size[i] === 1).map((d, i) => d + "=" + codes[ids.indexOf(d)][0]);
    if (fixed.length) notes.push("Fixed dimensions: " + fixed.join(", ") + ".");
    return { series, frequency, notes, label: json.label };
  }

  // ---- CSV
  function detectDelimiter(text) {
    const lines = text.split(/\r?\n/).filter((l) => l.trim()).slice(0, 20);
    let best = ",", score = -1;
    for (const d of [",", ";", "\t", "|"]) {
      const counts = lines.map((l) => splitLine(l, d).length);
      const ok = counts.length && counts.every((c) => c === counts[0]) && counts[0] > 1 ? counts[0] * 10 : Math.max(0, ...counts.map((c) => c - 1));
      if (ok > score) { score = ok; best = d; }
    }
    return best;
  }
  function splitLine(line, d) {
    const out = [];
    let cur = "", q = false;
    for (let i = 0; i < line.length; i++) {
      const c = line[i];
      if (q) { if (c === '"') { if (line[i + 1] === '"') { cur += '"'; i++; } else q = false; } else cur += c; }
      else if (c === '"') q = true;
      else if (c === d) { out.push(cur); cur = ""; }
      else cur += c;
    }
    out.push(cur);
    return out.map((x) => x.trim());
  }
  function csvRows(text) {
    text = String(text).replace(/^﻿/, "");
    const d = detectDelimiter(text);
    const rows = text.split(/\r?\n/).filter((l) => l.trim() && !/^#/.test(l)).map((l) => splitLine(l, d));
    if (rows.length < 2) throw new LiveDataError("The file has no table (a header row and at least one row of data).", "parse");
    return { rows, delimiter: d };
  }
  const MISSING = new Set(["", "?", "na", "n/a", "nan", "null", "none", "-", ".", "#n/a"]);
  function csvNumber(s, decimalComma) {
    s = String(s).trim();
    if (MISSING.has(s.toLowerCase())) return NaN;
    s = s.replace(/[\s ']/g, "");
    if (decimalComma) s = s.replace(/\./g, "").replace(",", ".");
    else if (/^-?\d{1,3}(,\d{3})+(\.\d+)?$/.test(s)) s = s.replace(/,/g, "");
    const v = Number(s);
    return Number.isFinite(v) ? v : null;      // null: not a number at all (NaN: an empty / missing cell)
  }
  function csvDate(s, dayFirst) {
    s = String(s).trim();
    let m;
    if ((m = /^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?(?:\.\d+)?(Z|[+-]\d{2}:?\d{2})?)?$/.exec(s)))
      return Date.UTC(+m[1], +m[2] - 1, +m[3], +(m[4] || 0), +(m[5] || 0), +(m[6] || 0));
    if ((m = /^(\d{4})[-/ ]?Q([1-4])$/i.exec(s))) return Date.UTC(+m[1], (+m[2] - 1) * 3, 1);
    if ((m = /^(\d{4})[-/.]?M?(\d{2})$/.exec(s)) && +m[2] >= 1 && +m[2] <= 12) return Date.UTC(+m[1], +m[2] - 1, 1);
    if ((m = /^(\d{4})$/.exec(s))) return Date.UTC(+m[1], 0, 1);
    if ((m = /^(\d{1,2})[./-](\d{1,2})[./-](\d{4})$/.exec(s))) {
      const a = +m[1], b = +m[2];
      const [d, mo] = dayFirst ? [a, b] : [b, a];
      if (mo < 1 || mo > 12 || d < 1 || d > 31) return NaN;
      return Date.UTC(+m[3], mo - 1, d);
    }
    return NaN;
  }
  function csvDayFirst(cells) {          // dd.mm.yyyy unless a value shows mm/dd/yyyy; dots are always day first
    for (const c of cells) {
      const m = /^(\d{1,2})([./-])(\d{1,2})[./-]\d{4}$/.exec(String(c).trim());
      if (!m) continue;
      if (m[2] === ".") return true;
      if (+m[1] > 12) return true;
      if (+m[3] > 12) return false;
    }
    return true;
  }
  function csvColumns(text) {
    const { rows, delimiter } = csvRows(text);
    const head = rows[0].map((h, i) => h || "column_" + (i + 1));
    const body = rows.slice(1, 400), dc = delimiter === ";";
    const dayFirst = (j) => csvDayFirst(body.map((r) => r[j] || ""));
    const dateish = head.map((_, j) => { const c = body.filter((r) => r[j] !== undefined && r[j] !== ""); return c.length && c.filter((r) => Number.isFinite(csvDate(r[j], dayFirst(j)))).length / c.length; });
    const numeric = head.map((_, j) => { const c = body.filter((r) => r[j] !== undefined && !MISSING.has(String(r[j]).toLowerCase())); return c.length && c.filter((r) => csvNumber(r[j], dc) !== null).length / c.length; });
    let dateColumn = head.findIndex((h, j) => dateish[j] > 0.9 && /date|time|day|month|year|period|ds/i.test(h));
    if (dateColumn < 0) dateColumn = dateish.findIndex((x) => x > 0.9);
    const valueColumns = head.map((_, j) => j).filter((j) => j !== dateColumn && numeric[j] > 0.9);
    return { columns: head, dateColumn: dateColumn < 0 ? null : head[dateColumn], valueColumns: valueColumns.map((j) => head[j]), rows: rows.length - 1 };
  }
  function inferFrequency(times) {
    const t = [...new Set(times)].sort((a, b) => a - b);
    if (t.length < 2) return null;
    const gaps = [];
    for (let i = 1; i < t.length; i++) gaps.push((t[i] - t[i - 1]) / 1000);
    gaps.sort((a, b) => a - b);
    const g = gaps[Math.floor(gaps.length / 2)], days = g / 86400;
    if (days >= 360 && days <= 367) return "yearly";
    if (days >= 88 && days <= 93) return "quarterly";
    if (days >= 27 && days <= 32) return "monthly";
    if (days === 7) return "weekly";
    for (const f of ["daily", "hourly", "half_hourly", "15_minutes", "10_minutes", "minutely"]) if (g === STEP_SECONDS[f]) return f;
    return null;
  }
  function parseCsv(text, q) {
    const { rows, delimiter } = csvRows(text);
    const head = rows[0].map((h, i) => h || "column_" + (i + 1));
    const guess = csvColumns(text);
    const dateName = q && q.dateColumn != null && q.dateColumn !== "" ? q.dateColumn : guess.dateColumn;
    const dj = head.indexOf(dateName);
    if (dj < 0) throw new LiveDataError("Choose the column that holds the dates.", "input");
    const valueNames = q && q.valueColumns && q.valueColumns.length ? q.valueColumns : guess.valueColumns;
    const vj = valueNames.map((n) => head.indexOf(n));
    if (!vj.length || vj.some((j) => j < 0)) throw new LiveDataError("Choose one or more columns of values.", "input");
    if (vj.includes(dj)) throw new LiveDataError("The date column cannot also be a value column.", "input");
    const body = rows.slice(1);
    const dayFirst = csvDayFirst(body.map((r) => r[dj] || ""));
    const decimalComma = delimiter === ";";
    const times = [], bad = [];
    for (const r of body) { const t = csvDate(r[dj] || "", dayFirst); times.push(t); if (!Number.isFinite(t) && bad.length < 3) bad.push(r[dj]); }
    if (bad.length) throw new LiveDataError("Some dates in column '" + dateName + "' could not be read (" + bad.map((b) => "'" + b + "'").join(", ") +
      "). Dates such as 2024-01-31, 2024-01, 2024 Q1, 2024 or 31.01.2024 are read.", "parse");
    const frequency = q && q.frequency ? q.frequency : inferFrequency(times);
    if (!frequency) throw new LiveDataError("The frequency could not be worked out from the dates; choose it.", "input");
    if (!FREQUENCIES.includes(frequency)) throw new LiveDataError("Unknown frequency '" + frequency + "'.", "input");
    const list = [];
    let notNum = 0, absent = 0;
    for (let k = 0; k < vj.length; k++) {
      const pts = [];
      body.forEach((r, i) => {
        const v = csvNumber(r[vj[k]] == null ? "" : r[vj[k]], decimalComma);
        if (v === null) { notNum++; return; }
        if (Number.isFinite(v)) pts.push([times[i], v]);
      });
      const g = onGrid(pts, frequency, valueNames[k]);
      if (g) absent += g.values.filter((x) => !Number.isFinite(x)).length;
      list.push(g ? { name: valueNames[k], startMs: g.startMs, values: g.values } : null);
    }
    const { series, dropped } = finish(list, frequency);
    if (!series.length) throw new LiveDataError("The chosen columns hold no numbers.", "parse");
    const notes = [series.length + " value column" + (series.length === 1 ? "" : "s") + ", dates from '" + dateName + "', " + frequency.replace("_", " ") + "."];
    if (absent) notes.push(absent + " periods without a value inside the series are missing values (choose how to treat them in the run settings).");
    if (notNum) notes.push(notNum + " cells that are not numbers were treated as missing.");
    if (dropped) notes.push(dropped + " columns without numbers were left out.");
    return { series, frequency, notes };
  }

  // ------------------------------------------------------------------------------------------------ .tsf
  function fmtValue(v) { return Number.isFinite(v) ? String(+v.toPrecision(12)) : "?"; }
  function toTsf(r) {
    const src = r.source || {};
    const freq = r.frequency;
    if (!FREQUENCIES.includes(freq)) throw new LiveDataError("Unknown frequency '" + freq + "'.", "parse");
    const horizon = r.horizon || HORIZON[freq] || null;
    const missing = r.series.some((s) => s.values.some((v) => !Number.isFinite(v)));
    const lens = new Set(r.series.map((s) => s.values.length));
    const clean = (s) => ascii(s).replace(/[^\x20-\x7e]/g, "_");
    const lines = ["# Dataset Information", "# Fetched by Forecast Studio from " + clean((sourceInfo(src.id) || {}).title || src.id || "an online source") + ".",
      "# source: " + clean(src.id || "")];
    for (const u of src.urls || []) lines.push("# url: " + clean(u));
    lines.push("# fetched_utc: " + clean(src.fetched_utc || ""));
    for (const n of src.notes || []) lines.push("# note: " + clean(n));
    if (src.licence) lines.push("# licence: " + clean(src.licence));
    lines.push("#", "@relation " + safeName(r.name || "live_data"), "@attribute series_name string", "@attribute start_timestamp date", "@frequency " + freq);
    if (horizon) lines.push("@horizon " + horizon);
    lines.push("@missing " + missing, "@equallength " + (lens.size === 1), "@data");
    for (const s of r.series) lines.push(s.name + ":" + s.start + " 00-00-00:" + s.values.map(fmtValue).join(","));
    return { name: safeName(r.name || "live_data") + ".tsf", text: lines.join("\n") + "\n" };
  }

  // ------------------------------------------------------------------------------------------------ fetching
  function offline() { return typeof navigator !== "undefined" && navigator && navigator.onLine === false; }
  async function getJson(url, opts, label) {
    const f = (opts && opts.fetch) || (typeof fetch !== "undefined" ? fetch.bind(root) : null);
    if (!f) throw new LiveDataError("This environment cannot fetch data.", "offline");
    let res;
    try { res = await f(url, { headers: { Accept: "application/json" } }); }
    catch (e) {
      if (offline()) throw new LiveDataError("You are offline; connect to the internet to fetch " + label + " data.", "offline");
      // CoinGecko's "too many requests" answer (HTTP 429) has no CORS header, so a browser only sees a failed fetch
      if (label === "CoinGecko" && typeof window !== "undefined")
        throw new LiveDataError("CoinGecko did not answer. Its free API allows only a few requests a minute, and the browser cannot show that refusal " +
          "(HTTP 429, too many requests). Wait a minute and try again.", "rate_limit", 429);
      throw new LiveDataError("Could not reach " + label + " (" + (e && e.message ? e.message : e) + "). Check the connection.", "offline");
    }
    let body = null;
    const txt = await res.text();
    try { body = JSON.parse(txt); } catch (_) { body = null; }
    if (res.status === 429) throw new LiveDataError(label + " is limiting requests right now (HTTP 429, too many requests). Wait a minute and try again.", "rate_limit", 429);
    if (!res.ok) {
      const cg = body && body.error && body.error.status;
      if (cg && cg.error_code === 10012) throw new LiveDataError("CoinGecko's free API only serves the last 365 days.", "range", res.status);
      const es = body && body.error && [].concat(body.error)[0];
      if (es && es.label) throw new LiveDataError(label + ": " + es.label, es.status === 413 ? "range" : "http", res.status);
      throw new LiveDataError(label + " answered HTTP " + res.status + (body && body.message ? " (" + body.message + ")" : "") + ".", "http", res.status);
    }
    if (body === null) throw new LiveDataError(label + " did not send JSON.", "parse");
    return body;
  }
  async function getText(url, opts) {
    if (opts && opts.fetchText) return opts.fetchText(url);
    const f = (opts && opts.fetch) || (typeof fetch !== "undefined" ? fetch.bind(root) : null);
    let res;
    try { res = await f(url); }
    catch (e) {
      throw new LiveDataError(offline() ? "You are offline; connect to the internet to fetch the file."
        : "The file could not be fetched. Its server may not allow other web pages to read it (CORS); download it and choose it as your own file instead.", offline() ? "offline" : "cors");
    }
    if (res.status === 429) throw new LiveDataError("The server is limiting requests (HTTP 429). Try again later.", "rate_limit", 429);
    if (!res.ok) throw new LiveDataError("The server answered HTTP " + res.status + ".", "http", res.status);
    return res.text();
  }
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  async function fetchData(source, params, opts) {
    opts = opts || {};
    const info = sourceInfo(source);
    if (!info) throw new LiveDataError("Unknown source '" + source + "'.", "input");
    const q = PARAMS[source](params || {});
    if (offline()) throw new LiveDataError("You are offline; online sources need an internet connection. Example data and your own files still work.", "offline");
    const urls = urlsFor(source, q);
    const fetched = (opts.now || new Date()).toISOString().replace(/\.\d+Z$/, "Z");
    let parsed, name;
    if (source === "fx") {
      parsed = parseFx(await getJson(urls[0], opts, "Frankfurter"), q);
      name = "fx_" + q.base + "_" + q.symbols.join("_");
    } else if (source === "crypto") {
      const series = [], notes = [];
      for (let i = 0; i < urls.length; i++) {
        if (i) await sleep(opts.pause == null ? 1200 : opts.pause);     // be gentle with the free API
        const p = parseCrypto(await getJson(urls[i], opts, "CoinGecko"), q, q.coins[i]);
        series.push(...p.series);
        if (!i) notes.push(...p.notes);
      }
      if (q.capped) notes.push("The free API serves at most the last " + CG_MAX_DAYS + " days; the request was capped.");
      parsed = { series: uniqueNames(series), frequency: "daily", notes };
      name = "crypto_" + q.coins.join("_");
    } else if (source === "worldbank") {
      const first = await getJson(urls[0], opts, "World Bank");
      const err = wbError(first);
      if (err) throw err;
      const pages = [first], total = Array.isArray(first) && first[0] ? Math.min(+first[0].pages || 1, 50) : 1;
      for (let p = 2; p <= total; p++) { const u = wbUrl(q, p); urls.push(u); pages.push(await getJson(u, opts, "World Bank")); }
      parsed = parseWorldBank(pages, q);
      name = "wb_" + q.indicator.replace(/\./g, "_") + "_" + (q.countries.length > 4 ? q.countries.length + "_countries" : q.countries.join("_"));
    } else if (source === "eurostat") {
      parsed = parseEurostat(await getJson(urls[0], opts, "Eurostat"), q);
      name = "eurostat_" + q.code;
    } else {
      const text = await getText(urls[0], opts);
      parsed = parseCsv(text, q);
      name = "csv_" + safeName(q.url.replace(/^https?:\/\//i, "").replace(/[?#].*$/, "").split("/").pop().replace(/\.[a-z]+$/i, ""), "data");
    }
    const result = {
      source: { id: source, title: info.title, urls, fetched_utc: fetched, params: q, licence: info.licence, notes: parsed.notes },
      series: parsed.series, frequency: parsed.frequency, horizon: HORIZON[parsed.frequency] || null, name: safeName(name).slice(0, 80),
    };
    result.tsf = toTsf(result);
    return result;
  }
  async function fetchCsvColumns(url, opts) {
    const q = csvParams({ url });
    const text = await getText(q.url, opts || {});
    return Object.assign(csvColumns(text), { text });
  }
  function summary(r) {        // one line for the pages
    const lens = r.series.map((s) => s.values.length), last = r.series.map((s) => isoDayEnd(s, r.frequency)).sort().pop();
    return r.series.length + " " + r.frequency.replace("_", " ") + " series (" + r.series.slice(0, 4).map((s) => s.name).join(", ") + (r.series.length > 4 ? ", …" : "") + "), " +
      (Math.min(...lens) === Math.max(...lens) ? lens[0] + " observations" : Math.min(...lens) + "–" + Math.max(...lens) + " observations") +
      ", up to " + last + "; default horizon " + r.horizon + ".";
  }
  function isoDayEnd(s, frequency) {
    const d = isoDay(advance(dayMs(s.start), s.values.length - 1, frequency));
    if (frequency === "yearly") return d.slice(0, 4);
    if (frequency === "quarterly") return d.slice(0, 4) + " Q" + (Math.floor((+d.slice(5, 7) - 1) / 3) + 1);
    return frequency === "monthly" ? d.slice(0, 7) : d;
  }
  function online() { return !(typeof navigator !== "undefined" && navigator && navigator.onLine === false); }

  // ------------------------------------------------------------------------------------------------ picker (pages only)
  // LiveData.picker(document, { onData(result), fetchText(url) (optional, desktop CSV fallback), idPrefix }) -> element
  // A small form: source, the few choices of that source, Fetch. The edition styles it with its own .btn / label / input
  // rules plus the .live* classes. onData receives the Result (with .tsf) after every successful fetch.
  function picker(doc, opt) {
    opt = opt || {};
    const P = opt.idPrefix || "live";
    const h = (tag, attrs, ...kids) => {
      const n = doc.createElement(tag);
      for (const k in attrs || {}) {
        const v = attrs[k];
        if (v == null || v === false) continue;
        if (k === "text") n.textContent = v;
        else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
        else if (k === "value") n.value = v;
        else if (k === "checked") n.checked = !!v;
        else n.setAttribute(k, v === true ? "" : v);
      }
      for (const c of kids.flat()) if (c != null && c !== false) n.appendChild(typeof c === "string" ? doc.createTextNode(c) : c);
      return n;
    };
    const today = new Date(), iso = (d) => d.toISOString().slice(0, 10);
    const twoYears = new Date(Date.UTC(today.getUTCFullYear() - 2, today.getUTCMonth(), today.getUTCDate()));
    const field = (id, label, input, wide) => h("div", { class: "live-f" + (wide ? " wide" : "") }, h("label", { for: P + "-" + id, text: label }), input);
    const sel = (id, options, value) => h("select", { id: P + "-" + id }, options.map(([v, l]) => h("option", { value: v, selected: v === value ? "selected" : null, text: l })));
    const inp = (id, type, value, extra) => h("input", Object.assign({ id: P + "-" + id, type, value }, extra || {}));
    const checks = (name, label, items, on) => h("fieldset", { class: "live-checks" }, h("legend", { text: label }),
      items.map(([v, l]) => h("label", {}, h("input", { type: "checkbox", name: P + "-" + name, value: v, checked: on.includes(v) }), " " + l)));
    const picked = (name) => Array.from(root2.querySelectorAll("input[name='" + P + "-" + name + "']:checked")).map((x) => x.value);
    const val = (id) => { const n = root2.querySelector("#" + P + "-" + id); return n ? n.value : ""; };

    const forms = {
      fx: () => [field("fx-base", "Base currency", sel("fx-base", CURRENCIES.map((c) => [c, c]), "EUR")),
        field("fx-start", "From", inp("fx-start", "date", iso(twoYears))), field("fx-end", "To", inp("fx-end", "date", iso(today))),
        h("div", { class: "live-f wide" }, checks("fx-sym", "Currencies (up to 8; the base currency is skipped)", CURRENCIES.map((c) => [c, c]), ["USD"])),
        h("p", { class: "live-hint", text: "Daily ECB reference rates (business days). Days without a rate (weekends, holidays) keep the last published rate, so the series is calendar-daily." })],
      crypto: () => [field("cg-coin", "Coin", sel("cg-coin", COINS, "bitcoin")),
        field("cg-days", "Days", sel("cg-days", [["90", "last 90 days"], ["180", "last 180 days"], ["365", "last 365 days"]], "365")),
        h("p", { class: "live-hint", text: "Daily prices in US dollars. CoinGecko's free API serves the last 365 days and allows only a few requests a minute." })],
      worldbank: () => [field("wb-ind", "Indicator", sel("wb-ind", WB_INDICATORS.concat([["other", "Other indicator id…"]]), WB_INDICATORS[0][0]), true),
        field("wb-other", "Indicator id", inp("wb-other", "text", "", { placeholder: "e.g. NE.EXP.GNFS.ZS", autocomplete: "off" })),
        field("wb-cty", "Countries (ISO3 codes)", inp("wb-cty", "text", "USA, DEU, TUR", { autocomplete: "off", spellcheck: "false" })),
        field("wb-from", "From year", inp("wb-from", "number", "1990", { min: 1960, max: 2100, inputmode: "numeric" })),
        field("wb-to", "To year", inp("wb-to", "number", String(today.getUTCFullYear()), { min: 1960, max: 2100, inputmode: "numeric" })),
        h("p", { class: "live-hint", text: "Yearly values, one series per country (WLD = world; ALL = every country and region)." })],
      eurostat: () => [field("es-ds", "Dataset", sel("es-ds", ES_DATASETS.map((d) => [d.id, d.label]).concat([["other", "Other dataset code…"]]), "hicp"), true),
        field("es-code", "Dataset code", inp("es-code", "text", "", { placeholder: "e.g. ei_bssi_m_r2", autocomplete: "off", spellcheck: "false" })),
        field("es-filt", "Filters (dimension=code&…)", inp("es-filt", "text", "", { placeholder: "e.g. s_adj=SA&indic=BS-ESI-I", autocomplete: "off", spellcheck: "false" })),
        field("es-since", "From year", inp("es-since", "number", "2000", { min: 1950, max: 2100, inputmode: "numeric" })),
        h("div", { class: "live-f wide" }, checks("es-geo", "Areas", ES_GEOS, ["EU27_2020", "DE"])),
        h("p", { class: "live-hint", text: "One series per area. The fixed filters of each dataset are recorded with the data." })],
      csv: () => [field("csv-url", "Web address of a CSV file", inp("csv-url", "url", "", { placeholder: "https://…/data.csv", autocomplete: "off", spellcheck: "false" }), true),
        h("div", { class: "live-f wide live-actions" }, h("button", { type: "button", class: "btn ghost small", id: P + "-csv-read", onclick: readColumns }, "Read the columns")),
        h("div", { class: "live-f wide", id: P + "-csv-cols" }),
        h("p", { class: "live-hint", text: opt.fetchText ? "The file is fetched by this application on your computer (only public web addresses, up to 20 MB)."
          : "In the browser this works only when the file's server allows other web pages to read it (CORS), as GitHub's raw files do; otherwise download the file and choose it as your own file." })],
    };
    let csvCols = null;
    async function readColumns() {
      const box = root2.querySelector("#" + P + "-csv-cols");
      box.replaceChildren(h("p", { class: "live-hint", text: "Reading…" }));
      try {
        csvCols = await fetchCsvColumns(val("csv-url"), { fetchText: opt.fetchText });
        const opts = csvCols.columns.map((c) => [c, c]);
        box.replaceChildren(h("div", { class: "live-grid" },
          field("csv-date", "Date column", sel("csv-date", opts, csvCols.dateColumn || csvCols.columns[0])),
          field("csv-freq", "Frequency", sel("csv-freq", [["", "work it out from the dates"]].concat(FREQUENCIES.map((f) => [f, f.replace("_", " ")])), "")),
          h("div", { class: "live-f wide" }, checks("csv-val", "Value columns (each one is a series)", opts, csvCols.valueColumns))),
          h("p", { class: "live-hint", text: csvCols.rows + " rows, " + csvCols.columns.length + " columns." }));
      } catch (e) { csvCols = null; box.replaceChildren(h("p", { class: "live-err", role: "alert", text: e.message })); }
    }
    function params(source) {
      if (source === "fx") return { base: val("fx-base"), symbols: picked("fx-sym"), start: val("fx-start"), end: val("fx-end") };
      if (source === "crypto") return { coins: [val("cg-coin")], days: val("cg-days") };
      if (source === "worldbank") return { indicator: val("wb-ind") === "other" ? val("wb-other") : val("wb-ind"), countries: val("wb-cty"), from: val("wb-from"), to: val("wb-to") };
      if (source === "eurostat") return { dataset: val("es-ds"), code: val("es-code"), filters: val("es-filt"), since: val("es-since"), geos: picked("es-geo") };
      return { url: val("csv-url"), dateColumn: csvCols ? val("csv-date") : null, valueColumns: csvCols ? picked("csv-val") : null, frequency: csvCols ? val("csv-freq") : "" };
    }
    const srcSel = sel("src", SOURCES.map((s) => [s.id, s.title]), opt.source || "fx");
    const body = h("div", { class: "live-grid", id: P + "-form" });
    const status = h("p", { class: "live-status", role: "status", "aria-live": "polite" });
    const fetchBtn = h("button", { type: "button", class: "btn", id: P + "-fetch" }, "Fetch data");
    const saveBtn = h("button", { type: "button", class: "btn ghost small", id: P + "-save", hidden: true }, "Download data (.tsf)");
    let last = null;
    function showForm() {
      csvCols = null;
      body.replaceChildren(...forms[srcSel.value]());
      const tog = (selId, otherIds) => {
        const s = body.querySelector("#" + P + "-" + selId); if (!s) return;
        const apply = () => otherIds.forEach((id) => { const f = body.querySelector("#" + P + "-" + id); if (f) f.closest(".live-f").hidden = s.value !== "other"; });
        s.addEventListener("change", apply); apply();
      };
      tog("wb-ind", ["wb-other"]); tog("es-ds", ["es-code", "es-filt"]);
      status.textContent = ""; status.className = "live-status";
    }
    srcSel.addEventListener("change", showForm);
    fetchBtn.addEventListener("click", async () => {
      const source = srcSel.value;
      fetchBtn.disabled = true; saveBtn.hidden = true;
      status.className = "live-status"; status.textContent = "Fetching from " + sourceInfo(source).short + "…";
      try {
        const r = await fetchData(source, params(source), { fetchText: opt.fetchText });
        last = r;
        status.textContent = "Fetched from " + sourceInfo(source).short + " at " + r.source.fetched_utc.replace("T", " ").replace("Z", " UTC") + ": " + summary(r);
        saveBtn.hidden = false;
        if (opt.onData) await opt.onData(r);
      } catch (e) {
        status.className = "live-status live-err";
        status.textContent = e && e.kind ? e.message : "The data could not be fetched (" + (e && e.message ? e.message : e) + ").";
      } finally { fetchBtn.disabled = false; }
    });
    saveBtn.addEventListener("click", () => {
      if (!last) return;
      const a = doc.createElement("a");
      a.download = last.tsf.name;
      a.href = URL.createObjectURL(new Blob([last.tsf.text], { type: "text/plain" }));
      doc.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    });
    const root2 = h("div", { class: "live" }, h("div", { class: "live-grid" }, field("src", "Source", srcSel, true)), body,
      h("div", { class: "live-actions" }, fetchBtn, saveBtn), status);
    showForm();
    return root2;
  }

  const api = { SOURCES, HORIZON, FREQUENCIES, CURRENCIES, COINS, WB_INDICATORS, ES_DATASETS, ES_GEOS, CG_MAX_DAYS, Error: LiveDataError,
    requestUrls, fetchData, fetchCsvColumns, csvColumns, toTsf, summary, online, picker,
    parse: { fx: parseFx, crypto: parseCrypto, worldbank: parseWorldBank, eurostat: parseEurostat, csv: parseCsv } };
  root.LiveData = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof self !== "undefined" ? self : globalThis);
