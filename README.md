# Forecast Studio

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24748637.svg)](https://doi.org/10.5281/zenodo.24748637)

Forecast Studio comes in two editions:

- **Desktop:** the Windows application from the [Microsoft Store](https://apps.microsoft.com/detail/9MZMK7995VGT)
  or the [releases page](https://github.com/MicheleCedolin/forecast-studio/releases),
  or the same application run from source on Windows, Linux or macOS (`src/`).
- **Mobile/Browser:** <https://michelecedolin.com/forecast-studio>, a page that runs in any modern browser on a phone,
  tablet or computer (`web/`).

Both run forecasting methods on collections of time series in the Monash `.tsf` format and report the same error
measures for every method. Both compute with the same C++ library, **tsfcore** (`cpp/`): ports of R `forecast`
(ETS, auto ARIMA, TBATS, BATS, STL, bagged ETS, thief, MAPA, …) and of statsforecast models, each checked series by
series against its reference.

The full research edition with the Python and R engines, ranking-reliability analyses and cluster scripts is kept in
the `python-edition` branch.

## Desktop edition

A local application: a small Python server (reachable from this computer only) with an interface in the browser
(`docs/APP.md`). It runs all 49 methods of the C++ engine (44 local, 5 global: pooled regression, LightGBM in three
forms and CatBoost) on multiple CPU threads.

- **Data:** the catalogue datasets (28 bundled in the package), your own `.tsf` or Excel file, or live data from
  open sources (ECB exchange rates, CoinGecko, World Bank, Eurostat, a CSV address).
- **Series features:** catch22, R `tsfeatures` (as called in the study), the demand class (ADI / CV²) and the Box-Cox λ,
  with a 2-D / 3-D map of principal components coloured by a feature, by the error or by the best method.
- **Model and settings:** every method with its explanation and references, an estimate and a pre-run check;
  a test split or **Forecast the future** (forecasts beyond the end of the data), rolling-origin evaluation and
  split-conformal **prediction intervals** (Coverage, MSIS, WQL).
- **Results:** measures per series and summarised, charts, and a zip of every output file. **Past runs** keeps the
  history; the **comparison add-on** runs several methods as one study and ranks them (Friedman and Nemenyi tests,
  AvgRelMAE, OWA, bootstrap rank stability; `src/tsfstudio/ranking.py`). Every run has a one-page **report**
  (settings, accuracy, warnings, charts) that the browser prints or saves as PDF.
- **Queue:** while a run is going, further runs can be queued; they start one after another.
- **Hierarchical reconciliation** (command line): `python -m tsfstudio reconcile --levels state_id,store_id ...`
  builds the hierarchy from attribute columns, forecasts every level with one method and reconciles the forecasts
  (bottom-up, top-down, OLS, structural WLS, MinT shrink), with the measures per level (`src/tsfstudio/hierarchy.py`).
- **Learn:** every model, measure and series feature explained, with references.

**Get it.** Windows: install it from the
[Microsoft Store](https://apps.microsoft.com/detail/9MZMK7995VGT) (signed by Microsoft, updates itself), or download
`ForecastStudio-<version>-win64.zip` from the releases page, unzip it and double-click `ForecastStudio.exe`. Neither
needs a Python installation (`packaging/README.md` describes how the packages are built).
From source (Python ≥ 3.10):

```bash
python -m venv .venv && . .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"                               # optional: ".[lightgbm,dev]" for the LightGBM methods
bash cpp/build.sh                                     # the C++ engine (Windows: cpp\build.ps1, MinGW-w64 GCC)
python -m tsfstudio engines                           # is the engine available here?
python -m tsfstudio app                               # the interface: http://127.0.0.1:8765/
```

On Windows `scripts\windows\setup_native.ps1` does these steps, and `ForecastStudio.bat` starts the app.

**Command line** (the same commands work with `ForecastStudio.exe` in the package):

```bash
python -m tsfstudio run --dataset nn5_weekly --method ets
python -m tsfstudio run --dataset nn5_daily --task global --method lightgbm --lag 21
python -m tsfstudio estimate --dataset m4_monthly --method arima      # time and memory estimate before a long run
python -m tsfstudio doctor                                            # environment check, every method tried once
```

Other commands: `data-check`, `index`, `hash`, `template`, `convert`. A run writes
`runs/<data>__cpp-<method>__<time>/` with `forecasts.csv`, `test_actuals.csv`, `errors_per_series.csv`, `summary.csv`,
`metrics.xlsx`, `fallbacks.csv` and a `manifest.json` that records the configuration, seed, software versions, the
SHA-256 of the data file, skipped series and fallback counts.

## Mobile/Browser edition

<https://michelecedolin.com/forecast-studio>: tsfcore compiled to WebAssembly (`web/`). The page runs the 44 local
methods of the C++ engine on the example datasets or on a `.tsf` file of the user's; the data never leaves the device.
It has the same measures, series features, live data sources and Learn texts as the desktop edition
(`tools/build_web_learn.py` and `tools/sync_shared_ui.py` keep the shared parts in step). `.github/workflows/pages.yml`
builds the WebAssembly module and publishes the page with GitHub Pages; `cpp/build_wasm.ps1` is the same build on Windows.

The page is an installable web app (PWA): on Android, Chrome or Edge it offers "Install as an app"; on iPhone and iPad
it is added with Safari's Share, "Add to Home Screen". Installed, it opens in its own window and works offline: the
service worker (`web/sw.js`, `web/pwa.js`) keeps the page and the engine on the device, and each example dataset once
it has been used. The precache list is written at publication (`tools/build_web_sw.py`); the icons come from
`packaging/assets/make_icons.py`. The manifest (`web/manifest.webmanifest`) is also what PWABuilder needs to package
the page for Google Play or the App Store.

## Shared core: tsfcore (`cpp/`)

A C++17 library with a plain C interface: the forecasting methods, the error measures, the `.tsf` reader and the
series features. It is built as `tsfcore.dll` / `tsfcore.so` for the desktop edition (`cpp/build.ps1`, `cpp/build.sh`)
and as `tsfcore.wasm` for the browser (`cpp/build_wasm.ps1`, the Pages workflow). LightGBM and CatBoost are driven
through their own C library and programs. `cpp/README.md` lists every method and how it was checked.

## Datasets

The catalogue `src/tsfstudio/data/catalog.yaml` gives each dataset's file name, byte size, lag, horizon, the methods
used in the study and where to download it: the dataset's own Zenodo record in the Monash archive (Godahewa et al.,
2021), checked by file name and byte size; `sample.tsf` comes from the archive's GitHub, and the two M5 files, built in
this project with `tools/m5/build_m5_tsf.py`, are assets of this repository's
[`data-m5` release](https://github.com/MicheleCedolin/forecast-studio/releases/tag/data-m5). The interface shows the
link of every dataset that is not on the computer yet.

- **Bundled:** the Windows package ships the 28 catalogue datasets of at most 10 MB (about 36 MB) in its `data\tsf`.
  From source, `python tools/fetch_datasets.py --dest data/tsf` downloads the same 28, with their sizes checked.
- **Folder:** the app reads `data/tsf/`, or the folder in `TSFSTUDIO_DATA_DIR`; `python -m tsfstudio data-check`
  compares it with the catalogue.
- **Browser examples:** `web/data/` holds nine small datasets for the browser page.
- **Excel input:** `python -m tsfstudio template template.xlsx` writes a template and
  `python -m tsfstudio convert mydata.xlsx mydata.tsf --fill-gaps` converts a filled one (long or wide format; errors
  are reported with their cell address).

## Validation

Every port is compared with its reference implementation on real data, and the comparisons are tests
(`tests/`, run on every push by `.github/workflows/tests.yml`):

- **Measures:** against the study's R error files, to machine precision.
- **C++ engine:** each method series by series against stored R `forecast` 9.0.2 output and stored outputs of the
  Python engine (statsforecast 2.1.1, LightGBM, CatBoost) in `tests/golden/`. For example, auto ETS, auto ARIMA and
  TBATS select the same model as R on all NN5 series. Methods, data and differences are listed in `cpp/README.md`;
  the checks are in `tests/test_cpp_engine.py`.
- **Series features:** catch22 and tsfeatures against the study's R values.

`docs/VALIDATION.md` describes the stored-reference checks. The live comparisons with R and the Python engine (and
the R scripts that made the references) are in the `python-edition` branch.

## Documentation

| File | Content |
|:--|:--|
| `docs/APP.md` | the desktop interface: use, security, limits |
| `docs/METRICS.md` | definitions of the measures, differences from the original R code |
| `docs/VALIDATION.md` | the reference tests: what is compared, how, results |
| `cpp/README.md` | tsfcore: build, every ported method and its check |
| `packaging/README.md` | how the Windows package is built |
| `CHANGELOG.md` | what changed in each release; how versions are numbered |
| `docs/CODE_SIGNING_POLICY.md` | code signing: the Windows zip is unsigned, the Store edition is signed by Microsoft |
| `docs/PRIVACY.md` | privacy: no data collection; network requests only for the live data a user chooses |

## Repository layout

```
src/tsfstudio/         desktop edition (Python)
  tsf/                 Monash .tsf reader and writer
  catalog.py, data/    dataset catalogue
  metrics.py, intervals.py, wrmsse.py      error measures, conformal intervals, WRMSSE
  features.py, tsfeat.py, rstats.py        series features (catch22, tsfeatures, demand class)
  engines/             cpp_engine.py (tsfcore via ctypes), registry.py
  runner.py            split, missing values, engine call, measures, outputs, manifest
  ranking.py           rankings of the comparison add-on
  app/                 desktop interface: server, service, models_info.py, static/
  cli.py               command line
web/                   mobile/browser edition (WebAssembly page)
cpp/                   tsfcore: sources, build scripts (native and WebAssembly), README
packaging/             the Windows package (PyInstaller)
tools/                 catalogue, dataset download, shared-UI and Learn generators, M5 file builder
scripts/windows/       Windows set-up and launcher
tests/                 unit, golden and engine-agreement tests
```

## Licence and citation

Forecast Studio is open source under the GNU General Public License, version 3 or later (`LICENSE`). Parts of it are
translated or adapted from other open-source projects: `NOTICE` names each one, its licence and the files concerned,
and `licenses/` holds the licence texts. If you use a method in published work, please also cite the original
software and papers (below and in the application's Learn view). A software paper describing Forecast
Studio is in preparation; until it is published, please cite the repository and the release you used
(`CITATION.cff`; on GitHub, "Cite this repository"). The releases are archived at Zenodo:
<https://doi.org/10.5281/zenodo.24748637> always leads to the newest one, and each release has a DOI of its own there.

## References

- Godahewa, R., Bergmeir, C., Webb, G. I., Hyndman, R. J., Montero-Manso, P. (2021). Monash Time Series Forecasting Archive. NeurIPS Datasets and Benchmarks.
- Hyndman, R. J., Khandakar, Y. (2008). Automatic time series forecasting: the forecast package for R. Journal of Statistical Software, 27(3).
- Hyndman, R. J., Koehler, A. B. (2006). Another look at measures of forecast accuracy. International Journal of Forecasting, 22(4).
- Makridakis, S., Spiliotis, E., Assimakopoulos, V. (2022). M5 accuracy competition: Results, findings, and conclusions. International Journal of Forecasting, 38(4).

Software and methods that parts of the code come from or use:

- R Core Team. R: A language and environment for statistical computing. R Foundation for Statistical Computing. https://www.r-project.org
- Garza, A., Mergenthaler Canseco, M., Challú, C., Olivares, K. G. (2022). StatsForecast: Lightning fast forecasting with statistical and econometric models. PyCon US. https://github.com/Nixtla/statsforecast
- Athanasopoulos, G., Hyndman, R. J., Kourentzes, N., Petropoulos, F. (2017). Forecasting with temporal hierarchies. European Journal of Operational Research, 262(1). (R package thief)
- Kourentzes, N., Petropoulos, F., Trapero, J. R. (2014). Improving forecasting by estimating time series structural components across multiple frequencies. International Journal of Forecasting, 30(2). (R package MAPA)
- Venables, W. N., Ripley, B. D. (2002). Modern Applied Statistics with S, 4th ed. Springer. (R package nnet)
- Zeileis, A., Grothendieck, G. (2005). zoo: S3 infrastructure for regular and irregular time series. Journal of Statistical Software, 14(6).
- Lubba, C. H., Sethi, S. S., Knaute, P., Schultz, S. R., Fulcher, B. D., Jones, N. S. (2019). catch22: CAnonical Time-series CHaracteristics. Data Mining and Knowledge Discovery, 33.
- Hyndman, R. J., Kang, Y., Montero-Manso, P., O'Hara-Wild, M., Talagala, T., Wang, E., Yang, Y. tsfeatures: Time series feature extraction. R package. https://cran.r-project.org/package=tsfeatures
- The R packages fracdiff, urca and tseries: authors, licences and the parts used are in `NOTICE`.
- Goerg, G. M. (2013). Forecastable component analysis. ICML, PMLR 28(2). (spectral entropy)
- Ke, G., et al. (2017). LightGBM: A highly efficient gradient boosting decision tree. NeurIPS, 30.
- Prokhorenkova, L., et al. (2018). CatBoost: Unbiased boosting with categorical features. NeurIPS, 31.
- Anderson, E., et al. (1999). LAPACK Users' Guide, 3rd ed. SIAM.
- Harris, C. R., et al. (2020). Array programming with NumPy. Nature, 585.
- Virtanen, P., et al. (2020). SciPy 1.0: Fundamental algorithms for scientific computing in Python. Nature Methods, 17.
- Pedregosa, F., et al. (2011). Scikit-learn: Machine learning in Python. Journal of Machine Learning Research, 12.
- Seabold, S., Perktold, J. (2010). statsmodels: Econometric and statistical modeling with Python. Proceedings of the 9th Python in Science Conference.
