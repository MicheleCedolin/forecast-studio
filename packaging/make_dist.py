"""Finish the PyInstaller output into the release folder and zip it.

    python packaging/make_dist.py --dist dist/ForecastStudio --version v0.1.1 --out dist

Adds README.txt (from packaging/README_dist.txt) and the nine small Monash datasets of web/data (*.tsf, about 3 MB: NN5
weekly/daily, M1 monthly/quarterly/yearly, tourism quarterly, hospital, car parts, COVID deaths) to data/tsf, so they work
out of the box (each file's byte size is checked against the catalogue); the other catalogue datasets are listed in the
app's Data step with a link to their Zenodo record. Removes folders left by test runs (runs, uploads, cache, examples),
then writes ForecastStudio-<version>-win64.zip (top folder ForecastStudio/) and prints its size and SHA-256. Used by
.github/workflows/windows-package.yml and by hand.
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


WEB_DATA = ROOT / "web" / "data"


def copy_datasets(dst: Path) -> list[str]:
    """Copies web/data/*.tsf into dst; every file must be a catalogue entry with exactly the catalogue's byte size."""
    sys.path.insert(0, str(ROOT / "src"))
    from tsfstudio.catalog import load_catalog

    by_file = {e.file: e for e in load_catalog().entries}
    dst.mkdir(parents=True, exist_ok=True)
    done = []
    for f in sorted(WEB_DATA.glob("*.tsf")):
        e = by_file.get(f.name)
        if e is None or f.stat().st_size != e.bytes:
            raise ValueError(f"{f.name}: not in the catalogue or its size ({f.stat().st_size:,} bytes) differs from the "
                             f"catalogue's ({e.bytes if e else '?'} bytes)")
        shutil.copy2(f, dst / f.name)
        done.append(e.id)
    if not done:
        raise ValueError(f"no .tsf files in {WEB_DATA}")
    print(f"data/tsf: {len(done)} datasets ({', '.join(done)})")
    return done


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist", required=True, help="PyInstaller output folder (contains ForecastStudio.exe)")
    ap.add_argument("--version", required=True, help="e.g. v0.1.1 or 0.1.1")
    ap.add_argument("--out", required=True, help="folder for the zip")
    a = ap.parse_args()
    dist = Path(a.dist)
    if not (dist / "ForecastStudio.exe").is_file():
        print(f"ForecastStudio.exe not found in {dist}", file=sys.stderr)
        return 2
    version = a.version.lstrip("vV")

    for leftover in ("runs", "uploads", "cache", "examples"):
        shutil.rmtree(dist / leftover, ignore_errors=True)
    (dist / "README.txt").write_text((ROOT / "packaging" / "README_dist.txt").read_text(encoding="utf-8").format(version=version),
                                     encoding="utf-8")
    try:
        copy_datasets(dist / "data" / "tsf")
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 3

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    zpath = out / f"ForecastStudio-{version}-win64.zip"
    if zpath.exists():
        zpath.unlink()
    with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for f in sorted(dist.rglob("*")):
            arc = Path("ForecastStudio") / f.relative_to(dist)
            if f.is_dir():
                if not any(f.iterdir()):
                    z.writestr(arc.as_posix() + "/", "")
            else:
                z.write(f, arc.as_posix())
    h = hashlib.sha256()
    with open(zpath, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    size = zpath.stat().st_size
    (out / f"{zpath.name}.sha256").write_text(f"{h.hexdigest().upper()}  {zpath.name}\n", encoding="ascii")
    print(f"{zpath.name}: {size:,} bytes ({size / 2 ** 20:.1f} MB)")
    print(f"SHA-256: {h.hexdigest().upper()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
