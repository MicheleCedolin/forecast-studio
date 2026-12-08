# Forecast Studio 0.3.0: method settings

Windows package: download `ForecastStudio-0.3.0-win64.zip`, unzip it outside OneDrive and double-click
`ForecastStudio.exe` (see `README.txt` inside the zip). Also in the Microsoft Store (Store ID 9MZMK7995VGT), and in
the browser at <https://michelecedolin.com/forecast-studio>.

- **File:** `ForecastStudio-0.3.0-win64.zip`, Windows 10/11 64-bit; SHA-256 in the attached `.sha256` file. Built by
  GitHub Actions (`.github/workflows/windows-package.yml`).
- Contains tsfcore 0.5.0.

## Changes since 0.2.0
**Method settings**
- Settings for the methods that have meaningful ones, in the desktop application (step Settings) and on the browser
  page ("Method settings" under the method list): the smoothing value of SES and of the Croston methods, the
  components of ETS, the search limits and switches of auto ARIMA, the inputs and hidden units of NNAR, the terms of
  TSLM, the model type of StructTS, and in a source installation the trees, learning rate and depth of CatBoost.
- Every setting explains what a larger or smaller value does and shows the accepted range and the range usually used.
- Left at their defaults, all methods give the forecasts of 0.2.0. A run records its changed settings.
- The settings of ETS, NNAR, auto ARIMA, TSLM and StructTS are checked against R's forecast package.

**Excel template**
- A third example series with intermittent demand, and the rule that a period without demand is written as 0 while an
  empty cell is a missing value.
- The data sheets are named `Data_Long` and `Data_Wide`; workbooks made from the earlier template are still read.
- The messages of the conversion are in English only; the `--lang` option of `tsfstudio excel` is removed.

## Known limits
- The zip is not code-signed, so Windows SmartScreen may warn the first time ("More info" → "Run anyway"). The
  Microsoft Store version is signed by Microsoft and installs without a warning.
