# Changelog

What changed for users in each release, newest first. The full notes of a release are in
`packaging/RELEASE_NOTES_<version>.md`. This file covers the `main` branch (desktop and browser editions); the edition
with the Python and R engines is in the `python-edition` branch.

## Versions

- **Forecast Studio** has one version, `X.Y.Z`, in `pyproject.toml` and `src/tsfstudio/__init__.py` (always equal). A
  release has the tag `vX.Y.Z` and an entry here. Until 1.0.0, Y goes up for new features or changed behaviour
  (including forecasts that change on purpose) and Z for fixes. A fix that changes forecasts says so, so that older
  results can be run again.
- **tsfcore**, the C++ core, has its own version (`tsf_version()` in `cpp/src/capi.cpp`), and each release below names
  the core it contains. From 0.2.0 on, the core's version goes up before a release whenever its methods, its forecasts
  or its C functions have changed since the previous release. Before that it was not raised with every change: it has
  been 0.4.0 since 22 November 2026, while methods were still being added. For results made with development builds,
  the core version alone therefore does not identify the code; use the commit as well.
- **The browser page** is published from `main` whenever its files change, between releases too. The link "this
  version" at the end of the page leads to the exact commit.
- **The Microsoft Store package** adds a fourth number, always 0 (0.2.0 becomes 0.2.0.0), and every upload to the Store
  needs a higher version.
- The `manifest.json` of a desktop run records the Forecast Studio version and the version of the engine. To cite
  results, give the release (or the commit) you used.

## Unreleased (browser page)

### Added
- The browser page can be installed as an app on phones, tablets and computers (PWA): "Install as an app" on Android,
  Chrome and Edge, "Add to Home Screen" from Safari's Share menu on iPhone and iPad. Installed, it opens from the home
  screen in its own window and works without an internet connection (the engine, the page and the Learn texts are kept
  on the device; an example dataset once it has been used). A new release is downloaded in the background and offered
  with a "Reload" notice. Forecasts are unchanged.
- A test run now also runs seasonal naive on the same series and reports the relative MASE (the method's mean MASE over
  seasonal naive's), so that a result reads against a simple benchmark.
- A test run with 10 series or more now also computes 80% and 95% prediction intervals and reports their coverage, MSIS and
  weighted quantile loss; a forecast of the future already had the intervals. The run takes about twice as long.
- "Round forecasts to whole numbers" is now a visible switch under Model and settings. It starts on for the example
  datasets whose values are counts (as before) and off for other files. When at least a fifth of the rounded forecasts are
  0 in every period, the results say so, since a demand rate below 0.5 per period rounds to 0.
- When the series limit was set automatically (blank "Series to run"), the results say how many series ran out of how
  many and how long all of them would take.

### Changed
- The page says what it is for under its title.
- The summary of a test run shows the main measures (MASE, WAPE, SMAPE, percent bias and, with intervals, coverage); a
  button shows all of them.
- The MASE text in Learn (both editions) says what "below 1" compares with: the one-step seasonal-naive error on the
  training data.
- The engine notes of SES and Theta (desktop edition) now say that the C++ engine reproduces the Python engine's fit, not
  R's ses() and thetaf(); R's forecasts can differ noticeably on some series. Forecasts are unchanged.

## 0.3.0 (2026-12-08)

Contains tsfcore 0.5.0. With every setting left at its default, the forecasts of 0.2.0 are unchanged. The settings below are in the desktop edition and, for the methods the
browser page runs (all but the global ones), on the browser page too.

### Added
- Croston (classic) and Croston–SBA take the smoothing value `alpha` (0.1 before, and still the default); the SBA
  correction factor follows it (1 − alpha/2). Croston (optimised) takes the two ends of its search interval,
  `alpha_min` and `alpha_max` (0.1 and 0.3 as before). With the defaults the forecasts are unchanged, bit for bit.
- ETS takes the form of each component: error (Z, A, M), trend (Z, N, A), seasonality (Z, N, A, M) and damped trend
  (automatic, yes, no), as R's `ets(model = , damped = )`. Z and automatic, the defaults, select by the information
  criterion as before.
- Auto ARIMA takes two switches, seasonal terms (yes / no) and the log transformation that the reference study tries
  first (yes / no), and the largest non-seasonal orders of the search, `max_p` and `max_q` (5 and 5 as before).
- TSLM can be fitted without the time trend or without the seasonal dummies, and StructTS takes the model type (local
  level, local linear trend, basic structural model); the defaults are unchanged.
- CatBoost takes the number of trees, the learning rate and the tree depth; left empty, CatBoost's defaults apply as
  before. With each setting the forecasts equal those of the catboost Python package bit for bit.
- The settings of ETS, NNAR, auto ARIMA, TSLM and StructTS are checked against R's forecast package (`tests/golden/r_settings`).
- SES takes a fixed `alpha`; left empty, alpha is estimated for each series as before.
- NNAR takes the number of lagged inputs `p` and the number of hidden units `size`; left empty, both follow R's rules as
  before.
- Every setting of a method now explains what a larger or smaller value does, and numeric settings show the range
  usually used in practice next to the range the engine accepts.
- The Excel template has a third example series, `example_spare_part` (intermittent demand), and states the rule that a
  period without demand is written as 0, while an empty cell is a missing value.

- The browser page has a "Method settings" section under the method list, with the same settings, explanations and
  ranges as the desktop edition. A run with changed settings shows them next to the method's name; untouched, a method
  runs exactly as before.

### Changed
- Interface refinements in both editions after a review: keyboard focus is visible on the segmented controls, field
  borders have more contrast, and on the browser page wide tables keep their first column and show that they scroll,
  the file button, error messages and the method settings follow the page's style, and touch targets are larger.
- The data sheets of the Excel template are named `Data_Long` and `Data_Wide`. Workbooks made from the earlier template
  (sheets `Veri_Uzun` and `Veri_Genis`) are still read, in the desktop edition and on the browser page.
- The messages of the Excel conversion are in English only; the `--lang` option of `tsfstudio excel` is removed.

## 0.2.0 (2026-12-02)

Contains tsfcore 0.4.0.

### Added
- The C++ core (tsfcore) and its engine, the only one in the app. It offers 44 local methods (6 of them for intermittent
  demand); the desktop edition also has 5 global ones: pooled regression, three kinds of LightGBM and CatBoost. LightGBM
  and CatBoost use their own libraries or programs. The Windows package offers 48 of these 49 methods; CatBoost needs a
  source installation.
- The browser edition, which runs the 44 local methods on the user's own device.
- Series features (catch22, tsfeatures, demand class, Box-Cox lambda) with a 2-D and 3-D map.
- Learn: the models, measures and features explained, with references.
- Forecasts beyond the end of the data, prediction intervals and rolling-origin evaluation.
- Live data from open sources.
- Desktop: a printable run report, a run queue, and an optional add-on that compares several methods (off by default).
- Command line: hierarchical reconciliation (`reconcile`).
- 28 catalogue datasets in the Windows package.
- `CITATION.cff`: how to cite Forecast Studio (on GitHub, "Cite this repository").
- `NOTICE` names the third-party code, fonts and data. The licence texts are in `licenses/`, in the Windows packages and
  on the browser page.

### Changed
- The Windows package contains only the C++ engine, and its zip is about 75 MB (224 MB before). The Python and R engines
  and the research commands moved to the `python-edition` branch.

## 0.1.1 (2026-11-22)

Python engine, and the R engine if R is installed; no tsfcore. Its download and its tag were removed from GitHub on
2026-12-03; the Python and R engines are in the `python-edition` branch.

### Fixed
- **Changes forecasts:** the Holt fit used by Comb S-H-D could stop at a poor solution. Run Comb S-H-D results made with
  0.1.0 again.
- Bootstrap ranking: tied methods share the probabilities of being first and in the top k.

### Added
- Dark mode, the configuration of each run, details of fallback forecasts, and better keyboard and screen-reader use.

## 0.1.0 (2026-11-22)

First Windows package: Python engine, and the R engine if R is installed; no tsfcore. Its download was removed from
GitHub on 2026-12-01 and its tag on 2026-12-03. Results made with it need the Holt fix above.
