"""The C++-engine-only installation (owner's decision, 29 Nov 2026: the Windows package ships the C++ engine only).

Without the Python engine's libraries (statsforecast, catboost, lightgbm, scikit-learn, numba) the app must start and work:
`engines` lists the engines without crashing, /api/models answers, and a C++ run goes through. The libraries are hidden in a
subprocess by a meta-path finder that raises ModuleNotFoundError for them (also from importlib.util.find_spec, which is
stricter than a plain missing package). Also: the frozen-build switch (TSFSTUDIO_CPP_ONLY=1 stands in for sys.frozen), the
catalogue's download links and the nine datasets the package ships.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tsfstudio import catalog as C
from tsfstudio.engines import cpp_engine as CPP

ROOT = Path(__file__).resolve().parents[1]
WEB_DATA = ROOT / "web" / "data"
BLOCKED = ("statsforecast", "catboost", "lightgbm", "sklearn", "numba", "llvmlite", "coreforecast", "utilsforecast")

BLOCKER = textwrap.dedent(f"""
    import sys
    BLOCKED = {BLOCKED!r}

    class Blocker:
        def find_spec(self, name, path=None, target=None):
            if name.split(".")[0] in BLOCKED:
                raise ModuleNotFoundError(f"No module named {{name!r}} (blocked by the test)", name=name)
            return None

    for m in [m for m in sys.modules if m.split(".")[0] in BLOCKED]:
        del sys.modules[m]
    sys.meta_path.insert(0, Blocker())
""")


def _run(code: str, tmp_path: Path, **env) -> subprocess.CompletedProcess:
    e = {k: v for k, v in os.environ.items() if k not in ("TSFSTUDIO_CPP_ONLY", "TSFSTUDIO_LIGHTGBM_LIB")}
    e.update(PYTHONPATH=str(ROOT / "src"), **env)
    return subprocess.run([sys.executable, "-c", BLOCKER + textwrap.dedent(code)], cwd=tmp_path, env=e,
                          capture_output=True, text=True, timeout=600)


def test_blocker_really_hides_the_libraries(tmp_path):
    r = _run("""
        import importlib
        for m in BLOCKED:
            try:
                importlib.import_module(m)
            except ModuleNotFoundError:
                continue
            raise SystemExit(f"{m} imported")
        print("hidden")
    """, tmp_path)
    assert r.returncode == 0, r.stderr
    assert "hidden" in r.stdout


def test_engines_command_without_python_engine_libraries(tmp_path):
    r = _run("""
        from tsfstudio.cli import main
        raise SystemExit(main(["engines"]))
    """, tmp_path)
    assert r.returncode == 0, r.stderr
    lines = {ln.split()[0]: ln for ln in r.stdout.splitlines() if ln.strip()}
    assert "statsforecast MISSING" in lines["python"]
    assert "cpp" in lines and "python-baseline" in lines


def test_engine_status_never_raises(monkeypatch):
    from tsfstudio.engines import registry

    class Broken(registry.PythonEngine):
        def available(self):
            raise ModuleNotFoundError("No module named 'statsforecast'")

    monkeypatch.setitem(registry.ENGINES, "python", Broken)
    st = registry.engine_status()
    assert st["python"][0] is False and "statsforecast" in st["python"][1]


@pytest.mark.skipif(CPP.load_lib() is None, reason="native library tsfcore not built")
def test_app_models_and_cpp_run_without_python_engine_libraries(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "nn5_weekly_dataset.tsf").write_bytes((WEB_DATA / "nn5_weekly_dataset.tsf").read_bytes())
    lgb = CPP.lightgbm_lib_path()                  # the C++ lightgbm needs only LightGBM's C library, not the package
    env = {"TSFSTUDIO_LIGHTGBM_LIB": str(lgb)} if lgb else {}
    r = _run(f"""
        import json, time
        from tsfstudio.app.service import AppService
        svc = AppService(data_dir={str(data)!r}, runs_dir={str(tmp_path / "runs")!r}, uploads_dir={str(tmp_path / "up")!r})
        eng = svc.engines()
        models = svc.models()
        ds = svc.datasets()
        out = {{"engines": {{k: v["available"] for k, v in eng.items()}}, "n_models": len(models["models"]),
               "ets": next(m["engines"] for m in models["models"] if m["id"] == "ets"),
               "present": [d["id"] for d in ds["items"] if d["status"] == "ok"]}}
        runs = []
        for task, method in [("local", "theta"), ("local", "ets")] + ([("global", "lightgbm")] if {bool(lgb)!r} else []):
            job = svc.start_run({{"dataset": "nn5_weekly", "engine": "cpp", "task": task, "method": method}})
            jid = job["job_id"] if "job_id" in job else job["id"]
            for _ in range(600):
                j = svc.job(jid)
                if j["status"] not in ("queued", "running"):
                    break
                time.sleep(0.2)
            runs.append((method, j["status"], j.get("error")))
        out["runs"] = runs
        print("RESULT" + json.dumps(out))
    """, tmp_path, **env)
    assert r.returncode == 0, r.stderr[-3000:]
    res = json.loads(r.stdout.split("RESULT", 1)[1])
    assert res["engines"]["cpp"] is True
    assert res["n_models"] > 10
    assert res["ets"]["cpp"]["available"] and not res["ets"]["python"]["available"]
    assert res["present"] == ["nn5_weekly"]
    for method, status, err in res["runs"]:
        assert status == "done", (method, status, err)


def test_cpp_only_mode_hides_the_python_engine(tmp_path, monkeypatch):
    from tsfstudio.app.service import AppService
    monkeypatch.setenv("TSFSTUDIO_CPP_ONLY", "1")
    svc = AppService(data_dir=tmp_path, runs_dir=tmp_path / "runs", uploads_dir=tmp_path / "up")
    sys_ = svc.system()
    assert sys_["cpp_only"] is True
    assert sys_["engines"]["python"]["available"] is False
    assert "C++ engine only" in sys_["engines"]["python"]["message"]
    monkeypatch.setenv("TSFSTUDIO_CPP_ONLY", "0")
    assert AppService(data_dir=tmp_path, runs_dir=tmp_path / "r2", uploads_dir=tmp_path / "u2").system()["cpp_only"] is False


def test_cli_default_engine_is_cpp_in_cpp_only_mode(monkeypatch):
    import tsfstudio.cli as cli
    seen = {}
    monkeypatch.setattr(cli, "_cmd_run", lambda a: seen.setdefault("engine", a.engine) and 0)
    monkeypatch.setenv("TSFSTUDIO_CPP_ONLY", "1")
    cli.main(["run", "--file", "x.tsf", "--method", "theta"])
    assert seen["engine"] == "cpp"
    seen.clear()
    monkeypatch.delenv("TSFSTUDIO_CPP_ONLY")
    cli.main(["run", "--file", "x.tsf", "--method", "theta"])
    assert seen["engine"] == "python"


# ---------------------------------------------------------------------------------------------------- catalogue sources
def test_every_catalogue_entry_has_a_zenodo_record_or_a_reason():
    cat = C.load_catalog()
    for e in cat.entries:
        zen = bool(e.source_url and e.source_url.startswith("https://zenodo.org/records/"))
        assert zen or (e.source_note and e.source_note.strip()), e.id
        if zen:
            assert e.source_url.removeprefix("https://zenodo.org/records/").isdigit(), e.id
            assert not e.source_note, e.id
    for m in cat.not_bundled:
        assert str(m.get("source_url", "")).startswith("https://zenodo.org/records/"), m["id"]
    urls = [e.source_url for e in cat.entries if e.source_url and "zenodo" in e.source_url]
    assert len(urls) == len(set(urls)), "two catalogue entries point to the same Zenodo record"
    assert C.load_catalog().get("nn5_weekly").source_url == "https://zenodo.org/records/4656125"


def test_web_data_files_match_the_catalogue():
    """packaging/make_dist.py copies these nine files into the package's data/tsf: sizes must match the catalogue."""
    by_file = {e.file: e for e in C.load_catalog().entries}
    files = sorted(WEB_DATA.glob("*.tsf"))
    assert len(files) == 9
    for f in files:
        assert f.name in by_file, f.name
        assert f.stat().st_size == by_file[f.name].bytes, f.name


def test_make_dist_copies_the_datasets(tmp_path):
    sys.path.insert(0, str(ROOT / "packaging"))
    try:
        import make_dist
    finally:
        sys.path.remove(str(ROOT / "packaging"))
    ids = make_dist.copy_datasets(tmp_path / "data" / "tsf")
    assert len(ids) == 9 and "nn5_weekly" in ids
    rep = C.check_bundle(data_dir=tmp_path / "data" / "tsf")
    assert sorted(rep["ok"]) == sorted(ids) and not rep["size_mismatch"]


def test_datasets_api_lists_sources_and_no_bundle(tmp_path):
    from tsfstudio.app.service import AppService
    data = tmp_path / "data"
    data.mkdir()
    (data / "hospital_dataset.tsf").write_bytes((WEB_DATA / "hospital_dataset.tsf").read_bytes())
    ds = AppService(data_dir=data, runs_dir=tmp_path / "runs", uploads_dir=tmp_path / "up").datasets()
    assert ds["data_dir"] == str(data.resolve())
    by = {d["id"]: d for d in ds["items"]}
    assert by["hospital"]["status"] == "ok"
    assert by["m4_daily"]["status"] == "missing" and by["m4_daily"]["source_url"].startswith("https://zenodo.org/records/")
    assert by["m5_item_store"]["source_url"] is None and "M5" in by["m5_item_store"]["source_note"]
    assert all("bundle" not in d for d in ds["items"])


def test_open_data_folder_creates_it_and_reports_the_path(tmp_path, monkeypatch):
    import tsfstudio.app.service as svc_mod
    calls = []

    class FakePopen:
        def __init__(self, args, **kw):
            calls.append(args)

    monkeypatch.setattr(svc_mod.subprocess, "Popen", FakePopen)
    monkeypatch.setattr(svc_mod.sys, "platform", "linux")
    d = tmp_path / "new" / "tsf"
    r = svc_mod.AppService(data_dir=d, runs_dir=tmp_path / "runs", uploads_dir=tmp_path / "up").open_data_folder()
    assert d.is_dir() and r == {"path": str(d.resolve()), "opened": True}
    assert calls == [["xdg-open", str(d.resolve())]]

    def missing(*a, **k):
        raise FileNotFoundError("xdg-open")
    monkeypatch.setattr(svc_mod.subprocess, "Popen", missing)
    r = svc_mod.AppService(data_dir=d, runs_dir=tmp_path / "runs", uploads_dir=tmp_path / "up").open_data_folder()
    assert r["opened"] is False and r["path"] == str(d.resolve())
