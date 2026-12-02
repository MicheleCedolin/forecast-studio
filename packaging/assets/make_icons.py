"""Draws the Forecast Studio icon and writes the files the Windows package and the MSIX (Microsoft Store) package use.

The icon follows the app's design tokens (shared/tokens.css): a navy (--ink) tile, a white history line and a
highlighter-yellow (--hl) forecast band and line. Run once after a design change and commit the outputs:

    python packaging/assets/make_icons.py

Outputs (packaging/assets/): ForecastStudio.ico (16-256 px, for the executable) and ../msix/Assets/*.png (the MSIX logos).
Needs Pillow (not a build requirement: the generated files are committed).
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

HERE = Path(__file__).resolve().parent
INK, INK2 = (0x12, 0x29, 0x4B), (0x1E, 0x3F, 0x72)        # --ink and a lighter navy (vertical gradient)
WHITE, HL = (255, 255, 255), (0xFF, 0xE4, 0x5C)              # history line, --hl (forecast)
ORIGIN = (0.52, 0.44)                                        # forecast origin: end of history, apex of the fan
HISTORY = [(0.10, 0.70), (0.19, 0.58), (0.27, 0.64), (0.36, 0.50), (0.44, 0.56), ORIGIN]
HISTORY_SMALL = [(0.10, 0.70), (0.27, 0.58), (0.38, 0.62), ORIGIN]      # fewer turns for 32 px and below
END = (0.86, 0.32)                                           # point forecast at the horizon
FAN = ((0.22, 70), (0.14, 115), (0.07, 175))                 # prediction-interval half-widths and opacities


def tile(size: int, pad: float = 0.0, radius: float = 0.22) -> Image.Image:
    """The icon: a navy tile, a white history line ending in a yellow dot from which a forecast fan (prediction
    intervals) and the point forecast open. `pad` leaves a transparent margin (fraction of the size)."""
    k = 4                                                     # supersampling
    S = size * k
    o = pad * S
    w = S - 2 * o
    g = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(g)
    for y in range(int(o), int(o + w) + 1):                   # vertical gradient
        t = (y - o) / max(w, 1)
        gd.line([(o, y), (o + w, y)], fill=tuple(int(INK[i] * (1 - t) + INK2[i] * t) for i in range(3)) + (255,))
    d = ImageDraw.Draw(g, "RGBA")

    def pt(p):
        return (o + p[0] * w, o + p[1] * w)

    small = size <= 32
    for half, alpha in (FAN[:2] if small else FAN):
        d.polygon([pt(ORIGIN), pt((END[0], END[1] - half)), pt((END[0], END[1] + half))], fill=HL + (alpha + (40 if small else 0),))
    lw = int((0.10 if small else 0.07) * w)
    d.line([pt(p) for p in (HISTORY_SMALL if small else HISTORY)], fill=WHITE + (255,), width=lw, joint="curve")
    d.line([pt(ORIGIN), pt(END)], fill=HL + (255,), width=int(lw * 0.8))
    r = lw * 0.95
    cx, cy = pt(ORIGIN)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=HL + (255,), outline=INK + (255,), width=max(k, int(lw * 0.25)))
    mask = Image.new("L", (S, S), 0)                          # clip everything to the rounded tile
    ImageDraw.Draw(mask).rounded_rectangle([o, o, o + w, o + w], radius=radius * w, fill=255)
    g.putalpha(ImageChops.multiply(g.getchannel("A"), mask))
    return g.resize((size, size), Image.LANCZOS)


def wide(width: int, height: int) -> Image.Image:
    im = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    t = tile(height, pad=0.12)
    im.paste(t, ((width - height) // 2, 0), t)
    return im


def main() -> None:
    sizes = (16, 24, 32, 48, 64, 128, 256)
    frames = [tile(n) for n in sizes]                         # each size drawn on its own (thicker lines when small)
    frames[-1].save(HERE / "ForecastStudio.ico", sizes=[(n, n) for n in sizes], append_images=frames[:-1])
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
