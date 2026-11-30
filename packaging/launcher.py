"""Entry point of the standalone Windows package (ForecastStudio.exe).

Double-click: starts the web interface and opens the browser.
With arguments: `ForecastStudio.exe run --dataset ...` works like `python -m tsfstudio run ...`.

Data, runs and uploads live next to the executable (data\\tsf, runs, uploads) unless TSFSTUDIO_* variables say otherwise.
When the executable's folder cannot be written (an MSIX / Microsoft Store installation under WindowsApps, or a copy in
Program Files), runs and uploads go to %LOCALAPPDATA%\\ForecastStudio instead; the bundled datasets are still read
from the executable's folder.
"""
from __future__ import annotations

import faulthandler
import multiprocessing
import os
import sys
from pathlib import Path

COMMANDS = {"data-check", "index", "hash", "template", "convert", "engines", "estimate", "run", "doctor", "app"}


def _base_dir() -> Path:
    return Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path.cwd()


def _user_dir() -> Path:
    """Per-user folder for runs and uploads when the executable's folder is read-only."""
    root = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(root) / "ForecastStudio"


def _writable(d: Path) -> bool:
    try:
        d.mkdir(parents=True, exist_ok=True)
        probe = d / ".write-test"
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


def set_folders(base: Path) -> None:
    """TSFSTUDIO_DATA_DIR / RUNS_DIR / UPLOADS_DIR, unless already set: next to the executable when that folder can be
    written, otherwise (runs, uploads) under %LOCALAPPDATA%\\ForecastStudio. Bundled data is read where it is."""
    if not os.environ.get("TSFSTUDIO_DATA_DIR"):
        bundled = base / "data" / "tsf"
        data = bundled if bundled.is_dir() or _writable(bundled) else _user_dir() / "data" / "tsf"
        data.mkdir(parents=True, exist_ok=True)
        os.environ["TSFSTUDIO_DATA_DIR"] = str(data)
    for var, sub in (("TSFSTUDIO_RUNS_DIR", "runs"), ("TSFSTUDIO_UPLOADS_DIR", "uploads")):
        if not os.environ.get(var):
            p = base / sub
            if not _writable(p):
                p = _user_dir() / sub
                p.mkdir(parents=True, exist_ok=True)
            os.environ[var] = str(p)


def main() -> int:
    faulthandler.enable()          # a crash in a native library (tsfcore, LightGBM) prints a traceback instead of nothing
    set_folders(_base_dir())
    os.environ.setdefault("PYTHONUTF8", "1")

    from tsfstudio.cli import main as cli_main

    args = sys.argv[1:]
    if not args or args[0] not in COMMANDS:
        args = ["app", *args]
    return cli_main(args)


if __name__ == "__main__":
    multiprocessing.freeze_support()          # worker processes (spawn) re-enter here in the frozen app
    sys.exit(main())
