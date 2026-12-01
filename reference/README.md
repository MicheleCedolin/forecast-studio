# Code of the Monash archive study

These files come from **TSForecasting** (https://github.com/rakshitha123/TSForecasting) by Rakshitha Godahewa, Christoph
Bergmeir, Geoffrey I. Webb, Rob J. Hyndman and Pablo Montero-Manso, licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Please cite: Godahewa, R., Bergmeir, C., Webb, G. I.,
Hyndman, R. J., Montero-Manso, P. (2021). Monash Time Series Forecasting Archive. *NeurIPS Datasets and Benchmarks*.

Compared with TSForecasting's `master` branch on 1 December 2026.

**Unchanged (11 files, byte for byte):** `experiments/deep_learning_experiments.py`, `experiments/feature_experiments.R`,
`experiments/feature_functions.R`, `experiments/forecastingdata_python.ipynb`, `models/global_models.R`,
`models/local_univariate_models.R`, `utils/data_loader.R`, `utils/data_loader.py`, `utils/global_model_helper.R`,
`utils/error_calc_helper_original.R` (upstream name `error_calc_helper.R`) and `utils/error_calculator_original.R`
(upstream name `error_calculator.R`).

**Changed for this project (8 files):**

| File | Change |
|:--|:--|
| `experiments/fixed_horizon.R`, `experiments/rolling_origin.R` | `BASE_DIR` (the folder path) |
| `experiments/fixed_horizon_functions_original.R` | a `BASE_DIR` line added to upstream's `fixed_horizon_functions.R` |
| `experiments/fixed_horizon_functions.R` | `BASE_DIR`; the way forecasts are collected and saved |
| `utils/error_calc_helper.R` | the way the script takes its arguments, including when it is run interactively |
| `utils/error_calculator.R`, `utils/error_calculator_full.R`, `utils/error_calculator1calisanexcelyapan.R` | different versions of upstream's `error_calculator.R`, extensively changed; they load `openxlsx` |
