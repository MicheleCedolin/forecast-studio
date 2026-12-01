"""The licence files reach every package and the browser page."""
import importlib.metadata as md
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _packaging(name):
    sys.path.insert(0, str(ROOT / "packaging"))
    try:
        return __import__(name)
    finally:
        sys.path.remove(str(ROOT / "packaging"))


def test_notice_and_licence_texts_match():
    """Every text named in NOTICE exists, and every text in licenses/ is named in NOTICE."""
    notice = (ROOT / "NOTICE").read_text(encoding="utf-8")
    texts = {f.name for f in (ROOT / "licenses").glob("*.txt")}
    assert texts and all((ROOT / "licenses" / t).stat().st_size > 500 for t in texts)
    assert [t for t in sorted(texts) if t not in notice] == []
    named = set(re.findall(r"licenses/([\w.-]+\.txt)", notice)) - {"DATA_SOURCES.txt"}     # written by make_dist
    assert named <= texts


def test_notice_names_existing_files():
    notice = (ROOT / "NOTICE").read_text(encoding="utf-8")
    paths = set(re.findall(r"(?:cpp/src|src/tsfstudio|web)/[\w/]+\.(?:cpp|hpp|py|R|yaml|md)", notice))
    assert len(paths) > 20
    assert [p for p in sorted(paths) if not (ROOT / p).is_file()] == []


def test_make_dist_adds_the_licences(tmp_path):
    make_dist = _packaging("make_dist")
    for _ in range(2):                                  # the workflow runs make_dist twice on the same folder
        make_dist.add_licences(tmp_path, ["nn5_weekly", "sample"], packages=("numpy", "openpyxl"))
    for name in ("LICENSE", "NOTICE"):
        assert (tmp_path / name).read_bytes() == (ROOT / name).read_bytes()
    out = tmp_path / "licenses"
    assert (out / "Apache-2.0.txt").is_file() and (out / "pandas").is_dir()
    for name in ("numpy", "openpyxl"):
        folder = out / "python" / f"{name}-{md.version(name)}"
        assert any(f.is_file() and f.stat().st_size > 300 for f in folder.rglob("*"))
    data = (out / "DATA_SOURCES.txt").read_text(encoding="utf-8")
    assert "nn5_weekly_dataset.tsf: https://zenodo.org/" in data and "sample.tsf: https://github.com/rakshitha123/" in data
    assert "creativecommons.org/licenses/by/4.0" in data


def test_make_dist_stops_without_a_package_licence(tmp_path):
    make_dist = _packaging("make_dist")
    with pytest.raises(ValueError, match="not installed"):
        make_dist.add_licences(tmp_path, ["nn5_weekly"], packages=("no-such-package-xyz",))


def test_make_dist_uses_the_packages_the_spec_recorded(tmp_path):
    make_dist = _packaging("make_dist")
    with pytest.raises(ValueError, match="bundled_packages.txt"):
        make_dist.add_licences(tmp_path, ["nn5_weekly"])
    (tmp_path / "_internal").mkdir()
    (tmp_path / "_internal" / "bundled_packages.txt").write_text("numpy\npandas\n", encoding="utf-8")
    assert make_dist.bundled_packages(tmp_path) == ["numpy", "pandas", "pyinstaller", "pyinstaller-hooks-contrib"]


def test_browser_page_links_the_licences():
    page = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    for link in ("LICENSE.txt", "NOTICE.txt", "data/README.md", "https://github.com/MicheleCedolin/forecast-studio"):
        assert f'href="{link}"' in page
    workflow = (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
    for step in ("cp LICENSE web/LICENSE.txt", "cp NOTICE web/NOTICE.txt", "cp -r licenses web/licenses"):
        assert step in workflow


def test_msix_needs_and_keeps_the_licences(tmp_path, monkeypatch):
    make_msix = _packaging("make_msix")
    dist, out = tmp_path / "app", tmp_path / "out"
    dist.mkdir()
    (dist / "ForecastStudio.exe").write_bytes(b"x")
    monkeypatch.setattr(sys, "argv", ["make_msix.py", "--dist", str(dist), "--version", "v0.2.0", "--out", str(out),
                                      "--layout-only"])
    assert make_msix.main() == 2                        # no licence files: no package
    _packaging("make_dist").add_licences(dist, ["nn5_weekly"], packages=("numpy",))
    assert make_msix.main() == 0
    for name in ("LICENSE", "NOTICE", "licenses/Apache-2.0.txt", "licenses/DATA_SOURCES.txt"):
        assert (out / "msix-layout" / name).is_file(), name
