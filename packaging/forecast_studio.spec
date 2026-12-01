# PyInstaller spec for the standalone Windows package (one folder: dist\ForecastStudio\).
# Build:  .venv-build\Scripts\pyinstaller.exe packaging\forecast_studio.spec --noconfirm
#
# The package ships the desktop edition's only engine, the C++ engine: tsfcore.dll and LightGBM's C library
# (lib_lightgbm.dll; CatBoost is left out, see below), copied on its own where the C++ engine looks for it
# (tsfstudio/native/lightgbm, see cpp_engine.lightgbm_lib_path), without the lightgbm Python package.
import importlib.util
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

SRC = Path(SPECPATH).resolve().parent / "src"
sys.path.insert(0, str(SRC))                                  # so collect_submodules sees the package

datas, binaries, hiddenimports = [], [], []
# Package data (same set as pyproject package-data): catalogue, web UI.
PKG = SRC / "tsfstudio"
for pattern in ("data/*.yaml", "app/static/*.*", "app/static/fonts/*", "app/static/shared/*"):
    for f in PKG.glob(pattern):
        if f.is_file():
            datas.append((str(f), str(Path("tsfstudio") / f.parent.relative_to(PKG))))
hiddenimports += collect_submodules("tsfstudio")
# Native C++ library for the "cpp" engine (built by cpp/build.ps1).
for f in (PKG / "native").glob("tsfcore.*"):
    binaries.append((str(f), "tsfstudio/native"))
# No CatBoost (owner's decision, 29 Nov 2026): the CatBoost CLI is 317 MB, mostly GPU code; the C++ engine then does
# not offer catboost. A source installation can still use it (the C++ engine with third_party/catboost, cpp/README.md).


def lightgbm_dll() -> Path | None:
    """LightGBM's C library from TSFSTUDIO_LIGHTGBM_LIB or the build environment's lightgbm wheel (found, not imported)."""
    if os.environ.get("TSFSTUDIO_LIGHTGBM_LIB"):
        return Path(os.environ["TSFSTUDIO_LIGHTGBM_LIB"])
    spec = importlib.util.find_spec("lightgbm")
    for d in (spec.submodule_search_locations or []) if spec else []:
        for sub in ("bin", "lib"):
            if (Path(d) / sub / "lib_lightgbm.dll").is_file():
                return Path(d) / sub / "lib_lightgbm.dll"
    return None


_lgb = lightgbm_dll()
if _lgb is not None and _lgb.is_file():
    binaries.append((str(_lgb), "tsfstudio/native/lightgbm"))      # its own dependencies (vcomp140.dll) follow it
else:
    print("WARNING: lib_lightgbm.dll not found; the package's C++ engine will not offer lightgbm", file=sys.stderr)

# Heavy libraries that a build environment may have installed (the lightgbm wheel is installed for its C library):
# never in the package (the app needs numpy, scipy, pandas, openpyxl, xlsxwriter and yaml only).
HEAVY_EXCLUDES = [
    "statsforecast", "coreforecast", "utilsforecast", "mlforecast", "neuralforecast", "hierarchicalforecast",
    "catboost", "lightgbm", "xgboost", "sklearn", "numba", "llvmlite", "statsmodels", "patsy", "fugue", "triad",
    "adagio", "qpd", "polars", "pyarrow", "fastparquet", "dask", "distributed", "ray", "pyspark", "duckdb",
    "torch", "torchvision", "torchaudio", "lightning", "pytorch_lightning", "lightning_fabric", "torchmetrics",
    "gluonts", "chronos", "transformers", "tokenizers", "safetensors", "huggingface_hub", "accelerate", "optuna",
    "tensorboard", "tensorflow", "jax", "sympy", "plotly", "graphviz", "joblib", "threadpoolctl", "cloudpickle",
    "tqdm", "numexpr", "bottleneck", "tables", "h5py", "sqlalchemy", "psycopg2", "pymysql",
    "PIL", "setuptools", "pkg_resources",          # optional imports of openpyxl/xlsxwriter (images) and of build tools
]
EXCLUDES = ["tkinter", "matplotlib", "IPython", "jupyter", "jupyter_client", "jupyter_core", "ipykernel", "notebook",
            "pytest", "_pytest"] + HEAVY_EXCLUDES

# Icon and Windows version resource (Properties > Details of ForecastStudio.exe). FS_VERSION is set by the workflow
# from the release tag (v0.2.0 -> 0.2.0); local and manual builds read 0.0.0.
import re

from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                 VarFileInfo, VarStruct, VSVersionInfo)

ICON = Path(SPECPATH).resolve() / "assets" / "ForecastStudio.ico"
_ver = re.match(r"v?(\d+)\.(\d+)\.(\d+)", os.environ.get("FS_VERSION", ""))
_nums = tuple(int(x) for x in _ver.groups()) + (0,) if _ver else (0, 0, 0, 0)
_vstr = ".".join(str(n) for n in _nums)
VERSION = VSVersionInfo(
    ffi=FixedFileInfo(filevers=_nums, prodvers=_nums),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("CompanyName", "Michele Cedolin"),
            StringStruct("FileDescription", "Forecast Studio"),
            StringStruct("FileVersion", _vstr),
            StringStruct("InternalName", "ForecastStudio"),
            StringStruct("LegalCopyright", "Copyright (C) 2026 Michele Cedolin and the Forecast Studio authors. GPL-3.0-or-later."),
            StringStruct("OriginalFilename", "ForecastStudio.exe"),
            StringStruct("ProductName", "Forecast Studio"),
            StringStruct("ProductVersion", _vstr),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
    ],
)

a = Analysis(
    ["launcher.py"],
    pathex=["../src"],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=EXCLUDES,
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="ForecastStudio", console=True, upx=False,
          icon=str(ICON), version=VERSION)
coll = COLLECT(exe, a.binaries, a.datas, name="ForecastStudio", upx=False)

# The Python packages that went into the bundle (pure modules are inside the exe, so the folder does not show them all):
# make_dist.py adds the licence files of exactly these.
import importlib.metadata as md

_tops = {name.split(".")[0] for name, _, _ in a.pure}
_tops |= {Path(name).parts[0].split(".")[0] for name, _, _ in a.binaries}
_owners = md.packages_distributions()
_dists = {d for top in _tops for d in _owners.get(top, ())} - {"tsfstudio"}
(Path(DISTPATH) / "ForecastStudio" / "_internal" / "bundled_packages.txt").write_text(
    "\n".join(sorted(_dists, key=str.lower)) + "\n", encoding="utf-8")
