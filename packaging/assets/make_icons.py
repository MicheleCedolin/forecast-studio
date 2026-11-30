"""Draws the Forecast Studio icon and writes the files the Windows package and the MSIX (Microsoft Store) package use.

The icon follows the app's design tokens (shared/tokens.css): a navy (--ink) tile, a white history line and a
highlighter-yellow (--hl) forecast band and line. Run once after a design change and commit the outputs:

    python packaging/assets/make_icons.py

Outputs (packaging/assets/): ForecastStudio.ico (16-256 px, for the executable) and ../msix/Assets/*.png (the MSIX logos).
Needs Pillow (not a build requirement: the generated files are committed).
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
INK, WHITE, HL = (0x12, 0x29, 0x4B, 255), (255, 255, 255, 255), (0xFF, 0xE4, 0x5C, 255)
BAND = (0x2A, 0x4A, 0x7A, 255)                     # --ink lightened: the forecast horizon
HISTORY = [(0.14, 0.62), (0.24, 0.50), (0.33, 0.58), (0.43, 0.40), (0.52, 0.49), (0.60, 0.34)]
FORECAST = [(0.60, 0.34), (0.72, 0.42), (0.86, 0.26)]


def tile(size: int, pad: float = 0.0, radius: float = 0.2) -> Image.Image:
    """Square icon of `size` px; `pad` leaves a transparent margin (fraction of the size)."""
    k = 4                                              # supersampling
    S = size * k
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    o = pad * S
    w = S - 2 * o
    d.rounded_rectangle([o, o, o + w, o + w], radius=radius * w, fill=INK)

    def pt(p):
        return (o + p[0] * w, o + p[1] * w)

    x0 = pt(FORECAST[0])[0]
    d.rectangle([x0, o + 0.16 * w, o + 0.90 * w, o + 0.80 * w], fill=BAND)   # forecast horizon band
    lw = max(int(0.065 * w), 2 * k)
    d.line([pt(p) for p in HISTORY], fill=WHITE, width=lw, joint="curve")
    d.line([pt(p) for p in FORECAST], fill=HL, width=lw, joint="curve")
    r = lw * 0.9
    cx, cy = pt(FORECAST[0])
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=HL)
    d.line([pt((0.12, 0.80)), pt((0.90, 0.80))], fill=(255, 255, 255, 120), width=max(lw // 3, k))   # axis
    return im.resize((size, size), Image.LANCZOS)


def wide(width: int, height: int) -> Image.Image:
    im = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    t = tile(height, pad=0.12)
    im.paste(t, ((width - height) // 2, 0), t)
    return im


def main() -> None:
    big = tile(256)
    big.save(HERE / "ForecastStudio.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    m = HERE.parent / "msix" / "Assets"
    m.mkdir(exist_ok=True)
    tile(50, pad=0.04).save(m / "StoreLogo.png")
    tile(44, pad=0.04).save(m / "Square44x44Logo.png")
    tile(256).save(m / "Square44x44Logo.targetsize-256_altform-unplated.png")
    tile(150, pad=0.16).save(m / "Square150x150Logo.png")
    wide(310, 150).save(m / "Wide310x150Logo.png")
    tile(300).save(HERE / "StoreListing300.png")         # Store listing logo, uploaded by hand
    print("written:", ", ".join(sorted(p.name for p in [*HERE.glob("*.ico"), *HERE.glob("*.png"), *m.glob("*.png")])))


if __name__ == "__main__":
    main()
