"""Shared interface files of the two editions (UI review 28 Nov 2026, H4): tokens.css, format.js and livedata.js (online sources).

The canonical copies are in src/tsfstudio/app/static/shared/; tools/sync_shared_ui.py copies them to web/shared/ and
generates format.js's metric table from models_info. These tests fail when someone edits one copy only or changes a
metric name in models_info without re-running the script.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tsfstudio" / "app" / "static" / "shared"
DST = ROOT / "web" / "shared"


def _tool():
    spec = importlib.util.spec_from_file_location("sync_shared_ui", ROOT / "tools" / "sync_shared_ui.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("name", ["tokens.css", "format.js", "livedata.js"])
def test_web_copy_is_identical(name):
    assert (DST / name).is_file(), f"web/shared/{name} is missing: run python tools/sync_shared_ui.py"
    assert (DST / name).read_bytes() == (SRC / name).read_bytes(), \
        f"web/shared/{name} differs from the canonical copy: edit {SRC / name} and run python tools/sync_shared_ui.py"


def test_metric_table_is_generated_from_models_info():
    tool = _tool()
    text = (SRC / "format.js").read_text(encoding="utf-8")
    assert tool.render_format_js(text) == text, "format.js metric table is stale: run python tools/sync_shared_ui.py"
    assert tool.main(["--check"]) == 0


def test_metric_kinds():
    tool = _tool()
    assert tool.metric_kind("percent") == "percent"
    assert tool.metric_kind("share") == "share"
    assert tool.metric_kind("data unit²") == "data"
    assert tool.metric_kind("ratio (0–2)") == "ratio"


def test_tokens_define_both_themes():
    css = (SRC / "tokens.css").read_text(encoding="utf-8")
    for tok in ("--paper", "--ink", "--hl", "--pen", "--pencil", "--serif", "--sans", "--band-op", "--s-3", "--fs-ui"):
        assert tok + ":" in css
    assert "prefers-color-scheme: dark" in css and ':root[data-theme="dark"]' in css


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_format_js_behaviour_under_node():
    js = r"""
const F = require(process.argv[1]);
console.log(JSON.stringify([
  F.metric("PBias", -3.21), F.metric("WAPE", 11.7), F.metric("SMAPE", 0.1204), F.metric("Coverage80", 0.8123),
  F.metric("MAE", 1234.5), F.metric("MAE", -2.5), F.metric("MASE", null), F.column([0.1708, 0.05674, 0.2])(0.05674),
  F.column([128.8, 300.1])(128.8), F.column([1, 2, 3])(2), F.num(-0.0001, 2), F.signedPct(3.2), F.signedPct(-3.2),
  F.isoDate(Date.UTC(2026, 10, 28), true), F.isoDateTime(Date.UTC(2026, 10, 28, 7, 42), true), F.metricName("nRMSE_Mean"),
  F.metricName("Coverage90"), F.better("PBias", -1, 2), F.duration(187), F.int(-12345)]));
"""
    out = subprocess.run(["node", "-e", js, str(SRC / "format.js")], capture_output=True, text=True, encoding="utf-8", check=True).stdout
    got = json.loads(out)
    M = "−"
    assert got == [f"{M}3.2%", "11.7%", "0.120", "81.2%", "1,235", f"{M}2.50", "—", "0.0567", "128.8", "2", "0.00", "+3.2%",
                   f"{M}3.2%", "2026-11-28", "2026-11-28 07:42", "nRMSE (mean)", "Coverage (90%)", True, "3:07", f"{M}12,345"]


def _theme_tokens(css: str) -> dict[str, dict[str, str]]:
    """{"light": {...}, "dark": {...}}: the hex colour tokens of the :root block and of the explicit dark block."""
    import re
    light_block = css.split("@media (prefers-color-scheme: dark)")[0]
    dark_block = css.split(':root[data-theme="dark"]')[1]
    grab = lambda block: dict(re.findall(r"(--[\w-]+):\s*(#[0-9a-fA-F]{6})", block))
    return {"light": grab(light_block), "dark": {**grab(light_block), **grab(dark_block)}}


def _contrast(a: str, b: str) -> float:
    def lum(h):
        c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_engine_badge_and_text_contrast(theme):
    """UI review L7: the struck-through engine badge (text and dashed border share --eng-no) and the muted text tokens stay
    at WCAG AA (4.5:1) on the page, the surface and a selected row, in both themes."""
    t = _theme_tokens((SRC / "tokens.css").read_text(encoding="utf-8"))[theme]
    for fg in ("--eng-no", "--pencil", "--ink-2", "--pen"):
        for bg in ("--paper", "--white", "--sel-bg"):
            assert _contrast(t[fg], t[bg]) >= 4.5, f"{theme}: {fg} {t[fg]} on {bg} {t[bg]} is {_contrast(t[fg], t[bg]):.2f}:1"
    assert _contrast(t["--hl-ink"], t["--hl"]) >= 4.5
