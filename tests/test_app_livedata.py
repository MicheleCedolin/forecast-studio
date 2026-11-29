"""Live data from open sources (owner's decision 29 Nov 2026) and the comparison add-on setting.

* shared/livedata.js: request URLs and the parsers of every source, run under Node on saved responses in
  tests/fixtures/live/ (offline; the fixtures were fetched from the real APIs on 29 Nov 2026), the .tsf it writes
  (read back by the Python reader), and the error kinds (HTTP 429, CoinGecko's 365-day limit, World Bank / Eurostat errors).
* Local app: POST /api/upload_live keeps the source next to the upload and every run's manifest.json gets "data_source";
  POST /api/fetch refuses everything but public http(s) addresses (SSRF); GET/POST /api/settings with the comparison
  add-on off by default.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from test_app_server import CFG, TOKEN, _wait, app  # noqa: F401  (fixture)
from tsfstudio.app.netfetch import FetchError, check_url, resolve_public
from tsfstudio.tsf.reader import read_tsf

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / "src" / "tsfstudio" / "app" / "static" / "shared" / "livedata.js"
FIX = Path(__file__).resolve().parent / "fixtures" / "live"
node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

NODE_SCRIPT = r"""
const L = require(process.argv[1]);
const fs = require("fs"), path = require("path");
const FIX = process.argv[2];
const J = (f) => JSON.parse(fs.readFileSync(path.join(FIX, f), "utf8"));
const T = (f) => fs.readFileSync(path.join(FIX, f), "utf8");
const brief = (r) => ({ frequency: r.frequency, notes: r.notes, series: r.series.map((s) => ({ name: s.name, start: s.start, n: s.values.length,
  values: s.values.map((v) => (Number.isFinite(v) ? v : null)) })) });
const err = (f) => { try { f(); return null; } catch (e) { return { kind: e.kind, message: e.message }; } };
const out = {};
out.fx = brief(L.parse.fx(J("frankfurter_eur_usd_gbp.json"), { base: "EUR", symbols: ["USD", "GBP"] }));
out.crypto = brief(L.parse.crypto(J("coingecko_bitcoin_10d.json"), { vs: "usd" }, "bitcoin"));
out.wb = brief(L.parse.worldbank([J("worldbank_unemployment_page1.json"), J("worldbank_unemployment_page2.json")], { indicator: "SL.UEM.TOTL.ZS" }));
out.wbInvalid = err(() => L.parse.worldbank([J("worldbank_invalid.json")], { indicator: "FOO.BAR" }));
out.esM = brief(L.parse.eurostat(J("eurostat_une_rt_m.json"), { code: "une_rt_m" }));
out.esQ = brief(L.parse.eurostat(J("eurostat_namq_10_gdp.json"), { code: "namq_10_gdp" }));
out.es404 = err(() => L.parse.eurostat(J("eurostat_404.json"), { code: "nonexistent_xyz" }));
out.csvCols = L.csvColumns(T("csv_semicolon.csv"));
out.csv = brief(L.parse.csv(T("csv_semicolon.csv"), {}));
out.csvOne = brief(L.parse.csv(T("csv_semicolon.csv"), { dateColumn: "Date", valueColumns: ["Shop B"], frequency: "daily" }));
out.urls = {
  fx: L.requestUrls("fx", { base: "EUR", symbols: ["USD"], start: "2024-11-29", end: "2026-11-29" }),
  crypto: L.requestUrls("crypto", { coins: ["bitcoin"], days: 4000 }),
  wb: L.requestUrls("worldbank", { indicator: "SP.POP.TOTL", countries: "usa, deu", from: 1990, to: 2025 }),
  es: L.requestUrls("eurostat", { dataset: "hicp", geos: ["EU27_2020", "DE"], since: 2000 }),
  esOther: L.requestUrls("eurostat", { dataset: "other", code: "ei_bssi_m_r2", filters: "s_adj=SA&indic=BS-ESI-I", geos: ["DE"] }),
};
out.badInput = [
  err(() => L.requestUrls("fx", { base: "EUR", symbols: [], start: "2024-01-01", end: "2025-01-01" })),
  err(() => L.requestUrls("worldbank", { indicator: "x y", countries: "USA" })),
  err(() => L.requestUrls("csv", { url: "file:///etc/passwd" })),
];
const res = { source: { id: "fx", title: "Exchange rates (ECB, via Frankfurter)", urls: out.urls.fx, fetched_utc: "2026-11-29T06:00:00Z", notes: out.fx.notes,
  licence: "ECB" }, series: L.parse.fx(J("frankfurter_eur_usd_gbp.json"), { base: "EUR", symbols: ["USD", "GBP"] }).series, frequency: "daily", name: "fx_EUR_USD_GBP" };
out.tsf = L.toTsf(res);
out.tsfCsv = L.toTsf({ source: { id: "csv", urls: ["https://example.org/a.csv"], fetched_utc: "2026-11-29T06:00:00Z" },
  series: L.parse.csv(T("csv_semicolon.csv"), {}).series, frequency: "daily", name: "csv semicolon" });
// fetchData with a stand-in fetch: 429, CoinGecko's 365-day limit, World Bank pagination
const fake = (routes) => async (url) => {
  const r = routes.find(([re]) => re.test(url));
  if (!r) throw new TypeError("network");
  return { ok: r[1] < 400, status: r[1], text: async () => (typeof r[2] === "string" ? r[2] : JSON.stringify(r[2])) };
};
(async () => {
  const k = async (src, p, routes) => { try { const r = await L.fetchData(src, p, { fetch: fake(routes), pause: 0, now: new Date(Date.UTC(2026, 10, 29, 6)) });
    return { urls: r.source.urls, n: r.series.length, horizon: r.horizon, fetched: r.source.fetched_utc, name: r.tsf.name }; } catch (e) { return { kind: e.kind, message: e.message }; } };
  out.f429 = await k("crypto", { coins: ["bitcoin"], days: 30 }, [[/coingecko/, 429, "Throttled"]]);
  out.f401 = await k("crypto", { coins: ["bitcoin"], days: 30 }, [[/coingecko/, 401, J("coingecko_401_range.json")]]);
  out.fNet = await k("fx", { base: "EUR", symbols: ["USD"], start: "2026-11-01", end: "2026-11-28" }, []);
  out.fWb = await k("worldbank", { indicator: "SL.UEM.TOTL.ZS", countries: "USA;DEU", from: 2000, to: 2026 },
    [[/page=1$/, 200, J("worldbank_unemployment_page1.json")], [/page=2$/, 200, J("worldbank_unemployment_page2.json")]]);
  out.fCsvCors = await k("csv", { url: "https://example.org/data.csv" }, []);
  out.fCsvVia = await (async () => { const r = await L.fetchData("csv", { url: "https://example.org/data.csv" }, { fetchText: async () => T("csv_semicolon.csv") }); return r.series.length; })();
  console.log(JSON.stringify(out));
})();
"""


@pytest.fixture(scope="module")
def js():
    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    res = subprocess.run(["node", "-e", NODE_SCRIPT, str(LIVE), str(FIX)], capture_output=True, text=True, timeout=60, check=False)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


@node
def test_fx_business_days_become_calendar_daily(js):
    fx = js["fx"]
    assert fx["frequency"] == "daily" and [s["name"] for s in fx["series"]] == ["EUR_USD", "EUR_GBP"]
    usd = fx["series"][0]
    # 2026-10-30 (Friday) to 2026-11-27 (Friday): 29 calendar days, weekends carry Friday's rate forward
    assert usd["start"] == "2026-10-30" and usd["n"] == 29
    assert usd["values"][0] == 1.1172 and usd["values"][1] == usd["values"][2] == 1.1172 and usd["values"][3] == 1.1216
    assert None not in usd["values"]
    assert "carry the last rate forward" in fx["notes"][1]


@node
def test_crypto_drops_the_intraday_point(js):
    c = js["crypto"]
    assert c["frequency"] == "daily" and c["series"][0]["name"] == "bitcoin_usd" and c["series"][0]["n"] == 10
    assert c["series"][0]["values"][0] == pytest.approx(61921.36182012785)


@node
def test_worldbank_pages_and_errors(js):
    wb = js["wb"]
    assert wb["frequency"] == "yearly" and [s["name"] for s in wb["series"]] == ["DEU", "USA"]
    assert all(s["start"] == "2000-01-01" and s["n"] >= 25 for s in wb["series"])
    assert js["wbInvalid"]["kind"] == "http" and "World Bank" in js["wbInvalid"]["message"]


@node
def test_eurostat_jsonstat(js):
    m = js["esM"]
    assert m["frequency"] == "monthly" and [s["name"] for s in m["series"]] == ["EU27_2020", "DE"]
    assert m["series"][0]["start"] == "2024-01-01" and m["series"][0]["n"] >= 20
    q = js["esQ"]
    assert q["frequency"] == "quarterly" and q["series"][0]["name"] == "DE" and q["series"][0]["start"] == "2022-01-01"
    assert js["es404"]["kind"] == "http" and "not available" in js["es404"]["message"]


@node
def test_csv_columns_gaps_and_decimal_comma(js):
    assert js["csvCols"] == {"columns": ["Date", "Shop A", "Shop B", "Note"], "dateColumn": "Date", "valueColumns": ["Shop A", "Shop B"], "rows": 4}
    a, b = js["csv"]["series"]
    assert js["csv"]["frequency"] == "daily" and a["name"] == "Shop_A" and a["start"] == "2026-11-02"
    assert a["values"] == [1.5, 2.5, 3, None, 4]          # decimal comma; 2026-11-05 is absent: a missing value, not invented
    assert b["values"] == [10, None, 12, None, 13]
    assert [s["name"] for s in js["csvOne"]["series"]] == ["Shop_B"]


@node
def test_request_urls(js):
    u = js["urls"]
    assert u["fx"] == ["https://api.frankfurter.dev/v1/2024-11-29..2026-11-29?base=EUR&symbols=USD"]
    assert u["crypto"] == ["https://api.coingecko.com/api/v3/coins/bitcoin/market_chart?vs_currency=usd&days=365&interval=daily"]   # capped
    assert u["wb"] == ["https://api.worldbank.org/v2/country/USA;DEU/indicator/SP.POP.TOTL?format=json&per_page=1000&date=1990:2025&page=1"]
    assert u["es"] == ["https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_minr?coicop18=TOTAL&unit=RCH_A"
                       "&geo=EU27_2020&geo=DE&sinceTimePeriod=2000&format=JSON&lang=EN"]
    assert "ei_bssi_m_r2?s_adj=SA&indic=BS-ESI-I&geo=DE&format=JSON" in u["esOther"][0]
    assert [e["kind"] for e in js["badInput"]] == ["input", "input", "input"]


@node
def test_fetch_errors_and_pagination(js):
    assert js["f429"]["kind"] == "rate_limit" and "429" in js["f429"]["message"]
    assert js["f401"]["kind"] == "range" and "365 days" in js["f401"]["message"]
    assert js["fNet"]["kind"] == "offline"
    assert js["fWb"]["n"] == 2 and len(js["fWb"]["urls"]) == 2 and js["fWb"]["urls"][1].endswith("page=2")
    assert js["fWb"]["horizon"] == 6 and js["fWb"]["fetched"] == "2026-11-29T06:00:00Z"
    assert js["fCsvCors"]["kind"] == "cors"
    assert js["fCsvVia"] == 2


@node
def test_tsf_is_valid_and_records_the_source(js, tmp_path):
    t = js["tsf"]
    assert t["name"] == "fx_EUR_USD_GBP.tsf"
    text = t["text"]
    assert "# url: https://api.frankfurter.dev/v1/2024-11-29..2026-11-29?base=EUR&symbols=USD" in text
    assert "# fetched_utc: 2026-11-29T06:00:00Z" in text and "@frequency daily" in text and "@horizon 30" in text
    p = tmp_path / t["name"]
    p.write_text(text, encoding="utf-8")
    ds = read_tsf(p)
    assert ds.frequency == "daily" and ds.horizon == 30 and ds.series_names == ["EUR_USD", "EUR_GBP"]
    assert ds.consistency_warnings() == [] and len(ds.values[0]) == 29
    p2 = tmp_path / "c.tsf"
    p2.write_text(js["tsfCsv"]["text"], encoding="utf-8")
    ds2 = read_tsf(p2)
    assert "@missing true" in js["tsfCsv"]["text"] and ds2.consistency_warnings() == [] and ds2.has_missing()


# ------------------------------------------------------------------------------------------------ local app
@node
def test_upload_live_records_data_source_in_manifest(app, js):
    src = {"id": "fx", "title": "Exchange rates (ECB, via Frankfurter)", "urls": js["urls"]["fx"], "fetched_utc": "2026-11-29T06:00:00Z",
           "params": {"base": "EUR"}, "notes": ["n"], "licence": "ECB", "evil": "dropped"}
    st, j = app.call("upload_live", {"name": js["tsf"]["name"], "text": js["tsf"]["text"], "source": src})
    assert st == 200 and j["ok"], j
    ds_id = j["id"]
    assert ds_id.startswith("upload:fx_EUR_USD_GBP") and j["data_source"]["sha256"] and "evil" not in j["data_source"]
    st, d = app.call("dataset/" + ds_id)
    assert st == 200 and d["data_source"]["urls"] == js["urls"]["fx"] and d["frequency"] == "daily"
    st, lst = app.call("datasets")
    assert any(i["id"] == ds_id and i["online"] for i in lst["items"])
    st, job = app.call("run", {"config": dict(CFG, dataset=ds_id, method="naive", horizon="5")})
    assert st == 200, job
    done = _wait(app, job["id"])
    assert done["status"] == "done", done
    st, run = app.call("runs/" + done["run_id"])
    ms = run["manifest"]["data_source"]
    assert ms["id"] == "fx" and ms["fetched_utc"] == "2026-11-29T06:00:00Z" and ms["urls"] == js["urls"]["fx"]


def test_upload_live_refuses_without_source(app):
    st, j = app.call("upload_live", {"name": "x.tsf", "text": "@relation x\n@frequency daily\n@data\nA:1,2\n", "source": {"id": "fx", "urls": []}})
    assert st == 400 and "request URL" in j["error"]
    st, j = app.call("upload_live", {"name": "x.tsf", "text": "", "source": {}})
    assert st == 400


@pytest.mark.parametrize("url", ["http://127.0.0.1:8765/api/system", "http://localhost/", "http://10.1.2.3/a.csv", "http://192.168.0.1/",
                                 "http://169.254.169.254/latest/meta-data", "http://[::1]/", "http://0.0.0.0/", "http://100.64.0.1/",
                                 "http://2130706433/", "file:///etc/passwd", "ftp://example.org/a.csv", "http://user:pw@example.org/",
                                 "gopher://example.org/", "http://example.org:22/", "javascript:alert(1)", "http://printer.local/"])
def test_fetch_refuses_non_public_addresses(app, url):
    st, j = app.call("fetch", {"url": url})
    assert st in (400, 403), (url, st, j)


def test_netfetch_rules():
    assert check_url("https://raw.githubusercontent.com/a/b.csv") == ("https", "raw.githubusercontent.com", 443, "/a/b.csv")
    with pytest.raises(FetchError):
        resolve_public("127.0.0.1", 80)
    with pytest.raises(FetchError):
        resolve_public("::ffff:10.0.0.1", 80)
    assert resolve_public("8.8.8.8", 443) == ["8.8.8.8"]


def test_fetch_needs_the_token(app):
    st, _ = app.call("fetch", {"url": "https://example.org/"}, token="wrong")
    assert st == 403


# ------------------------------------------------------------------------------------------------ comparison add-on
def test_comparison_addon_is_off_by_default(app):
    st, sysinfo = app.call("system")
    assert st == 200 and sysinfo["settings"] == {"comparison_addon": False}
    st, s = app.call("settings")
    assert st == 200 and s["comparison_addon"] is False


def test_comparison_addon_is_saved_in_the_runs_folder(app):
    st, s = app.call("settings", {"comparison_addon": True})
    assert st == 200 and s["comparison_addon"] is True
    f = app.service.runs_dir / "_settings.json"
    assert json.loads(f.read_text(encoding="utf-8"))["comparison_addon"] is True
    assert app.call("system")[1]["settings"]["comparison_addon"] is True
    assert app.call("runs")[0] == 200                       # the settings file is not mistaken for a run
    st, _ = app.call("settings", {"comparison_addon": "yes"})
    assert st == 400
    st, _ = app.call("settings", {"unknown": 1})
    assert st == 400
    f.write_text("{ not json", encoding="utf-8")
    assert app.call("settings")[1]["comparison_addon"] is False
