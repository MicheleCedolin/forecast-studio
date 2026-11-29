"""Motor kaydı: ad -> Engine. Yeni motorlar (Python/statsforecast, PyTorch GluonTS) buraya eklenir."""
from __future__ import annotations

from .base import Engine
from .baseline import PythonBaselineEngine
from .cpp_engine import CppEngine
from .py_engine import PythonEngine
from .r_engine import REngine

ENGINES: dict[str, type[Engine]] = {
    "python": PythonEngine,
    "r": REngine,
    "python-baseline": PythonBaselineEngine,
    "cpp": CppEngine,
}


def cpp_only() -> bool:
    """True in the standalone Windows package (a frozen build), which ships the C++ engine only (owner's decision,
    29 Nov 2026), or when TSFSTUDIO_CPP_ONLY=1 makes a source installation behave like it. The interface then offers
    the C++ engine (and R, if installed) and the command line's default engine is cpp."""
    import os
    import sys
    return bool(getattr(sys, "frozen", False)) or os.environ.get("TSFSTUDIO_CPP_ONLY", "").strip().lower() in ("1", "true", "yes")


def get_engine(name: str) -> Engine:
    try:
        return ENGINES[name]()
    except KeyError as exc:
        raise ValueError(f"Unknown engine: {name!r}. Registered engines: {', '.join(sorted(ENGINES))}") from exc


def engine_status() -> dict[str, tuple[bool, str]]:
    """Arayüz için: motor -> (kullanılabilir mi, sürüm/açıklama).

    Never raises: an engine whose optional library is missing or broken (e.g. statsforecast not installed, as in the
    Windows package, which ships the C++ engine only) is reported as unavailable with the reason."""
    out = {}
    for n, cls in ENGINES.items():
        try:
            ok, msg = cls().available()
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, f"could not be checked ({type(exc).__name__}: {exc})"
        out[n] = (bool(ok), str(msg))
    return out
