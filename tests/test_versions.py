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


def test_newest_entry_names_the_core_version():
    core = re.search(r'"tsfcore (\d+\.\d+\.\d+) \("', (ROOT / "cpp/src/capi.cpp").read_text(encoding="utf-8")).group(1)
    assert f"Contains tsfcore {core}." in _newest_entry()[1]


def test_newest_entry_has_release_notes():
    assert (ROOT / "packaging" / f"RELEASE_NOTES_{__version__}.md").is_file()
