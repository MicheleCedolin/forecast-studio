"""Engine registry: name -> Engine. This edition has one engine, the C++ engine (tsfcore); the Python and R engines are
kept in the `python-edition` branch."""
from __future__ import annotations

from .base import Engine
from .cpp_engine import CppEngine

ENGINES: dict[str, type[Engine]] = {
    "cpp": CppEngine,
}


def get_engine(name: str) -> Engine:
    try:
        return ENGINES[name]()
    except KeyError as exc:
        raise ValueError(f"Unknown engine: {name!r}. Registered engines: {', '.join(sorted(ENGINES))}") from exc


def engine_status() -> dict[str, tuple[bool, str]]:
    """For the interface and `engines`: engine -> (available, version or reason). Never raises."""
    out = {}
    for n, cls in ENGINES.items():
        try:
            ok, msg = cls().available()
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, f"could not be checked ({type(exc).__name__}: {exc})"
        out[n] = (bool(ok), str(msg))
    return out
