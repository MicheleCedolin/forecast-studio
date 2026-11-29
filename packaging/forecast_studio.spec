# PyInstaller spec for the standalone Windows package (one folder: dist\ForecastStudio\).
# Build:  .venv-build\Scripts\pyinstaller.exe packaging\forecast_studio.spec --noconfirm
#
# Owner's decision (29 Nov 2026): the package ships the C++ engine only. The Python engine's code stays in the repository
# (and works from a source installation), but its libraries (statsforecast, CatBoost/LightGBM Python packages, numba,
# scikit-learn, deep learning) are NOT bundled: they are excluded below. The C++ engine is complete: tsfcore.dll, the
# CatBoost CLI + model library, and LightGBM's C library (lib_lightgbm.dll), copied on its own where the C++ engine looks
# for it (tsfstudio/native/lightgbm, see cpp_engine.lightgbm_lib_path), without the lightgbm Python package.
import importlib.util
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

SRC = Path(SPECPATH).resolve().parent / "src"
sys.path.insert(0, str(SRC))                                  # so collect_submodules sees the package

datas, binaries, hiddenimports = [], [], []
# Package data (same set as pyproject package-data): catalogue, web UI, R worker.
PKG = SRC / "tsfstudio"
for pattern in ("data/*.yaml", "r/*.R", "r/lib/*.R", "app/static/*.*", "app/static/fonts/*", "app/static/shared/*"):
    for f in PKG.glob(pattern):
        if f.is_file():
            datas.append((str(f), str(Path("tsfstudio") / f.parent.relative_to(PKG))))
hiddenimports += collect_submodules("tsfstudio")
# Native C++ library for the "cpp" engine (built by cpp/build.ps1).
for f in (PKG / "native").glob("tsfcore.*"):
    binaries.append((str(f), "tsfstudio/native"))
# CatBoost CLI and model library for the C++ engine's catboost (downloaded by the workflow into third_party/catboost);
# without them the C++ engine simply does not offer catboost.
for f in (PKG.parents[1] / "third_party" / "catboost").glob("catboost*"):
    binaries.append((str(f), "tsfstudio/native/catboost"))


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

# The Python and deep-learning engines' libraries and their heavy dependencies: never in the package (the app core
# needs numpy, scipy, pandas, openpyxl, xlsxwriter and yaml only). tsfstudio imports them lazily inside functions,
# so without these excludes PyInstaller would follow those imports and bundle them.
PYTHON_ENGINE_EXCLUDES = [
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
            "pytest", "_pytest"] + PYTHON_ENGINE_EXCLUDES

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
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="ForecastStudio", console=True, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="ForecastStudio", upx=False)
