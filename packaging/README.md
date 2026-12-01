# Standalone Windows package

`ForecastStudio.exe` runs the app without installing Python. It is a PyInstaller "one folder" build:
`dist\ForecastStudio\` holds the exe and an `_internal` folder.

**The package contains the C++ engine only** (owner's decision, 29 Nov 2026): `tsfcore.dll` with all its local methods,
pooled regression and LightGBM (LightGBM's C library `lib_lightgbm.dll` on its own, in `tsfstudio\native\lightgbm`, without the lightgbm
Python package). The Python engine's libraries (statsforecast, the CatBoost/LightGBM Python packages, numba, llvmlite,
scikit-learn, deep learning) are excluded in `forecast_studio.spec`; the Python engine's code stays in the repository.
CatBoost is not included (its command-line program alone is 317 MB, mostly GPU code); it works from a source
installation. In the package the interface offers the C++ engine (and R, if R is installed on that computer) and `run` uses
`--engine cpp` by default. The Model step and the Learn view list only the models an available engine offers: the ten
Python-only deep and foundation models (N-HiTS, N-BEATS, LSTM, RNN, GRU, DeepAR, DeepAR (GluonTS), FFNN, WaveNet,
Chronos-Bolt) and CatBoost do not appear (owner's decision, 29 Nov 2026). A source installation behaves the same way with
`TSFSTUDIO_CPP_ONLY=1`.

**Python and R engines:** install from source (`README.md`, Installation): `pip install -e .` plus
`pip install statsforecast catboost lightgbm scikit-learn` for the Python engine, and R with the `forecast` and `jsonlite`
packages for the R engine (or the Docker image, `docs/DOCKER_WINDOWS.md`).

## For users
1. Unzip the `ForecastStudio` folder anywhere outside OneDrive (for example `C:\ForecastStudio`).
2. Double-click `ForecastStudio.exe`. A console window opens and the interface opens in the browser.
   The first start takes 10–20 seconds; later starts are faster.
3. The 28 catalogue datasets of at most 10 MB (about 36 MB) are in `data\tsf` already: M1, M3 and tourism (all
   frequencies), M4 hourly/weekly/yearly, NN5 weekly/daily, hospital, car parts, COVID deaths, CIF 2016, FRED-MD,
   bitcoin, rideshare, vehicle trips, solar/electricity/traffic weekly, KDD Cup and `sample`. The Data step lists the
   larger ones (13 Monash datasets above 10 MB and the two M5 files) under "More datasets from the Monash archive
   (download)", each with a link to its source: the dataset's Zenodo record (download the `.zip` and unzip the `.tsf`)
   or, for M5, this repository's `data-m5` release (download the `.tsf`). Put the file into `data\tsf` and press
   Refresh. Runs are written to `runs\`, uploads to `uploads\`.
4. Command line works too: `ForecastStudio.exe run --dataset nn5_weekly --method theta`, `ForecastStudio.exe doctor`,
   `ForecastStudio.exe rank ...` (same commands as `python -m tsfstudio`).

The R engine is used only if R is installed on that computer (`Rscript` on PATH or `TSFSTUDIO_RSCRIPT`).
Windows SmartScreen may warn about an unsigned program the first time ("More info" → "Run anyway").

## Publishing a release (no manual upload)
`.github/workflows/windows-package.yml` builds the package on GitHub's Windows machine:
1. Push the code. Bump `version` in `pyproject.toml` and `src/tsfstudio/__init__.py`, and add `packaging/RELEASE_NOTES_<version>.md`.
2. On GitHub, open Releases → Draft a new release. Choose the tag `vX.Y.Z` (create it on publish), add a title and the notes,
   and press **Publish release**. Do not attach anything.
3. After about 10–15 minutes, `ForecastStudio-X.Y.Z-win64.zip` and its `.sha256` file appear under the release's Assets.
   Progress is shown in the repository's Actions tab. If the job fails, nothing is attached; open the run to see the log.

"Run workflow" in the Actions tab builds the zip without a release and keeps it for 14 days as a workflow artifact.

## Building by hand
```powershell
py -3.12 -m venv .venv-build
.venv-build\Scripts\python.exe -m pip install -r packaging\requirements-build.txt
cd packaging
..\.venv-build\Scripts\pyinstaller.exe forecast_studio.spec --noconfirm --distpath ..\dist --workpath ..\build
cd ..
.venv-build\Scripts\python.exe packaging\make_dist.py --dist dist\ForecastStudio --version vX.Y.Z --out dist
```
`make_dist.py` adds `LICENSE`, `NOTICE` and `licenses\` (plus the licence files of Python and the bundled Python
packages, and `DATA_SOURCES.txt`); if one is missing, the build fails. The spec records the bundled Python packages in
`_internal\bundled_packages.txt`. Build in a clean environment (`requirements-build.txt` only), because packages
installed for other work can end up in the bundle. When a library is added, also add it to `NOTICE`. It also adds `README.txt` (from `README_dist.txt`) and every catalogue dataset of at most 10 MB to `data\tsf`: the
nine `.tsf` files of `web\data` are copied, the other 19 are downloaded by `tools/fetch_datasets.py` from their
`source_url` in the catalogue (the Zenodo record's `.zip`, of which only the catalogue's `.tsf` is extracted; `sample.tsf`
from the archive's GitHub) into `--data-cache` (default `build\datasets`; files already there with the right size are
not downloaded again, and the workflow caches that folder). Every file must have exactly the catalogue's byte size; a
failed download is tried once more, then the build fails. It then removes folders left by test runs and writes the zip
and its `.sha256` file. Checked on 2026-11-29: all 28 files fetched from scratch in about 40 s, every size equal to the
catalogue's (the nine of `web\data` byte-identical).
The workflow's quick tests install the Python engine's libraries in the build environment (`requirements-build.txt`);
they do not reach the bundle. After the PyInstaller step the workflow fails if a folder of a Python-engine library
(statsforecast, numba, llvmlite, sklearn, catboost, lightgbm, ...) is in `dist\ForecastStudio`, prints the 15 largest
files and folders, and smoke-tests `engines` and `run --engine cpp` (theta, ets, global lightgbm) on NN5 weekly.
Checked on 2026-11-22 (Windows 11, Python 3.12, PyInstaller 6.22.3; this was the earlier package with the Python engine):
- `ForecastStudio.exe engines`: Python, R and baseline engines are found.
- `ForecastStudio.exe run --file nn5_weekly.tsf --method scum --workers 4`: 30 s, the same MASE (0.8485) and SMAPE (0.1153)
  as the Python run, so worker processes work inside the package.
- `ForecastStudio.exe app --no-browser`: the interface answers on localhost.

Files: `launcher.py` (entry point; sets data/runs/uploads next to the exe, `freeze_support()` for worker processes),
`forecast_studio.spec` (bundles the package data: catalogue, web UI, R worker; the C++ engine's native files; excludes the
Python engine's libraries), `requirements-build.txt` (pinned versions; the Python libraries there are for the tests only).
