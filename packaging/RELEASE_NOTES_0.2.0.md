# Forecast Studio 0.2.0: desktop and browser editions on one C++ core

Windows package: download `ForecastStudio-0.2.0-win64.zip`, unzip it outside OneDrive and double-click
`ForecastStudio.exe` (see `README.txt` inside the zip). Also in the Microsoft Store (Store ID 9MZMK7995VGT), and in
the browser at <https://michelecedolin.com/forecast-studio>.

- **File:** `ForecastStudio-0.2.0-win64.zip`, about 75 MB (was 224 MB), Windows 10/11 64-bit; SHA-256 in the attached
  `.sha256` file. Built by GitHub Actions (`.github/workflows/windows-package.yml`).

## Changes since 0.1.1
**Two editions, one engine**
- The desktop application and the browser page run the same C++ library (tsfcore). The Windows package contains the
  C++ engine only (44 local methods, pooled regression and three LightGBM variants); CatBoost works from a source
  installation. The Python and R engines, the research commands and the cluster scripts are in the `python-edition`
  branch.
- The two editions link to each other.

**Data**
- The 28 catalogue datasets of at most 10 MB come with the package; the larger ones are listed with a link to their
  Zenodo record (M5: this repository's `data-m5` release).
- Live data from open sources: ECB exchange rates, CoinGecko, World Bank, Eurostat, a CSV address; source, address and
  time are recorded.

**Interface**
- Series features as step 2 (catch22, tsfeatures, demand class, Box-Cox λ) with a 2-D / 3-D principal-component map.
- Learn: every model, measure and feature explained, with references.
- Run report, run queue and the comparison add-on for several methods.
- New icon; Properties → Details shows the product, version and author.

**Fixes**
- LightGBM no longer crashes in the Windows package (log callback registered before tsfcore loads it).
- PCA works under pandas 3.

## Known limits
- The zip is not code-signed, so Windows SmartScreen may warn the first time ("More info" → "Run anyway"). The
  Microsoft Store version is signed by Microsoft and installs without a warning.
