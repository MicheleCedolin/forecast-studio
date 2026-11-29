# Standalone Windows package

`ForecastStudio.exe` runs the app without installing Python. It is a PyInstaller "one folder" build:
`dist\ForecastStudio\` holds the exe and an `_internal` folder.

**The package contains the C++ engine only** (owner's decision, 29 Nov 2026): `tsfcore.dll` with all its local methods,
pooled regression and LightGBM (LightGBM's C library `lib_lightgbm.dll` on its own, in `tsfstudio\native\lightgbm`, without the lightgbm
Python package). The Python engine's libraries (statsforecast, the CatBoost/LightGBM Python packages, numba, llvmlite,
scikit-learn, deep learning) are excluded in `forecast_studio.spec`; the Python engine's code stays in the repository.
CatBoost is not included (its command-line program alone is 317 MB, mostly GPU code); it works from a source
installation. In the package the interface offers the C++ engine (and R, if R is installed on that computer) and `run` uses
`--engine cpp` by default. A source installation behaves the same way with `TSFSTUDIO_CPP_ONLY=1`.

**Python and R engines:** install from source (`README.md`, Installation): `pip install -e .` plus
`pip install statsforecast catboost lightgbm scikit-learn` for the Python engine, and R with the `forecast` and `jsonlite`
packages for the R engine (or the Docker image, `docs/DOCKER_WINDOWS.md`).

## For users
1. Unzip the `ForecastStudio` folder anywhere outside OneDrive (for example `C:\ForecastStudio`).
2. Double-click `ForecastStudio.exe`. A console window opens and the interface opens in the browser.
   The first start takes 10–20 seconds; later starts are faster.
3. Nine small Monash datasets are in `data\tsf` already (NN5 weekly and daily, M1 monthly/quarterly/yearly, tourism
   quarterly, hospital, car parts, COVID deaths). The Data step lists the other catalogue datasets under "More datasets
   from the Monash archive (download)", each with a link to its Zenodo record: download the `.zip`, unzip the `.tsf`
   into `data\tsf` and press Refresh. Runs are written to `runs\`, uploads to `uploads\`.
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
`make_dist.py` adds `README.txt` (from `README_dist.txt`) and the nine `.tsf` files of `web\data` to `data\tsf` (each size
checked against the catalogue), removes folders left by test runs, and writes the zip and its `.sha256` file.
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
