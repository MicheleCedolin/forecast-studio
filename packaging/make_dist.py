"""Finish the PyInstaller output into the release folder and zip it.

    python packaging/make_dist.py --dist dist/ForecastStudio --version v0.1.1 --out dist [--data-cache build/datasets]

Adds LICENSE, NOTICE and licenses/ (with the licence files of Python and the bundled Python packages and the sources of
the datasets; the build fails when one is missing), README.txt (from packaging/README_dist.txt) and every catalogue dataset of at most 10 MB (28 files, about 36 MB;
owner's decision, 29 Nov 2026) to data/tsf, so they work out of the box. The nine files of web/data are copied from there;
the others are downloaded from their verified source (the dataset's Zenodo record in the Monash archive, or the archive's
GitHub for `sample`) by tools/fetch_datasets.py into --data-cache (files already there with the right size are not
downloaded again). Every .tsf must have exactly the catalogue's byte size; a failed download is tried once more, then the
build fails. The larger datasets stay listed in the app's Data step with a link to their source. Removes folders left by
test runs (runs, uploads, cache, examples), then writes ForecastStudio-<version>-win64.zip (top folder ForecastStudio/)
and prints its size and SHA-256. Used by .github/workflows/windows-package.yml and by hand.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as md
import re
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


WEB_DATA = ROOT / "web" / "data"
DEFAULT_CACHE = ROOT / "build" / "datasets"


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
    return done


# In every package besides the Python packages listed by the spec: PyInstaller's bootloader and run-time hooks.
BUILD_PACKAGES = ("pyinstaller", "pyinstaller-hooks-contrib")
_LICENCE_FILE = re.compile(r"LICEN[CS]E|COPYING|NOTICE|AUTHORS", re.IGNORECASE)


def bundled_packages(dist: Path) -> list[str]:
    """The Python packages in the bundle, as forecast_studio.spec recorded them."""
    f = dist / "_internal" / "bundled_packages.txt"
    names = f.read_text(encoding="utf-8").split() if f.is_file() else []
    if not names:
        raise ValueError(f"{f} is missing or empty: build the folder with packaging/forecast_studio.spec")
    return sorted({*names, *BUILD_PACKAGES}, key=str.lower)


def copy_package_licences(dst: Path, packages) -> list[str]:
    """The licence files of Python and of every package in `packages`, from the environment that builds the package."""
    done = []
    py = next((p for p in (Path(sys.base_prefix) / "LICENSE.txt", Path(sys.base_prefix) / "LICENSE") if p.is_file()), None)
    if py is not None:
        (dst / "Python").mkdir(parents=True, exist_ok=True)
        shutil.copy2(py, dst / "Python" / "LICENSE.txt")
        done.append("Python")
    elif sys.platform == "win32":
        raise ValueError(f"Python's LICENSE.txt not found in {sys.base_prefix}")
    for name in packages:
        try:
            dist = md.distribution(name)
        except md.PackageNotFoundError as exc:
            raise ValueError(f"{name}: not installed, so its licence files cannot be added") from exc
        found = False
        for f in dist.files or []:
            info = next((i for i, part in enumerate(f.parts) if part.endswith(".dist-info")), None)
            src = Path(dist.locate_file(f))
            if info is None or not _LICENCE_FILE.search(f.name) or not src.is_file():
                continue
            out = dst / f"{name}-{dist.version}" / Path(*f.parts[info + 1:])
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, out)
            found = True
        if not found:
            raise ValueError(f"{name} {dist.version}: no licence file found in its installation")
        done.append(name)
    return done


def add_licences(dist: Path, dataset_ids: list[str], packages=None) -> None:
    """LICENSE, NOTICE and licenses/ into the package folder, with the packages' licences and the datasets' sources."""
    for name in ("LICENSE", "NOTICE"):
        if not (ROOT / name).is_file():
            raise ValueError(f"{name} not found in {ROOT}")
        shutil.copy2(ROOT / name, dist / name)
    if not (ROOT / "licenses").is_dir():
        raise ValueError(f"licenses/ not found in {ROOT}")
    out = dist / "licenses"
    shutil.rmtree(out, ignore_errors=True)
    shutil.copytree(ROOT / "licenses", out)
    copy_package_licences(out / "python", bundled_packages(dist) if packages is None else packages)

    sys.path.insert(0, str(ROOT / "src"))
    from tsfstudio.catalog import load_catalog

    by_id = {e.id: e for e in load_catalog().entries}
    lines = ["Sources of the datasets in data/tsf (files unchanged). Licence: CC BY 4.0,",
             "https://creativecommons.org/licenses/by/4.0/ (as stated by each Zenodo record and, for sample.tsf, by the",
             "TSForecasting repository). The terms of the data's original owners may also apply. Please cite:",
             "Godahewa, R., Bergmeir, C., Webb, G. I., Hyndman, R. J., Montero-Manso, P. (2021). Monash Time Series",
             "Forecasting Archive. NeurIPS Datasets and Benchmarks. https://forecastingdata.org/", ""]
    for i in dataset_ids:
        if not by_id[i].source_url:
            raise ValueError(f"{i}: no source_url in the catalogue")
        lines.append(f"{by_id[i].file}: {by_id[i].source_url}")
    (out / "DATA_SOURCES.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _fetch_module():
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import fetch_datasets
    finally:
        sys.path.remove(str(ROOT / "tools"))
    return fetch_datasets


def bundle_datasets(dst: Path, cache: Path = DEFAULT_CACHE, max_bytes: int | None = None) -> list[str]:
    """Every catalogue dataset of at most max_bytes (default 10 MB) into dst: web/data's files are copied, the others are
    fetched into `cache` first (tools/fetch_datasets.py) and copied from there. Raises ValueError when one cannot be
    fetched or its size differs from the catalogue."""
    fd = _fetch_module()
    entries = fd.small_entries(fd.DEFAULT_MAX_BYTES if max_bytes is None else max_bytes)
    local = set(copy_datasets(dst))
    rest = [e for e in entries if e.id not in local]
    try:
        fd.fetch(Path(cache), rest)
    except fd.FetchError as exc:
        raise ValueError(str(exc)) from exc
    for e in rest:
        shutil.copy2(Path(cache) / e.file, dst / e.file)
    for e in entries:                                   # what goes into the zip, checked once more
        if (dst / e.file).stat().st_size != e.bytes:
            raise ValueError(f"{e.file}: {(dst / e.file).stat().st_size:,} bytes in data/tsf, the catalogue {e.bytes:,}")
    ids = [e.id for e in entries]
    print(f"data/tsf: {len(ids)} datasets, {sum(e.bytes for e in entries) / 1e6:.1f} MB ({', '.join(ids)})")
    return ids


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist", required=True, help="PyInstaller output folder (contains ForecastStudio.exe)")
    ap.add_argument("--version", required=True, help="e.g. v0.1.1 or 0.1.1")
    ap.add_argument("--out", required=True, help="folder for the zip")
    ap.add_argument("--data-cache", default=str(DEFAULT_CACHE), help="folder that keeps the downloaded datasets between builds")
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
        ids = bundle_datasets(dist / "data" / "tsf", Path(a.data_cache))
        add_licences(dist, ids)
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
