# Standalone Windows package

`ForecastStudio.exe` runs the app without installing Python. It is a PyInstaller "one folder" build:
`dist\ForecastStudio\` holds the exe and an `_internal` folder.

This is the desktop edition's Windows package. **It contains the C++ engine**, the edition's only engine: `tsfcore.dll`
with all its local methods, pooled regression and LightGBM (LightGBM's C library `lib_lightgbm.dll` on its own, in
`tsfstudio\native\lightgbm`, without the lightgbm Python package). CatBoost is not included (its command-line program
alone is 317 MB, mostly GPU code); it works from a source installation with the CatBoost programs in
`third_party/catboost` (`cpp/README.md`). The Model step and the Learn view list only the models the engine can run on
that computer. `forecast_studio.spec` keeps heavy Python libraries a build environment may hold (the lightgbm package,
scikit-learn, numba, deep learning, ...) out of the bundle.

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
   `ForecastStudio.exe engines` (same commands as `python -m tsfstudio`).

Windows SmartScreen may warn about an unsigned program the first time ("More info" → "Run anyway").

## Icon, signing and the Microsoft Store package
- **Icon and version resource:** `assets/ForecastStudio.ico` (drawn by `assets/make_icons.py`, which also writes the
  MSIX logos in `msix/Assets/`) and a version resource (Properties → Details: product name, version from the release
  tag, author) are set by `forecast_studio.spec`.
- **Code signing (SignPath Foundation):** `docs/CODE_SIGNING_POLICY.md`. The workflow signs `ForecastStudio.exe` and
  `tsfcore.dll` when the repository variable `SIGNPATH_ORGANIZATION_ID` and the secret `SIGNPATH_API_TOKEN` exist
  (SignPath project `forecast-studio`, artifact configuration `initial` = `signpath/artifact-configuration.xml`);
  otherwise the package stays unsigned. Every package lists its executable files and their signatures in `BINARIES.txt`.
- **Microsoft Store (MSIX):** `make_msix.py` turns the finished app folder into `ForecastStudio-X.Y.Z-x64.msix` with
  `msix/AppxManifest.xml` and `makeappx.exe` (Windows SDK). The package is unsigned; the Store signs it on publication.
  Its identity is the app's Product identity in Partner Center (Store ID 9MZMK7995VGT, publisher Michele Cedolin),
  written in `make_msix.py`. Every workflow run keeps the `.msix` as the artifact `ForecastStudio-msix` (30 days); it
  is uploaded to Partner Center by hand. For a Store upload, run the workflow by hand with the version (e.g. `v0.2.0`;
  the MSIX version becomes 0.2.0.0, and each upload needs a higher one). Installed from the Store, the app folder is read-only, so the launcher
  writes runs and uploads to `%LOCALAPPDATA%\ForecastStudio` (it does the same for any read-only folder, e.g. Program Files).

## Publishing a release (no manual upload)
`.github/workflows/windows-package.yml` builds the package on GitHub's Windows machine:
1. Push the code. Bump `version` in `pyproject.toml` and `src/tsfstudio/__init__.py`, add `packaging/RELEASE_NOTES_<version>.md` and
   put the release date and the tsfcore version in `CHANGELOG.md` (its rules say when the tsfcore version goes up).
   Put the same version and date (`date-released`) in `CITATION.cff`; the Zenodo record of the release reads them.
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
The workflow installs `requirements-build.txt` (the lightgbm wheel only for its `lib_lightgbm.dll`) and runs the quick
tests of the C++ engine against the stored R and Python-engine references. After the PyInstaller step it fails if a
folder of a Python forecasting library (statsforecast, numba, llvmlite, sklearn, catboost, lightgbm, ...) is in
`dist\ForecastStudio`, prints the 15 largest files and folders, and smoke-tests `engines` and `run --engine cpp`
(theta, ets, global lightgbm) on NN5 weekly.

Files: `launcher.py` (entry point; sets data/runs/uploads next to the exe), `forecast_studio.spec` (bundles the package
data: catalogue, web UI; the C++ engine's native files; excludes heavy libraries), `requirements-build.txt` (pinned
versions), `make_dist.py` (README, datasets, zip).
