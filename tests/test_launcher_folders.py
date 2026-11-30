"""The Windows launcher's folder choice (packaging/launcher.py): next to the executable when writable, otherwise
%LOCALAPPDATA%\\ForecastStudio for runs and uploads (MSIX / Microsoft Store installations are read-only)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
VARS = ("TSFSTUDIO_DATA_DIR", "TSFSTUDIO_RUNS_DIR", "TSFSTUDIO_UPLOADS_DIR")


@pytest.fixture()
def launcher(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("fs_launcher", ROOT / "packaging" / "launcher.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for v in VARS:
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    return mod


def test_writable_folder_next_to_executable(launcher, tmp_path):
    base = tmp_path / "app"
    (base / "data" / "tsf").mkdir(parents=True)
    launcher.set_folders(base)
    import os
    assert Path(os.environ["TSFSTUDIO_DATA_DIR"]) == base / "data" / "tsf"
    assert Path(os.environ["TSFSTUDIO_RUNS_DIR"]) == base / "runs"
    assert Path(os.environ["TSFSTUDIO_UPLOADS_DIR"]) == base / "uploads"


def test_read_only_install_uses_local_appdata(launcher, monkeypatch, tmp_path):
    base = tmp_path / "WindowsApps" / "ForecastStudio"
    (base / "data" / "tsf").mkdir(parents=True)
    real = launcher._writable
    monkeypatch.setattr(launcher, "_writable", lambda d: False if base in Path(d).parents or Path(d) == base else real(d))
    launcher.set_folders(base)
    import os
    user = tmp_path / "localappdata" / "ForecastStudio"
    assert Path(os.environ["TSFSTUDIO_DATA_DIR"]) == base / "data" / "tsf"      # bundled data read in place
    assert Path(os.environ["TSFSTUDIO_RUNS_DIR"]) == user / "runs"
    assert Path(os.environ["TSFSTUDIO_UPLOADS_DIR"]) == user / "uploads"
    assert (user / "runs").is_dir() and (user / "uploads").is_dir()


def test_variables_already_set_are_kept(launcher, monkeypatch, tmp_path):
    for v in VARS:
        monkeypatch.setenv(v, str(tmp_path / v))
    launcher.set_folders(tmp_path / "app")
    import os
    for v in VARS:
        assert os.environ[v] == str(tmp_path / v)
