"""One-off generator for the pre-made OG share card.

The site serves a single, pre-rendered card for every ``/og/*`` request
(see :mod:`backend.app.api.meta`). Nothing on the card varies day to day,
so it is committed as a static asset and re-rendered by hand only when
the branding changes::

    python -m app.og_card   # from the backend/ directory

This replaces the old per-plugin PIL pipeline (render + disk cache +
semaphore + rate limits) that produced a 10-15 MB allocation spike per
crawler request on the 1G server.
"""

from __future__ import annotations

import io
from pathlib import Path

BLUE = "#4cc9f0"
INK = "#070b10"
SURFACE = "#0e141c"
LINE = "#1e2a3a"
MUTED = "#8b9bb4"
WHITE = "#dbe6f3"
GOLD = "#f5b544"

# ASCII-only artwork: system fonts are enough, no CJK subset needed.
_FONTS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/arial.ttf",
]


def _font(size: int, bold: bool = False):
    from PIL import ImageFont

    candidates = _FONTS if bold else _FONTS[1::2] or _FONTS
    for candidate in candidates:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size=size)
    return ImageFont.load_default(size=size)


def render(fmt: str) -> bytes:
    from PIL import Image, ImageDraw

    width, height = 1200, 630
    image = Image.new("RGB", (width, height), INK)
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, width, 6], fill=BLUE)

    draw.text((100, 100), "HarnessPack", font=_font(72, bold=True), fill=BLUE)
    draw.text((100, 196), "DSH plugin star race / daily snapshot", font=_font(24), fill=MUTED)

    draw.rounded_rectangle([60, 260, 1140, 470], radius=24, fill=SURFACE, outline=LINE, width=2)
    draw.text((100, 306), "Daily GitHub star rankings for DSH plugins.", font=_font(44, bold=True), fill=WHITE)
    draw.text((100, 386), "Ranks by real star growth, not by ads.", font=_font(26), fill=GOLD)

    draw.text((100, 580), "harnesspack.dev", font=_font(20, bold=True), fill=MUTED)

    buffer = io.BytesIO()
    if fmt == "webp":
        image.save(buffer, format="WEBP", quality=88, method=5)
    else:
        image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def main() -> None:
    out = Path(__file__).resolve().parents[1] / "assets" / "og"
    out.mkdir(parents=True, exist_ok=True)
    (out / "card.png").write_bytes(render("png"))
    (out / "card.webp").write_bytes(render("webp"))
    print(f"written: {out / 'card.png'}")
    print(f"written: {out / 'card.webp'}")


if __name__ == "__main__":
    main()
