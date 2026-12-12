"""Draws the Forecast Studio icon and writes the files the Windows package and the MSIX (Microsoft Store) package use.

The icon follows the app's design tokens (shared/tokens.css): a navy (--ink) tile, a white history line and a
highlighter-yellow (--hl) forecast band and line. Run once after a design change and commit the outputs:

    python packaging/assets/make_icons.py

Outputs (packaging/assets/): ForecastStudio.ico (16-256 px, for the executable), ../msix/Assets/*.png (the MSIX logos)
and ../../web/icons/*.png (the browser edition as an installable web app, PWA: manifest icons, the maskable icon whose
motif stays inside the central safe zone, and the opaque Apple touch icon for iPhone and iPad home screens).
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


def tile(size: int, pad: float = 0.0, radius: float = 0.22, inset: float = 0.0,
         motif: bool = True) -> Image.Image:
    """The icon: a navy tile, a white history line ending in a yellow dot from which a forecast fan (prediction
    intervals) and the point forecast open. `pad` leaves a transparent margin (fraction of the size); `inset` shrinks
    the drawing inside the tile (fraction of the tile on each side), for maskable icons whose edges are cropped."""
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
    if not motif:
        d = ImageDraw.Draw(Image.new("RGBA", (S, S)))          # draw the motif nowhere: the bare tile
    mo, mw = o + inset * w, w * (1 - 2 * inset)                # the motif's square

    def pt(p):
        return (mo + p[0] * mw, mo + p[1] * mw)

    small = size <= 32
    for half, alpha in (FAN[:2] if small else FAN):
        d.polygon([pt(ORIGIN), pt((END[0], END[1] - half)), pt((END[0], END[1] + half))], fill=HL + (alpha + (40 if small else 0),))
    lw = int((0.10 if small else 0.07) * mw)
    d.line([pt(p) for p in (HISTORY_SMALL if small else HISTORY)], fill=WHITE + (255,), width=lw, joint="curve")
    d.line([pt(ORIGIN), pt(END)], fill=HL + (255,), width=int(lw * 0.8))
    r = lw * 0.95
    cx, cy = pt(ORIGIN)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=HL + (255,), outline=INK + (255,), width=max(k, int(lw * 0.25)))
    mask = Image.new("L", (S, S), 0)                          # clip everything to the rounded tile
    ImageDraw.Draw(mask).rounded_rectangle([o, o, o + w, o + w], radius=radius * w, fill=255)
    g.putalpha(ImageChops.multiply(g.getchannel("A"), mask))
    return g.resize((size, size), Image.LANCZOS)


def opaque(size: int, **kw) -> Image.Image:
    """The tile with the forecast fan blended onto the navy rather than left translucent (the .ico and MSIX logos keep
    the translucent fan): for home-screen icons, which are shown on any wallpaper or, on iOS, on black."""
    return Image.alpha_composite(tile(size, motif=False, **kw), tile(size, **kw))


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
    web = HERE.parent.parent / "web" / "icons"
    web.mkdir(exist_ok=True)
    opaque(192).save(web / "icon-192.png")                   # manifest "any": the rounded tile, as on Windows
    opaque(512).save(web / "icon-512.png")
    # maskable (Android crops to a circle or squircle): full bleed, motif within the central safe circle (r = 40 %)
    opaque(512, radius=0.0, inset=0.18).save(web / "maskable-512.png")
    opaque(192, radius=0.0, inset=0.18).save(web / "maskable-192.png")
    # Apple touch icon: opaque and square (iOS rounds the corners itself; transparency would turn black)
    opaque(180, radius=0.0, inset=0.08).convert("RGB").save(web / "apple-touch-icon.png")
    print("written:", ", ".join(sorted(p.name for p in [*HERE.glob("*.ico"), *HERE.glob("*.png"), *m.glob("*.png"), *web.glob("*.png")])))


if __name__ == "__main__":
    main()
