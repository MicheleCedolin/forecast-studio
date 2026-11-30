"""Builds the MSIX package for the Microsoft Store from the packaged app folder (dist/ForecastStudio after make_dist).

    python packaging/make_msix.py --dist dist/ForecastStudio --version v0.2.0 --out dist

The Store signs the package when it is published, so the .msix is left unsigned. Its identity comes from Partner
Center (Apps and games > the app > Product identity) and is passed in environment variables, which the workflow fills
from the repository variables of the same names:

    MSIX_IDENTITY_NAME           Package/Identity/Name, e.g. 12345MicheleCedolin.ForecastStudio
    MSIX_PUBLISHER               Package/Identity/Publisher, e.g. CN=XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX
    MSIX_PUBLISHER_DISPLAY_NAME  Package/Properties/PublisherDisplayName, e.g. Michele Cedolin

Without them test values are used (such a package cannot be uploaded to the Store). makeappx.exe comes from the
Windows SDK (present on GitHub's Windows machines); --makeappx gives another path.
"""
from __future__ import annotations

import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
TEST_IDENTITY = {"identity_name": "ForecastStudio.Test", "publisher": "CN=ForecastStudioTest",
                 "publisher_display_name": "Forecast Studio (test build)"}


def msix_version(tag: str) -> str:
    """v0.2.0 -> 0.2.0.0 (the Store requires the fourth part to be 0)."""
    m = re.match(r"v?(\d+)\.(\d+)\.(\d+)", tag)
    return ".".join(m.groups()) + ".0" if m else "0.0.1.0"


def find_makeappx() -> str | None:
    found = shutil.which("makeappx")
    if found:
        return found
    pf = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    cands = sorted(glob.glob(os.path.join(pf, "Windows Kits", "10", "bin", "10.*", "x64", "makeappx.exe")))
    return cands[-1] if cands else None


def manifest(version: str) -> tuple[str, bool]:
    vals = {k: os.environ.get(f"MSIX_{k.upper()}", "").strip() for k in TEST_IDENTITY}
    test = not all(vals.values())
    if test:
        vals = dict(TEST_IDENTITY)
    vals = {k: escape(v, {'"': "&quot;"}) for k, v in vals.items()}
    text = (HERE / "msix" / "AppxManifest.xml").read_text(encoding="utf-8")
    vals["version"] = version
    for k, v in vals.items():
        text = text.replace("{" + k + "}", v)
    return text, test


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist", required=True, help="the app folder (contains ForecastStudio.exe)")
    ap.add_argument("--version", required=True, help="release tag, e.g. v0.2.0")
    ap.add_argument("--out", required=True, help="folder for the .msix")
    ap.add_argument("--makeappx", default=None)
    ap.add_argument("--layout-only", action="store_true", help="write the package layout but do not call makeappx")
    a = ap.parse_args()
    dist = Path(a.dist)
    if not (dist / "ForecastStudio.exe").is_file():
        print(f"ForecastStudio.exe not found in {dist}", file=sys.stderr)
        return 2
    version = msix_version(a.version)
    out = Path(a.out)
    layout = out / "msix-layout"
    shutil.rmtree(layout, ignore_errors=True)
    shutil.copytree(dist, layout)
    for leftover in ("runs", "uploads"):                 # written to %LOCALAPPDATA% in an MSIX installation
        shutil.rmtree(layout / leftover, ignore_errors=True)
    shutil.copytree(HERE / "msix" / "Assets", layout / "Assets")
    text, test = manifest(version)
    (layout / "AppxManifest.xml").write_text(text, encoding="utf-8")
    if test:
        print("NOTE: MSIX_* variables not set: test identity (not uploadable to the Store)")
    if a.layout_only:
        print(f"layout: {layout}")
        return 0
    tool = a.makeappx or find_makeappx()
    if not tool:
        print("makeappx.exe not found (Windows SDK)", file=sys.stderr)
        return 3
    pkg = out / f"ForecastStudio-{version.rsplit('.', 1)[0]}-x64{'-test' if test else ''}.msix"
    if pkg.exists():
        pkg.unlink()
    subprocess.run([tool, "pack", "/d", str(layout), "/p", str(pkg), "/o"], check=True)
    shutil.rmtree(layout, ignore_errors=True)
    print(f"{pkg.name}: {pkg.stat().st_size / 2 ** 20:.1f} MB (unsigned; the Store signs it)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
