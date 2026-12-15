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

## 0.2.2 (2026-12-15)

Contains tsfcore 0.4.0.

### Added
- macOS: `pip install tsfstudio` installs a wheel for macOS 11 or later that contains the native library for Apple
  silicon and Intel processors (one universal library, built with Apple Clang without fused multiply-add). The
  optional LightGBM and CatBoost libraries are looked up under their macOS names.

On Windows and Linux the library is built as in 0.2.1 and gives the same forecasts. On macOS the forecasts are not
identical to those builds for every method; the release notes give what the test suite shows.

## 0.2.1 (2026-12-14)

Contains tsfcore 0.4.0.

A packaging release: the methods, the forecasts and the interfaces are those of 0.2.0.

### Added
- The package can be installed with `pip install tsfstudio`. Wheels for Linux (x86-64, glibc 2.28 or later) and
  Windows (x86-64) contain the native library tsfcore; the source distribution contains the C++ sources and builds the
  library on installation with CMake and GCC (`setup.py`).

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

Python engine, and the R engine if R is installed; no tsfcore.

### Fixed
- **Changes forecasts:** the Holt fit used by Comb S-H-D could stop at a poor solution. Run Comb S-H-D results made with
  0.1.0 again.
- Bootstrap ranking: tied methods share the probabilities of being first and in the top k.

### Added
- Dark mode, the configuration of each run, details of fallback forecasts, and better keyboard and screen-reader use.

## 0.1.0 (2026-11-22)

First Windows package: Python engine, and the R engine if R is installed; no tsfcore. Its download was removed from
GitHub on 2026-12-01; the tag `v0.1.0` remains. Use 0.1.1 or later, because of the Holt fix above.
