# Forecast Studio interface (Phase F)

A workbench that runs in the browser and is open to this computer only. It calls the same core as the command line (`runner.run`);
every run made in the interface produces the same `manifest.json` and output files as a command-line run, so the results are reproducible.
The interface language is English.

## Starting

```powershell
.\ForecastStudio.bat                                   # double-click it in the project folder, or run it like this
.venv\Scripts\python.exe -m tsfstudio app              # the same thing; extra options: --port 8800 --no-browser
.venv\Scripts\python.exe -m tsfstudio app --data-dir D:\tsf --runs-dir D:\runs --uploads-dir D:\uploads
```

The default address is `http://127.0.0.1:8765/` (if it is busy, the next 10 ports are tried). To stop, press `Ctrl+C` in the command window or use
**Quit application** in the left column of the interface (it asks for two clicks). Folder defaults: data `data/tsf` (`$TSFSTUDIO_DATA_DIR`),
runs `runs/` (`$TSFSTUDIO_RUNS_DIR`), uploads `uploads/` (`$TSFSTUDIO_UPLOADS_DIR`).

**Windows package: C++ engine only.** The standalone Windows package (`packaging/README.md`) contains the C++ engine only
(with LightGBM; CatBoost is left out, its program alone is 317 MB) and the 28 catalogue datasets of at most 10 MB in `data\tsf`
(`packaging/make_dist.py` downloads them from their sources at build time). There the Model step shows only the engines that are
available (the C++ engine, and R if this computer has it) and chooses C++ by default. A model that no available engine offers is
not listed at all, in the Model step and in Learn (owner's decision, 29 Nov 2026): the ten Python-only deep and foundation models
and CatBoost do not appear, and there is no "need extra packages" fold. A source installation with all engines keeps the full list
(unavailable models folded away). For the Python and R engines, install from source (`README.md`). A source installation behaves like the package with `TSFSTUDIO_CPP_ONLY=1`. Without the Python engine's
libraries (statsforecast, catboost, lightgbm, scikit-learn) the app still starts: those methods are reported as
unavailable with the missing package, never as an error (`tests/test_cpp_only.py`).

## Flow

| Step | What you do | In the background |
|---|---|---|
| 1 Data | Choose a dataset from the list (the catalogue datasets present in the data folder and your uploads), upload a `.tsf`/`.xlsx` file, or fetch one from an **online source** (see below). The catalogue datasets not in the data folder (in the package: the 13 above 10 MB and the two M5 files) are folded away under **More datasets from the Monash archive (download)**: name, domain, frequency, series (if known), file size and a link to the dataset's source (its Zenodo record; for M5 this repository's `data-m5` GitHub release); download it, put the `.tsf` into the data folder (**Open data folder** opens it; its path is shown) and press **Refresh** | When chosen, frequency, horizon, number of series, length, share of missing and zero values, demand pattern (ADI/CV²) and sample series are extracted automatically |
| 2 Series features | Optional. For the dataset of step 1: tick the feature sets (Basic, catch22, tsfeatures; optionally the study's catch22 values) and press **Compute features**. Then a CSV download, the summary of every feature (folded), the values per series (folded) and the map of principal components: 2-D (choose the axes, optional loadings arrows) or 3-D (drag or arrow keys), coloured by a feature (the demand class by default), by the forecast error of a run on this dataset, or by the most accurate model per series; legend items bring a group to the front; scores download as CSV | One background job (it may run alongside a forecast run); the table is stored under `runs/_features/` and read again next time. The step is marked done in the rail once features are stored for the current choice. The C++ library computes catch22 and the heavy parts of tsfeatures, so the package needs no extra library |
| 3 Model | Choose one method (a single-choice list; with the comparison add-on: tick one or several for a **study**); each row has its own engine choice (Py / R / C++). Search box and filter chips (Available only, on by default; Py, R, C++; Suggested for this data). A "Suggested for &lt;dataset&gt;" group on top comes from the catalogue (the reference study's methods) and the demand profile (the Croston family when more than half of the profiled series are intermittent or lumpy) | Models whose engines are not installed are folded into "N models need extra packages". Keyboard: Up/Down between rows, Space chooses (ticks), Left/Right change the row's engine |
| 4 Settings | Purpose (**Test a method** / **Forecast the future**), horizon, lag, number of series, rounding to integers, missing values, measures, rolling origin, prediction intervals, model-specific parameters | Defaults are the values from the reference study (catalogue data) or the file header (uploads); a changed field is highlighted and one click returns it to the default. In a study every method runs with its own default model settings |
| 5 Run | Pre-run check (number of series, horizon, memory, time; for a study one row per model and the summed time), optional 8-series time measurement, start, cancel | A run (or study) longer than 15 minutes asks for a confirmation tick; it does not start if memory will not suffice. Progress is one progress bar ("model 2 of 5, series 40/111"); stage changes are announced to screen readers |
| 6 Results | Summary table, forecast diagnostics, sample-series chart (real dates on the first, cut-off and last ticks; readout by mouse, touch or Left/Right on the focused chart), error distribution, per-series error table, files with one line of explanation each, **Download all (.zip)** | Everything is read from the files under `runs/<run>/`. A forecast of the future shows the chart and files only (there is nothing to score) |

**Learn.** The link next to Past runs opens the Learn view: the browser edition's Learn tab in this app. A search box filters
the models and measures (by name, id or text); each model opens to its summary, how it works, when to use it, what to watch
for, the engines that run it here, its run time and numbered references; then the measures, the series features (demand
classes, basic features, catch22, tsfeatures, how to read the map) and the reference list with links and the **citation
verified** tag. Only the models an available engine offers are listed (in the package: the C++ engine's 48). The content comes
from `GET /api/learn`, built by `tsfstudio.app.learn.build_learn` from `models_info.py`, the same function that writes the
browser edition's `web/learn.json` (`tools/build_web_learn.py`).

**Margin note.** When you hover over (or focus with the keyboard) a model, a setting, a measure or a dataset, its explanation appears in the right column:
how it works, when to use it, what to watch out for, what each engine offers, run time, references. A click (or Enter/Space on a row) **pins**
that note: a "pinned: &lt;name&gt; · unpin" bar sits on top, and hovering or focusing other items only adds a short preview below it instead
of replacing it; "unpin" or Esc returns to hover notes (pinning and unpinning are announced to screen readers). Below 1180 px the note is a
bottom panel that can be collapsed, the step rail becomes a one-line sticky step bar above the sheet and the sheet uses the full width;
below 760 px the step bar shows only the step numbers. In the references, the **citation verified** tag appears only on citations that were matched against a bibliographic record page; the others
are marked **citation to be verified** (check them before publication).

**Comparison add-on (off by default).** The app is one model, one run: the Model step is a single-choice list and Past runs shows the
measures of the ticked runs side by side (mean or median, one bar chart; no ranks, tests or highlighted "best" cell). The researcher downloads
the forecasts and compares them where they like. The checkbox **Comparison add-on** at the top of Past runs turns on the multi-model tools
below: the checkbox model list with studies and the ranking block. The setting is kept in the runs folder, `runs/_settings.json`
(`{"comparison_addon": false}`; `GET/POST /api/settings`, also in `GET /api/system` under `settings`), so it is the same in every
browser on this computer and moves with the runs. `POST /api/study` and `GET /api/rank` work whether it is on or off.

**Studies (several models at once; comparison add-on).** Ticking more than one model in step 3 (Model) turns the run into a study: one server job (`POST /api/study`)
runs the (method, engine) pairs one after another with the same settings, with the same progress, cancel and one-job-at-a-time rules as a
single run. A model that fails is reported and the others still run. When the study finishes, Past runs opens with the comparison of its runs.
One ticked model is the usual single run (`POST /api/run`, unchanged).

**Past runs, comparison and ranking (the ranking is part of the comparison add-on).** The link in the left column lists all runs in the `runs/` folder (the lead shows only the folder name;
the full path is in its tooltip). Two or more ticked runs are shown side by side per measure (mean or median). For comparable runs (same
dataset, horizon, number of origins and series) `GET /api/rank?runs=a,b,c&metric=MASE&benchmark=<run>` wraps `tsfstudio.ranking`:

* each cell carries its position by **mean rank** over the series (1 = best; ties share the mean rank); the first place is bold, and only a
  *significant* leader is highlighted in yellow (Friedman test p < 0.05 and a lead larger than the Nemenyi critical difference for three or
  more runs; a Wilcoxon signed-rank test for two);
* a "relative to" select (default: the Seasonal naive run if one is ticked) adds the geometric mean of the per-series ratios of the chosen
  measure to the benchmark's (AvgRelMAE form; Davydenko & Fildes 2013);
* with three or more runs a critical-difference diagram (Demšar 2006) shows the mean ranks, the CD and bars joining runs that are not
  significantly different, with the Friedman p-value.
ME and Percent bias are ranked by their absolute value and coverage by its distance from the nominal level. Runs that are not comparable
get the reason instead of ranks.

**Forecast the future.** In Settings, *Forecast the future* fits the model on every observation and forecasts H steps beyond the data
(`RunConfig.mode = "future"`, `runner.prepare_future`). With prediction intervals (80% and 95% are ticked when you switch) the bounds are
split-conformal, calibrated on the model's errors over the last H observations (the same code as the test mode, `tsfstudio.intervals`);
bounds that fall on the wrong side of the forecast are moved to it and counted in the manifest. Outputs: `forecasts.csv/xlsx`,
`forecast_table.csv` (one row per series and step, with the date and the bounds), `intervals.csv`, `fallbacks.csv`, `manifest.json`
(`"mode": "future"`); no actuals or measures. Rolling origin is not available in this mode.

**External regressors.** The Data step shows whether the chosen dataset has a regressor file and offers **Add regressors** /
**Replace**: a CSV with a `date` column, an optional `series_name` column (empty = every series) and one column per regressor
(`tsfstudio/xreg.py`). It is checked against the data's frequency and kept next to an uploaded dataset
(`uploads/<name>.xreg.csv`) or in `uploads/_xreg/` for a catalogue dataset. *ARIMA with external regressors* (`arima_xreg`)
needs it; it must cover every training date and the forecast horizon. The manifest records the file and its SHA-256.

**Run report.** The files of a run include **Report (print / PDF)**: one HTML page with the run's settings, data, engine and
versions, the accuracy table, warnings, fallbacks and charts of the first series plus the best and the worst one
(`GET /api/runs/<id>/report`, `app/report.py`). It has no scripts and loads nothing from elsewhere; the browser prints it or saves it
as PDF.

**Queue.** While a run is going, **Add to queue** puts the next run (or study) in a queue of at most 20 jobs; each starts by itself
when the one before it ends, also when that one failed. The Run step lists the queue with **Remove** for each waiting job
(`GET /api/queue`; the queue is also part of `GET /api/system`).

## Design decisions and their rationale

* **Standard library only, instead of Streamlit.** No extra package installation is needed (one dependency fewer on an 8 GB machine and in a OneDrive folder); the interface could be
  tested automatically in a real browser. The price: more code. If wished, the same `service.py` can later be put behind a
  Streamlit/FastAPI layer.
* **A single concurrent run.** Because the machine is limited in memory and cores, runs never overlap: a second run is rejected
  (HTTP 409) unless it is sent with `"queue": true`, in which case it waits in the queue.
* **Reproducibility.** Every parameter that has a default is written explicitly to the manifest; parameters whose default is left to the library (e.g. CatBoost
  `iterations`) are not sent and do not appear in the manifest. Two runs that finish in the same second do not overwrite each other (the second gets `-2`).
* **Typeface.** Latin Modern (GUST Font License; `static/fonts/LICENSE-LatinModern.txt`) is served from files; no internet is needed.

## Security

The application binds to `127.0.0.1` only. Because another page in the browser can send requests to a local application too: (1) the `Host` header
may only be `127.0.0.1`/`localhost`/`[::1]` (against DNS rebinding); (2) every `/api` request must carry the random token generated at start-up; (3) the client never sends a file path: datasets are chosen by catalogue name or by `upload:<name>`, and downloads are
limited to the outputs recorded in the run's manifest; (4) uploads are limited to 400 MB, the uploaded file name is sanitised and an existing file is not overwritten.
These properties are tested in `tests/test_app_server.py`. When the server rejects the token (for example after the application was restarted), the page shows a persistent banner with **Reload page** instead of a passing message.

## Warnings for interpreting results

* **SMAPE** is a ratio in the range 0–2 (not a percentage); 0/0 cells are left out and counted in the "Excluded" column.
* **MAE, MASE and WAPE can reward zero forecasts on intermittent demand** (Hyndman, 2006). This is why *Share of zero forecasts* is
  shown in the forecast diagnostics; if more than half of the series received only 0 forecasts, a red warning is shown in addition. Do not trust such a table. For `car_parts` the cause is rounding
  to integers: the Croston family gives a flat demand rate (often below 0.5) and rounding turns it into 0. When an intermittent-demand
  method is chosen on a dataset whose rounding is on, the interface turns rounding off for you and says so explicitly; you can turn it back on.
* **Total bias** `(Σ forecast − Σ actual) / Σ actual` is a preliminary indicator. Inventory outcomes such as service level and stock cost are **not
  computed** in this version (see below).

## What this version does not include

Inventory simulation (service level, holding/shortage cost, bullwhip), additional measures (MSE, MAPE, RMSLE, MedAE, MdAPE; RMSSE and bias for intermittent demand),
WRMSSE, rolling origin, probabilistic forecast measures, deep models (PyTorch GluonTS) and optional mlforecast/Chronos-Bolt
methods. Which of them to add, and in what order, will be settled with the user.

## For further research (candidate reading list)

The aim of the project is to show the effect of forecasting models on inventory decisions beyond accuracy measures. The topics below are sources to be
read in that direction; **their citations have not been matched against record pages in this session, so verify them before use**:

1. The relation between forecast error and stock performance for intermittent demand: Syntetos & Boylan's work on SBA and inventory control; Teunter, Syntetos & Babai (2011, TSB; the citation is also marked "to be verified" in the interface).
2. Inconsistency of error measures on intermittent demand: Hyndman (2006, verified); Kolassa (2016) and Prestwich et al. (2014) on mean-based error measures.
3. Tail- and service-level-oriented evaluation: probabilistic measures such as pinball/CRPS, safety stock from quantile forecasts, and base-stock (order-up-to) policies.
4. WRMSSE and hierarchical reconciliation for M5 (Makridakis, Spiliotis, Assimakopoulos, 2022; the citation is in the README).

Open data and code: the Monash Forecasting Archive (Godahewa et al., 2021; verified) is the source of all datasets in this tool; Nixtla StatsForecast
(Apache-2.0) is the open-source implementation of the statistical methods in the Python engine; on the R side, the `forecast` package (Hyndman & Khandakar, 2008;
verified) and (not verified in this session) the `tsintermittent` package can serve as a separate reference implementation for intermittent-demand methods.

**Online source (live data; both editions).** Offered in the Data step only while the device is online (`navigator.onLine`); offline
the picker is hidden (this app shows a one-line note instead) and nothing else changes. A small fixed picker per source, no API explorer:

| Source | Request (example) | Frequency and gaps |
|---|---|---|
| ECB exchange rates via Frankfurter | `https://api.frankfurter.dev/v1/2024-11-29..2026-11-29?base=EUR&symbols=USD` | Daily business days made **calendar-daily**: a day without an ECB rate (weekend, TARGET holiday) keeps the last published rate, as the reference rate stays in force until the next one; forecast dates are true calendar days, default horizon 30 |
| CoinGecko (public API) | `https://api.coingecko.com/api/v3/coins/bitcoin/market_chart?vs_currency=usd&days=365&interval=daily` | Daily 00:00 UTC prices; the extra intraday point is dropped. The free tier serves only the last 365 days (more is refused with HTTP 401), so requests are capped at 365; HTTP 429 (or, in a browser, the blocked 429 answer) gives "wait a minute" |
| World Bank | `https://api.worldbank.org/v2/country/USA;DEU;TUR/indicator/NY.GDP.MKTP.KD.ZG?format=json&per_page=1000&date=1990:2026&page=1` (all pages) | Yearly, one series per country; empty leading/trailing years dropped, empty years inside are missing values |
| Eurostat (JSON-stat 2.0) | `https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_minr?coicop18=TOTAL&unit=RCH_A&geo=EU27_2020&geo=DE&sinceTimePeriod=2000&format=JSON&lang=EN` | Monthly, quarterly or yearly; one series per area; absent cells are missing values |
| CSV file from a web address | any `http(s)` address; pick the date column and one or more value columns | Frequency from the dates (or chosen); absent periods are missing values |

The code is one framework-free module, `static/shared/livedata.js` (`LiveData`: request URLs, fetching, parsers, `.tsf` writer, picker),
copied to `web/shared/` like the other shared files. The default horizon per frequency is daily 30, weekly 13, monthly 18, quarterly 8,
yearly 6. The fetched data is written as a `.tsf` whose comment header records the source, every request URL and the UTC fetch time
(*Download data (.tsf)* right after fetching). In this app it goes through the upload path (`POST /api/upload_live`): it lands in
`uploads/` with a sidecar `<name>.source.json` (source, URLs, fetch time, parameters, notes, SHA-256), the data detail shows "Data fetched
from X at T", and every run on it gets `"data_source": {...}` in `manifest.json` and in Results. A CSV address is first read by the
browser (works when its server allows CORS); otherwise `POST /api/fetch` fetches it on this computer: http/https only, no user:password,
public addresses only (loopback, private, link-local, CGNAT, multicast and reserved addresses are refused, also after each of at most 3
redirects; without a proxy the connection goes to the very address that was checked), at most 20 MB, 20 s timeout (`app/netfetch.py`).
The browser edition puts the `.tsf` and a `source.json` into the result zip and says "Data fetched from X at T" in Results.

## Shared look and vocabulary with the browser edition

The manuscript style of this app is the brand of both editions, and its terms are canonical (Measures, Excluded, Series features, Valid
series, nRMSE (mean), Percent bias, ...). Two framework-free files hold what both editions share:

* `static/shared/tokens.css`: colour, spacing and type tokens, light and dark (custom properties only);
* `static/shared/format.js`: `TsfFormat` (number formats with a true minus sign, the per-measure formatter `fmtM`, a per-column
  formatter, ISO dates, durations, metric display names and units). It works in a page and in a Web Worker (`importScripts`). Its metric
  table is generated from `models_info.METRICS_INFO`.

`static/shared/livedata.js` (online sources) is shared the same way. `python tools/sync_shared_ui.py` regenerates the metric table and copies the files to `web/shared/` (the browser edition loads them from
there); `--check` only reports. `tests/test_app_shared_ui.py` fails if the copies differ or the table is stale. Edit only the copies under
`src/tsfstudio/app/static/shared/`.

## File layout

```
src/tsfstudio/app/
  server.py        HTTP layer based on http.server (the security checks are here)
  service.py       business logic: catalogue, pre-run check, job management, reading results, upload
  models_info.py   model/parameter/measure/reference schema (checked by tests against the engines' real keys)
  learn.py         Learn content (models, measures, series features, references) for /api/learn and web/learn.json
  netfetch.py      server-side fetch of a public CSV address (online source fallback; SSRF rules)
  static/          index.html, app.css, app.js (dependency-free), fonts/, shared/ (tokens.css, format.js, livedata.js; see above)
tools/sync_shared_ui.py   copies static/shared/ to web/shared/ and generates format.js's metric table
tests/test_app_models_info.py, tests/test_app_server.py, tests/test_app_study_rank.py (studies, ranking, future runs, zip),
tests/test_app_shared_ui.py, tests/test_runner_future.py, tests/test_app_livedata.py (online sources on saved responses in
tests/fixtures/live/, upload_live and data_source, /api/fetch refusals, the add-on setting)
```

If something goes wrong, details are written to `runs/_app_errors.log`; setting the environment variable `TSFSTUDIO_APP_LOG=1` prints every HTTP request to the command
window.
