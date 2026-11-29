"""Downloads catalogue datasets from their verified sources into a folder (used by packaging/make_dist.py).

    python tools/fetch_datasets.py --dest build/datasets                 # every catalogue dataset of at most 10 MB
    python tools/fetch_datasets.py --dest build/datasets --max-mb 0 --ids m5_item_state

Each dataset comes from the catalogue's `source_url` (src/tsfstudio/data/catalog.yaml, written by tools/build_catalog.py):

* a Zenodo record of the Monash archive (https://zenodo.org/records/<id>): the record's file list is read from Zenodo's
  API, the .zip is downloaded and only the catalogue's .tsf member is extracted;
* a file on GitHub (https://github.com/<owner>/<repo>/blob/<ref>/<path>): downloaded from raw.githubusercontent.com;
* a GitHub release page (https://github.com/<owner>/<repo>/releases/tag/<tag>): the asset named like the catalogue file.

A file already in the folder with the catalogue's byte size is kept (so a cached folder is not downloaded again); a file in
web/data is copied from there. Every downloaded .tsf must have exactly the catalogue's byte size; a failed or mismatching
download is tried once more, then the run fails (exit code 1).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB_DATA = ROOT / "web" / "data"
DEFAULT_MAX_BYTES = 10 * 1000 * 1000          # "at most 10 MB": every catalogue file up to kdd_cup (9.9 MB)
USER_AGENT = "forecast-studio-build (dataset fetch)"


class FetchError(RuntimeError):
    pass


def _catalog():
    sys.path.insert(0, str(ROOT / "src"))
    from tsfstudio.catalog import load_catalog
    return load_catalog()


def small_entries(max_bytes: int = DEFAULT_MAX_BYTES, ids: list[str] | None = None) -> list:
    """The catalogue entries to fetch: the named ids, or every entry of at most max_bytes (smallest first)."""
    cat = _catalog()
    if ids:
        return [cat.get(i) for i in ids]
    return sorted((e for e in cat.entries if e.bytes <= max_bytes), key=lambda e: e.bytes)


def _get(url: str, timeout: float = 120) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _download(url: str, dst: Path, timeout: float = 300) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r, open(dst, "wb") as fh:
        shutil.copyfileobj(r, fh, 1 << 20)


def download_urls(source_url: str, file: str) -> tuple[str, str | None, str | None]:
    """(download URL, kind, expected checksum) for a catalogue source. kind: "zip" (extract `file`) or None (the .tsf itself)."""
    m = re.fullmatch(r"https://zenodo\.org/records/(\d+)", source_url or "")
    if m:
        meta = json.loads(_get(f"https://zenodo.org/api/records/{m.group(1)}", timeout=60))
        files = meta.get("files") or []
        stem = file[:-4]
        pick = (next((f for f in files if f["key"] == stem + ".zip"), None)
                or next((f for f in files if f["key"].endswith(".zip")), None)
                or next((f for f in files if f["key"] == file), None))
        if pick is None:
            raise FetchError(f"Zenodo record {m.group(1)} has no .zip or {file} (files: {[f['key'] for f in files]})")
        url = pick.get("links", {}).get("self") or f"https://zenodo.org/records/{m.group(1)}/files/{pick['key']}"
        return url, ("zip" if pick["key"].endswith(".zip") else None), pick.get("checksum")
    m = re.fullmatch(r"https://github\.com/([^/]+)/([^/]+)/blob/(.+)", source_url or "")
    if m:
        return f"https://raw.githubusercontent.com/{m.group(1)}/{m.group(2)}/{m.group(3)}", None, None
    m = re.fullmatch(r"https://github\.com/([^/]+)/([^/]+)/releases/tag/([^/]+)", source_url or "")
    if m:
        return f"https://github.com/{m.group(1)}/{m.group(2)}/releases/download/{m.group(3)}/{file}", None, None
    raise FetchError(f"no download rule for the source {source_url!r}")


def _check_md5(path: Path, checksum: str | None) -> None:
    if not checksum or not checksum.startswith("md5:"):
        return
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    if h.hexdigest() != checksum[4:]:
        raise FetchError(f"{path.name}: MD5 {h.hexdigest()} differs from the record's {checksum[4:]}")


def fetch_one(entry, dest: Path) -> str:
    """Puts entry.file into dest with the catalogue's byte size. Returns "present", "copied" or "downloaded"."""
    out = dest / entry.file
    if out.is_file() and out.stat().st_size == entry.bytes:
        return "present"
    local = WEB_DATA / entry.file
    if local.is_file() and local.stat().st_size == entry.bytes:
        shutil.copy2(local, out)
        return "copied"
    if not entry.source_url:
        raise FetchError(f"{entry.id}: no source_url in the catalogue")
    url, kind, checksum = download_urls(entry.source_url, entry.file)
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        raw = Path(tmp) / ("download.zip" if kind == "zip" else "download.tsf")
        _download(url, raw)
        _check_md5(raw, checksum)
        part = Path(tmp) / entry.file
        if kind == "zip":
            with zipfile.ZipFile(raw) as z:
                member = next((i for i in z.infolist() if Path(i.filename).name == entry.file and not i.is_dir()), None)
                if member is None:
                    raise FetchError(f"{entry.id}: {entry.file} is not in the downloaded zip ({z.namelist()[:5]})")
                if member.file_size != entry.bytes:
                    raise FetchError(f"{entry.id}: {entry.file} in the zip has {member.file_size:,} bytes, the catalogue "
                                     f"{entry.bytes:,}")
                with z.open(member) as src, open(part, "wb") as fh:      # only this member, under our own name
                    shutil.copyfileobj(src, fh, 1 << 20)
        else:
            raw.replace(part)
        size = part.stat().st_size
        if size != entry.bytes:
            raise FetchError(f"{entry.id}: downloaded {entry.file} has {size:,} bytes, the catalogue {entry.bytes:,}")
        part.replace(out)
    return "downloaded"


def fetch(dest: Path, entries, log=print, retries: int = 1, pause: float = 3.0) -> list[str]:
    """Fetches every entry into dest (see fetch_one), trying each failed one `retries` more times. Raises FetchError
    naming every dataset that still failed."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    done, failed = [], []
    for e in entries:
        for attempt in range(retries + 1):
            try:
                how = fetch_one(e, dest)
                log(f"  {e.id:<20} {e.bytes:>12,} bytes  {how}")
                done.append(e.id)
                break
            except Exception as exc:  # noqa: BLE001 - network, zip or size errors: retry, then report
                if attempt < retries:
                    log(f"  {e.id:<20} attempt {attempt + 1} failed ({exc}); retrying")
                    time.sleep(pause)
                else:
                    failed.append(f"{e.id}: {exc}")
    if failed:
        raise FetchError("could not fetch: " + "; ".join(failed))
    return done


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dest", required=True, help="folder for the .tsf files (kept between runs as a cache)")
    ap.add_argument("--max-mb", type=float, default=DEFAULT_MAX_BYTES / 1e6, help="largest file size in MB (10^6 bytes); default 10")
    ap.add_argument("--ids", nargs="*", help="catalogue ids to fetch instead of every file up to --max-mb")
    a = ap.parse_args(argv)
    entries = small_entries(int(a.max_mb * 1e6), a.ids)
    print(f"{len(entries)} datasets, {sum(e.bytes for e in entries) / 1e6:.1f} MB, into {a.dest}")
    try:
        fetch(Path(a.dest), entries)
    except FetchError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
