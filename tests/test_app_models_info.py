"""Consistency between the interface model schema (app/models_info.py) and what the C++ engine actually provides."""
from __future__ import annotations

import numpy as np
import pytest

from tsfstudio.app import models_info as MI
from tsfstudio.engines import cpp_engine as C
from tsfstudio.engines.cpp_engine import CppEngine
from tsfstudio.metrics import DEFAULT_METRICS


def test_registry_lists_exactly_the_cpp_engine_methods():
    meths = set(CppEngine.LOCAL_METHODS + CppEngine.GLOBAL_METHODS)
    assert set(MI.MODELS) == meths and len(meths) == 49
    for mid, info in MI.MODELS.items():
        assert set(info["engines"]) == {"cpp"}, f"{mid}: only the C++ engine's note belongs here"


def test_task_matches_engine_family():
    for mid, info in MI.MODELS.items():
        fam = "global" if mid in CppEngine.GLOBAL_METHODS else "local"
        assert info["task"] == fam, mid


def test_groups_text_and_refs_are_complete():
    gids = {g[0] for g in MI.GROUPS}
    for mid, info in MI.MODELS.items():
        assert info["group"] in gids, mid
        for k in ("name", "summary", "how", "use", "caution", "cost"):
            assert isinstance(info[k], str) and info[k].strip(), f"{mid}.{k} is empty"
        for r in info["refs"]:
            assert r in MI.REFS, f"{mid}: unknown reference {r}"
        for eng, note in info["engines"].items():
            assert isinstance(note, str) and note.strip(), f"{mid}.engines.{eng} is empty"
    for k, r in MI.REFS.items():
        assert r["text"].strip() and isinstance(r["verified"], bool), k
    for r in MI.METRIC_REFS:
        assert r in MI.REFS


def test_metrics_info_covers_defaults():
    assert set(DEFAULT_METRICS) <= set(MI.METRICS_INFO)
    for k, v in MI.METRICS_INFO.items():
        assert {"name", "unit", "text", "caution"} <= set(v), k


def test_param_schema_is_valid():
    for mid, info in MI.MODELS.items():
        keys = MI.model_param_keys(mid, "cpp")
        assert len(keys) == len(set(keys)) == len(info["params"]), f"{mid}: duplicate parameter or one C++ does not take"
        for p in info["params"]:
            assert p["kind"] in ("int", "float", "bool", "choice"), (mid, p["key"])
            assert p["engines"] == ["cpp"]
            # C++ shows a setting only where it accepts every value
            assert MI.CPP_PARAMS.get(mid, set()) is None or p["key"] in MI.CPP_PARAMS[mid], (mid, p["key"])
            assert p["help"].strip() and p["label"].strip()
            if p["kind"] == "choice":
                vals = [c["value"] for c in p["choices"]]
                assert vals and (p["default"] is None or str(p["default"]) in vals), (mid, p["key"])
            if p["kind"] in ("int", "float") and p["default"] is not None:
                if p["min"] is not None:
                    assert p["default"] >= p["min"], (mid, p["key"])
                if p["max"] is not None:
                    assert p["default"] <= p["max"], (mid, p["key"])
            if p["default"] is None:
                assert p["kind"] != "bool" and p["placeholder"], f"{mid}.{p['key']}: an empty default needs a placeholder"


@pytest.mark.skipif(C.load_lib() is None, reason="native library tsfcore not built")
def test_ui_default_params_reach_the_cpp_engine():
    """The interface's default parameters are accepted by the C++ engine (no key-name mismatch) and give a forecast."""
    rng = np.random.default_rng(0)
    t = np.arange(80)
    y = 50 + 10 * np.sin(2 * np.pi * t / 7) + np.cumsum(rng.normal(size=80))
    for mid, info in MI.MODELS.items():
        if info["task"] != "local" or not info["params"]:
            continue
        params = {p["key"]: p["default"] for p in info["params"] if p["default"] is not None}
        assert C.method_with_params(mid, params).split("?")[0] == mid
        r = CppEngine().run(C.EngineJob(task="local", method=mid, train=[y], horizon=6, seasonality=(7.0,), params=params))
        assert r.forecasts.shape == (1, 6) and np.isfinite(r.forecasts).all(), mid


def test_build_catalog_marks_availability():
    cat = MI.build_catalog({"cpp": {"local": ("naive",), "global": ()}})
    by = {m["id"]: m for m in cat}
    assert by["naive"]["engines"]["cpp"]["available"] is True
    assert by["ses"]["engines"]["cpp"]["available"] is False and by["ses"]["engines"]["cpp"]["supported"] is True
    assert set(by["naive"]["engines"]) == {"cpp"}
    off = {m["id"]: m for m in MI.build_catalog({"cpp": None})}
    assert not any(e["available"] for m in off.values() for e in m["engines"].values())


@pytest.mark.parametrize("mid", [m for m in MI.MODELS if MI.MODELS[m]["group"] == "intermittent"])
def test_intermittent_group_warns_about_rounding(mid):
    txt = (MI.MODELS[mid]["caution"] + MI.MODELS[mid]["how"] + MI.MODELS[mid]["use"]).lower()
    assert "rounding" in txt, f"{mid}: no warning about rounding to integers"

def test_cpp_engine_is_offered_for_its_methods():
    """Every method of the C++ engine appears in the interface catalogue with a C++ note, and the catalogue marks it
    available when the native library is present."""
    from tsfstudio.engines.cpp_engine import CppEngine
    meths = tuple(CppEngine.LOCAL_METHODS) + tuple(CppEngine.GLOBAL_METHODS)
    for mid in meths:
        assert "cpp" in MI.MODELS[mid]["engines"], mid
    cat = {m["id"]: m for m in MI.build_catalog({"cpp": {"local": CppEngine.LOCAL_METHODS, "global": CppEngine.GLOBAL_METHODS}})}
    assert all(cat[m]["engines"]["cpp"]["available"] for m in meths)


def test_zero_model_is_not_offered():
    """Owner's decision (29 Nov 2026): the zero forecast benchmark is gone from the application (the C++ function stays)."""
    assert "zero_model" not in MI.MODELS
    assert "zero_model" not in CppEngine.LOCAL_METHODS


def test_web_learn_json_is_built_from_the_registry():
    """web/learn.json (browser edition) = tsfstudio.app.learn.build_learn over the C++ local methods; rerun
    tools/build_web_learn.py after changing models_info.py."""
    import json
    from pathlib import Path
    from tsfstudio.app.learn import build_learn, cpp_settings
    from tsfstudio.engines.cpp_engine import CppEngine
    path = Path(__file__).resolve().parents[1] / "web" / "learn.json"
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk == json.loads(json.dumps(build_learn(CppEngine.LOCAL_METHODS, cpp_settings), ensure_ascii=False))
    by_id = {m["id"]: m for m in on_disk["models"]}
    assert [p["key"] for p in by_id["croston_sba"]["params"]] == ["alpha"] and by_id["naive"]["params"] == []
    assert "zero_model" not in {m["id"] for m in on_disk["models"]}
