"""Writes web/learn.json: the texts of the browser page's method list and Learn tab.

Usage:  python tools/build_web_learn.py

The content is built by tsfstudio.app.learn.build_learn from the interface's own registry (src/tsfstudio/app/models_info.py),
the same function that serves the desktop application's Learn view (GET /api/learn), so both editions describe a method, a
measure and a reference in the same words. Only the local methods of the C++ engine are listed, because those are what the
browser build can run; each method carries the settings the C++ engine accepts. Run this again after models_info.py changes.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tsfstudio.app.learn import build_learn, cpp_settings  # noqa: E402
from tsfstudio.engines.cpp_engine import CppEngine  # noqa: E402


def main() -> int:
    out = build_learn(CppEngine.LOCAL_METHODS, cpp_settings)
    path = ROOT / "web" / "learn.json"
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    refs = out["references"]
    print(f"{path}: {len(out['models'])} methods, {len(out['metrics'])} measures, {len(refs)} references "
          f"({sum(1 for r in refs.values() if r['verified'])} checked against a bibliographic record)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
