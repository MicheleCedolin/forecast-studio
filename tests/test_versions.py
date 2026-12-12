"""The version numbers agree with each other and with CHANGELOG.md (its section "Versions" has the rules)."""
import re
from pathlib import Path

from tsfstudio import __version__

ROOT = Path(__file__).resolve().parents[1]


def _newest_entry():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    entries = re.split(r"^## (?=\d)", text, flags=re.M)[1:]
    return re.match(r"\d+\.\d+\.\d+", entries[0]).group(0), entries[0]


def test_one_application_version():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(r'^version = "([^"]+)"', pyproject, flags=re.M).group(1) == __version__
    assert _newest_entry()[0] == __version__
    citation = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    assert re.search(r"^version: (\S+)$", citation, flags=re.M).group(1) == __version__
    # a released version has its date in CHANGELOG.md ("## X.Y.Z (YYYY-MM-DD)") and the same date in CITATION.cff
    released = re.match(r"\S+ \((\d{4}-\d{2}-\d{2})\)", _newest_entry()[1])
    cited = re.search(r'^date-released: "(\d{4}-\d{2}-\d{2})"$', citation, flags=re.M)
    assert (released.group(1) if released else None) == (cited.group(1) if cited else None)


def test_newest_entry_names_the_core_version():
    core = re.search(r'"tsfcore (\d+\.\d+\.\d+) \("', (ROOT / "cpp/src/capi.cpp").read_text(encoding="utf-8")).group(1)
    assert f"Contains tsfcore {core}." in _newest_entry()[1]


def test_newest_entry_has_release_notes():
    assert (ROOT / "packaging" / f"RELEASE_NOTES_{__version__}.md").is_file()


def test_browser_citation_box_follows_citation_cff():
    """The "How to cite" box of both browser pages names the version, year and DOI of CITATION.cff."""
    citation = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    version = re.search(r"^version: (\S+)$", citation, flags=re.M).group(1)
    doi = re.search(r"^doi: (\S+)$", citation, flags=re.M).group(1)
    released = re.search(r'^date-released: "(\d{4})-', citation, flags=re.M)
    for page in ("index.html", "desktop.html"):
        html = (ROOT / "web" / page).read_text(encoding="utf-8")
        box = html[html.index('id="cite"'):html.index("</section>", html.index('id="cite"'))]
        assert f"(Version {version})" in box and f"version   = {{{version}}}" in box, page
        assert f"https://doi.org/{doi}" in box and f"doi       = {{{doi}}}" in box, page
        if released:
            assert f"Cedolin, M. ({released.group(1)})" in box and f"year      = {{{released.group(1)}}}" in box, page
