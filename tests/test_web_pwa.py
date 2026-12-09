"""The browser page as an installable web app (PWA): manifest, icons, service worker and its publication step.

What Chrome/Edge/Android need to offer installation and what PWABuilder needs to package the page for app stores:
a manifest with name, short_name, start_url, scope, display, id and 192/512 px icons (one of them maskable), a service
worker, and links from the page. tools/build_web_sw.py must list the page's files, leave the example datasets out
(they are cached when used) and run in the publishing workflow after the version stamp.
"""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def _builder():
    spec = importlib.util.spec_from_file_location("build_web_sw", ROOT / "tools" / "build_web_sw.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_manifest_is_installable():
    m = json.loads((WEB / "manifest.webmanifest").read_text(encoding="utf-8"))
    for key in ("id", "name", "short_name", "start_url", "scope", "display", "icons", "theme_color", "background_color", "description"):
        assert m.get(key), f"manifest: {key} missing"
    assert m["display"] in ("standalone", "fullscreen", "minimal-ui")
    assert len(m["short_name"]) <= 15                      # shown under the home-screen icon
    sizes = {(i["sizes"], i.get("purpose", "any")) for i in m["icons"]}
    assert ("192x192", "any") in sizes and ("512x512", "any") in sizes and ("512x512", "maskable") in sizes


def test_manifest_icons_exist_with_their_sizes():
    Image = pytest.importorskip("PIL.Image")
    m = json.loads((WEB / "manifest.webmanifest").read_text(encoding="utf-8"))
    for icon in m["icons"]:
        p = WEB / icon["src"]
        assert p.is_file(), icon["src"]
        w, h = (int(x) for x in icon["sizes"].split("x"))
        with Image.open(p) as im:
            assert im.size == (w, h), icon["src"]
            if icon.get("purpose") == "maskable":        # full bleed: no transparent corners
                assert im.convert("RGBA").getpixel((0, 0))[3] == 255
    with Image.open(WEB / "icons" / "apple-touch-icon.png") as im:
        assert im.size == (180, 180) and im.mode == "RGB"   # iOS shows transparency as black


@pytest.mark.parametrize("page", ["index.html", "desktop.html"])
def test_pages_link_the_manifest(page):
    html = (WEB / page).read_text(encoding="utf-8")
    assert '<link rel="manifest" href="manifest.webmanifest">' in html
    assert 'rel="apple-touch-icon" href="icons/apple-touch-icon.png"' in html
    assert '<meta name="theme-color"' in html


def test_browser_page_loads_the_installer_script():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert '<script src="pwa.js?v=__BUILD__"></script>' in html
    js = (WEB / "pwa.js").read_text(encoding="utf-8")
    assert "register('sw.js'" in js and "beforeinstallprompt" in js and "Add to Home Screen" in js


def test_service_worker_is_empty_in_the_repository():
    sw = (WEB / "sw.js").read_text(encoding="utf-8")
    assert re.search(r"// @@PRECACHE-BEGIN\nconst BUILD = 'dev';\nconst FILES = \[\];\n// @@PRECACHE-END", sw)


def test_precache_list(tmp_path):
    b = _builder()
    for rel, data in {"index.html": "<p>", "app.js": "1", "sw.js": "x", "icons/icon-192.png": "png",
                      "data/index.json": "[]", "data/m1_yearly_dataset.tsf": "big", "tsfcore.wasm": "w"}.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(data)
    files = b.page_files(tmp_path)
    assert files == ["app.js", "data/index.json", "icons/icon-192.png", "index.html", "tsfcore.wasm"]
    first = b.block(tmp_path)
    assert first.startswith(b.BEGIN) and first.endswith(b.END)
    (tmp_path / "app.js").write_text("2")
    assert b.block(tmp_path) != first                    # any change gives a new BUILD


def test_published_files_are_all_listed():
    files = _builder().page_files()
    for rel in ("index.html", "desktop.html", "app.js", "pwa.js", "worker.js", "convert.js", "features.js", "learn.json",
                "manifest.webmanifest", "shared/tokens.css", "icons/icon-512.png", "data/index.json"):
        assert rel in files, rel
    assert not any(f.endswith(".tsf") for f in files) and "sw.js" not in files


def test_workflow_builds_the_precache_after_the_stamp():
    wf = (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
    stamp = wf.index('sed -i "s/__BUILD__/')
    assert "web/pwa.js" in wf[stamp:wf.index("\n", stamp)]
    assert stamp < wf.index("python3 tools/build_web_sw.py") < wf.index("upload-pages-artifact")


@pytest.mark.parametrize("page", ["index.html", "desktop.html"])
def test_page_head_is_closed(page):
    """Every <style> is closed before </head> (an unclosed one swallows the whole page, scripts included)."""
    html = (WEB / page).read_text(encoding="utf-8")
    head = html[: html.index("</head>")]
    assert head.count("<style>") == head.count("</style>") >= 1
