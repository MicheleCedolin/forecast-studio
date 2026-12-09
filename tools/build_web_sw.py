"""Writes the precache list of the browser page's service worker (web/sw.js) for publication.

Run after the page is complete (tsfcore built, licence texts copied, __BUILD__ stamped), as the last step of
.github/workflows/pages.yml:

    python tools/build_web_sw.py

Every file under web/ is listed except the example datasets (*.tsf, cached by the worker only when used) and the
service worker itself. BUILD is a hash of the listed files' contents, so any change to any of them installs a new
worker and replaces the offline copy in one step.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
BEGIN, END = "// @@PRECACHE-BEGIN", "// @@PRECACHE-END"


def page_files(web: Path = WEB) -> list[str]:
    out = []
    for p in sorted(web.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(web).as_posix()
        if rel in ("sw.js", "sample.tsf") or rel.startswith(".") or rel.lower().endswith(".tsf"):
            continue
        out.append(rel)
    return out


def block(web: Path = WEB) -> str:
    files = page_files(web)
    h = hashlib.sha256()
    for rel in files:
        h.update(rel.encode() + b"\0" + (web / rel).read_bytes() + b"\0")
    return "\n".join([BEGIN, f"const BUILD = '{h.hexdigest()[:12]}';",
                      "const FILES = " + json.dumps(files, indent=2) + ";", END])


def main() -> int:
    sw = WEB / "sw.js"
    text = sw.read_text(encoding="utf-8")
    new, n = re.subn(re.escape(BEGIN) + r".*?" + re.escape(END), lambda _m: block(), text, flags=re.S)
    if n != 1:
        print("web/sw.js: precache markers not found", file=sys.stderr)
        return 1
    sw.write_text(new, encoding="utf-8")
    print(f"web/sw.js: {len(page_files())} files precached")
    return 0


if __name__ == "__main__":
    sys.exit(main())
