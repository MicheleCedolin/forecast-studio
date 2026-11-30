# Validation

Every computation of Forecast Studio is compared with a reference implementation on real data, and the comparisons
are tests (`tests/`, run on every push by `.github/workflows/tests.yml` on Ubuntu 24.04). In this edition the
references are **stored outputs** in `tests/golden/`: R's (the study's own R runs and R `forecast` 9.0.2 / R 4.6.2)
and the Python engine's (statsforecast 2.1.1, LightGBM 4.7.0, CatBoost 1.2.10, the numpy ports of R's code). No R
or Python forecasting library is needed to run the checks.

The live comparisons (the `golden` command, `tests/test_r_engine_live.py`, `tests/test_golden_python.py`,
`tools/compare_engines.py`) and the R scripts that produced the R fixtures (`tools/r_reference/`) are kept with the
Python and R engines in the `python-edition` branch, together with the earlier version of this document, which also
records how the Python and R engines compared with the study's R results.

## 0. Tolerance policy

Every comparison of a port with its reference uses one of four tiers. The tier follows from how the two computations
differ, never from how close they happened to come. A test states its tier in its docstring and uses that tier's bound.

| Tier | When | Bound on the relative difference of forecasts |
|:--|:--|:--|
| A. Same arithmetic | closed forms and fixed recursions: naive family, theta, STL, loess, tslm, the measures, catch22, WebAssembly against native for these | ≤ 1e-12 (most are bit for bit) |
| B. Same optimiser | the reference's optimiser is ported line by line (R's Nelder-Mead, L-BFGS-B, BFGS; statsforecast's routines): ETS, ARIMA, TBATS/BATS, DHR, bagged ETS, thief, MAPA | ≤ 1e-10 (1e-9 where the docstring explains a longer chain, e.g. many refits) |
| C. Different stopping rule or summation order | the same model fitted by a different minimiser or with a different reduction order: SES/Theta (Brent, xatol 1e-10) against scipy, nnetar across C libraries | ≤ 1e-6 |
| D. Different implementation | the reference library implements the method differently: forecasts are not compared | model choice, fallback count and mean MASE within 1 % |

Rules:

* **Validated tool chains.** Tiers A and B hold for the tool chains the references were checked on: Windows with MinGW-w64
  GCC (WinLibs / MSYS2 UCRT64, as `cpp/build.ps1` and the Windows CI job use) and Ubuntu 24.04 with GCC 13 / glibc 2.39
  (the Linux CI job is pinned to it). A newer compiler or C library can move the last bits of `exp`, `log` or `hypot`;
  on ubuntu-latest (GCC 15) 19 checks differed at 1e-12 to 1e-9.
* **No global loosening.** When a single series cannot meet its tier on some platform, the test names that series and
  platform in a dictionary with the reason next to it (example: `TEMPORAL_LIBM_SENSITIVE` in `tests/test_cpp_engine.py`,
  section 5 below), gives it the next tier's bound, and keeps the tier bound for every other series.
* **A failure on a new tool chain is investigated before it is accepted.** Find the first diverging step (usually an
  optimiser accepting a different trial point). Accept a named exception only if the cause is the C library or compiler
  and not the port, and record it here.

## 1. Measures — against the user's real R outputs
For NN5 weekly (111 series, training 105, horizon 8) and NN5 daily (111 series, training 735, horizon 56), the user's
R error files (`smape, msmape, mase, mae, rmse`; per series) against `tsfstudio.metrics`:

* 11 models × 5 metrics × 111 series: largest relative difference **≈5×10⁻¹⁵** (machine precision).
* `MAE, RMSE, WAPE, NRMSE_mean, NRMSE_range` and `sMAPE` (×100) in the extended summary file, over 23 model/data pairs:
  **≈5×10⁻¹⁶**.
* MASE lag: weekly 52 (from 365.25/7), daily 7.

Automated test: `tests/test_golden_nn5.py` (`tests/golden/nn5_weekly/` and `nn5_daily/`: training data, actuals, the study's R
forecasts and R error files). `tests/test_metrics.py` checks every measure on hand-computed examples.

## 2. C++ engine — against stored R output
`tests/test_cpp_engine.py` runs each method of tsfcore and compares it series by series with R:

| Fixture | Content | Methods checked |
|---|---|---|
| `tests/golden/nn5_*/forecasts_*` | the study's R forecasts | ets, arima, dhr_arima, tbats, pooled_regression |
| `tests/golden/nn5_*/r_m4_*` | the official M4 benchmark code in R | naive2, comb_shd (`tests/test_golden_m4_benchmarks.py` too) |
| `tests/golden/nn5_*/r_stlf_*`, `r_bagged_ets*`, `r_ets_*`, `r_dhr_k3` | R `forecast` 9.0.2 | stl_ets, stl_arima, bagged_ets (default and n_boot / seed), holt_ets, holt_winters (A and M), dhr_arima K = 3 |
| `tests/golden/r_small/` | `ets()` on 60 series of 3–12 observations | R's small-sample branch (ets, holt_ets) |
| `tests/golden/r_temporal/` | thief 0.3 and MAPA 2.1.0 | thief, mapa |
| `tests/golden/r_loess/` | `loess()`, `bld.mbb.bootstrap()`, `baggedETS()` on non-seasonal series | the loess port, the bootstrap, non-seasonal bagged_ets |
| `tests/golden/r_svd/` | `svd(xreg)` of R | the LAPACK port behind dhr_arima's Fourier regressors |

Auto ETS, auto ARIMA and TBATS select the same model as R on all NN5 series; most forecasts agree to 1e-10 or better.
`cpp/README.md` lists every method, the data and the remaining differences.

**Naive2 and Comb S-H-D** (R 4.6.2, forecast 9.0.2, the official M4 benchmark code: SeasonalityTest, `decompose`,
`naive`, `ses`, `holt`, `holt(damped = TRUE)`): the seasonality test agrees with R on 222/222 series and Naive2 is
identical to machine precision. Comb S-H-D fits Holt by least squares; its in-sample error is lower than or equal to
R's on every one of the 444 fits (R's Nelder-Mead stops before the optimum, by up to 7.8%), so the check is at
decision level: mean SMAPE and MASE within 1% of R's.

## 3. C++ engine — against stored outputs of the Python engine
The statsforecast ports (theta family, CES, MSTL, MFLES and its Lasso, intermittent demand, simple benchmarks), the
LightGBM and CatBoost bridges and the numpy ports of R's code (STL, the R random number generator and moving-block
bootstrap, SES / Theta, Holt) were checked against the Python engine. Its outputs are stored in
`tests/golden/python_engine/`:

* `reference.npz`: arrays compared with a tolerance (SES / Theta forecasts, theta-family, CES and MFLES forecasts, the
  MSTL decomposition, Lasso fits, intermittent-demand forecasts, forecasts with non-default settings, Holt's best
  in-sample error, pooled regression with collinear lags, CatBoost);
* `reference_hashes.json`: the SHA-256 of results that must be identical bit for bit (simple benchmarks, STL
  decompositions, bootstrap samples, LightGBM forecasts and the LightGBM version they were made with);
* `make_reference.py`: the script that wrote both, run once in the `python-edition` branch (commit f851842).

Inputs drawn from a random generator are rebuilt in the test by the same code. The LightGBM checks run only when the
lightgbm package of the reference version (4.7.0) provides `lib_lightgbm`; the CatBoost check only when the CatBoost
programs are in `third_party/catboost`. CI installs neither, so these are skipped there.

## 4. Series features
`tests/test_features.py` compares catch22 with the study's Rcatch22 values (`tests/golden/catch22/`, including the
study's FFT variant) and `tests/test_tsfeat.py` the tsfeatures port with the study's stored R `tsfeatures` values (`tests/golden/tsfeatures/`).

## 5. Platform-specific tolerance: thief / mapa against the Windows-R reference
`test_temporal_aggregation_reproduces_r` keeps its 1e-12 bound for every series on Windows, where `tests/golden/r_temporal`
was made. On other platforms one quarterly series (row 3) only has to be within 1e-5; the observed differences on
Linux/glibc are 1.4e-6 (thief) and 1.2e-6 (mapa). The series' ETS(M,N,A) fit has alpha and gamma near their lower
bounds; for some Nelder-Mead trial points R_cpolyroot's root of modulus 1 lands on the admissibility cut-off of
1 + 1e-10, so whether the point is accepted depends on the last bit of the C library's `hypot()`. With a Windows-like
`hypot` the series matches to 1.3e-15. The evidence is in the comment above `TEMPORAL_LIBM_SENSITIVE` in
`tests/test_cpp_engine.py`. All other series keep 1e-12 on every platform. More generally, bit-identity claims hold on
the platforms they were measured on (Windows with GCC/WinLibs, Ubuntu 24.04 with GCC 13); `cpp/README.md` explains why.

## 6. Open
* The run-time priors of the estimate come from a single run on a single machine (rough guide).
* Of the further metrics in the user's files (`MSE, MAPE, RMSLE, MedAE, MdAPE, NRMSE_IQR, MASE summary`), `MSE`,
  `MAPE`, `RMSLE` and `MedAE` are in the module (`EXTRA_METRICS` in `src/tsfstudio/metrics.py`; see `docs/METRICS.md`);
  `MdAPE` and `NRMSE_IQR` are not.
