"""Keeps the shared interface files of the two editions in step (UI review 28 Nov 2026, H4).

Usage:  python tools/sync_shared_ui.py           regenerate the metric table in format.js and copy the files to web/shared/
        python tools/sync_shared_ui.py --check   only report whether everything is current (exit status 1 if not)

The canonical copies live in src/tsfstudio/app/static/shared/ (served by the local app at /static/shared/):
  tokens.css  colour, spacing and type tokens of the manuscript style, light and dark
  format.js   number, date and metric formatting (TsfFormat); its METRICS block is generated here from
              tsfstudio.app.models_info.METRICS_INFO, so metric names and units have a single source
  livedata.js live data from open sources (ECB rates, CoinGecko, World Bank, Eurostat, CSV address): request URLs,
              parsers, .tsf writing and the small source picker, one implementation for both editions
The browser edition loads the copies in web/shared/. Edit the canonical files only, then run this script.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tsfstudio.app import models_info as MI  # noqa: E402

SRC = ROOT / "src" / "tsfstudio" / "app" / "static" / "shared"
DST = ROOT / "web" / "shared"
FILES = ("tokens.css", "format.js", "livedata.js")
BLOCK = re.compile(r"(  // @generated-begin METRICS[^\n]*\n)(.*?)(  // @generated-end METRICS)", re.S)


def metric_kind(unit: str) -> str:
    """How a measure is displayed, from its unit in models_info: percent, share (shown as %), data unit or ratio."""
    u = unit.lower()
    if u == "percent":
        return "percent"
    if u == "share":
        return "share"
    if u.startswith("data unit"):
        return "data"
    return "ratio"


def metrics_block() -> str:
    lines = ["  const METRICS = {"]
    for k, v in MI.METRICS_INFO.items():
        row = {"name": v["name"], "unit": v["unit"], "kind": metric_kind(v["unit"])}
        lines.append(f"    {json.dumps(k)}: {json.dumps(row, ensure_ascii=False)},")
    lines.append("  };")
    return "\n".join(lines) + "\n"


def render_format_js(text: str) -> str:
    if not BLOCK.search(text):
        raise SystemExit("format.js: the @generated-begin/@generated-end METRICS markers are missing")
    return BLOCK.sub(lambda m: m.group(1) + metrics_block() + m.group(3), text, count=1)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="report only; do not write")
    a = ap.parse_args(argv)
    stale: list[str] = []
    fmt = SRC / "format.js"
    cur = fmt.read_text(encoding="utf-8")
    new = render_format_js(cur)
    if new != cur:
        stale.append(str(fmt.relative_to(ROOT)) + " (metric table)")
        if not a.check:
            fmt.write_text(new, encoding="utf-8", newline="\n")
    for name in FILES:
        s, d = SRC / name, DST / name
        if not d.is_file() or d.read_bytes() != s.read_bytes():
            stale.append(str(d.relative_to(ROOT)))
            if not a.check:
                DST.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(s, d)
    if a.check:
        print("shared UI files are current" if not stale else "out of date: " + ", ".join(stale))
        return 1 if stale else 0
    print("updated: " + ", ".join(stale) if stale else "nothing to do; shared UI files are current")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
