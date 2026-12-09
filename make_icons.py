"""Regenerate the Classroom Attendance app icons in the warm-gray theme.

Run:
    .\\.venv\\Scripts\\python.exe make_icons.py

The mark mirrors the ``CF`` brand tile used by the website header
(``assets/theme.css`` -> ``.cf-brand-mark``): a dark warm-gray gradient with a
cream monogram. Icons are written to ``assets/``:

* ``icon-180.png`` (Apple touch icon / PWA)
* ``icon-192.png`` (PWA manifest)
* ``icon-512.png`` (PWA manifest, also used as the maskable icon)
* ``app.png`` (launcher / docs)
* ``app.ico`` (Windows EXE and shortcut icon)
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "assets"

BRAND_DARK = (52, 50, 45)      # #34322d
BRAND_ACCENT = (139, 135, 126)  # #8b877e
CREAM = (247, 245, 240)        # #f7f5f0


def _font(size: int) -> ImageFont.FreeTypeFont:
    """Load a bold Segoe UI/Arial font, falling back to PIL's default."""
    for name in ("seguisb.ttf", "segoeuib.ttf", "arialbd.ttf"):
        path = Path("C:/Windows/Fonts") / name
        if path.exists():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default(size)


def _diagonal_gradient(size: int) -> Image.Image:
    """Build a full-bleed diagonal brand gradient."""
    gradient = Image.new("RGBA", (size, size))
    pixels = gradient.load()
    for y in range(size):
        for x in range(size):
            t = (x + y) / (2 * (size - 1))
            r = round(BRAND_DARK[0] + (BRAND_ACCENT[0] - BRAND_DARK[0]) * t)
            g = round(BRAND_DARK[1] + (BRAND_ACCENT[1] - BRAND_DARK[1]) * t)
            b = round(BRAND_DARK[2] + (BRAND_ACCENT[2] - BRAND_DARK[2]) * t)
            pixels[x, y] = (r, g, b, 255)
    return gradient


def _soft_highlight(size: int) -> Image.Image:
    """Add a subtle top-left glow so the flat gradient has depth."""
    highlight = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(highlight)
    steps = 14
    radius = int(size * 0.75)
    center = (int(size * 0.2), int(size * 0.16))
    for step in range(steps, 0, -1):
        alpha = int(10 * (step / steps) ** 2)
        r = radius - int(radius * 0.7 * step / steps)
        draw.ellipse(
            [
                center[0] - r,
                center[1] - r,
                center[0] + r,
                center[1] + r,
            ],
            fill=(255, 255, 255, alpha),
        )
    return highlight


def render_icon(size: int) -> Image.Image:
    """Render one square app icon with the centered CF monogram."""
    icon = _diagonal_gradient(size).convert("RGBA")
    icon.alpha_composite(_soft_highlight(size))
    draw = ImageDraw.Draw(icon)

    # Thin cream ring keeps the mark readable on light and dark taskbars.
    ring = int(size * 0.39)
    margin = int(size * 0.055)
    draw.ellipse(
        [margin, margin, size - margin, size - margin],
        outline=(CREAM[0], CREAM[1], CREAM[2], 40),
        width=max(1, int(size * 0.012)),
    )

    # Ensure maskable icons keep the monogram inside the safe zone.
    font = _font(int(ring * 1.15))
    text = "CF"
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    x = (size - (right - left)) / 2 - left
    y = (size - (bottom - top)) / 2 - top - int(size * 0.01)
    draw.text((x, y), text, font=font, fill=CREAM)

    return icon


def main() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)

    for size, name in (
        (180, "icon-180.png"),
        (192, "icon-192.png"),
        (512, "icon-512.png"),
        (256, "app.png"),
    ):
        image = render_icon(size)
        image.save(ASSETS_DIR / name, "PNG")
        print(f"wrote assets/{name} ({size}x{size})")

    # Windows .ico with the sizes Explorer, the taskbar and Alt+Tab use.
    base = render_icon(256)
    base.save(
        ASSETS_DIR / "app.ico",
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print("wrote assets/app.ico")


if __name__ == "__main__":
    main()
