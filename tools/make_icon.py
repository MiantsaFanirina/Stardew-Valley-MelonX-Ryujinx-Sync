"""Draw the SwitchSync app icon.

The mark is a dark rounded tile with two arrows that chase each other: one
save, two devices, always moving between them. The arrows are the same idea
the app does with files, so the icon says "sync" without a word.

Run from the project root:

    python tools/make_icon.py

It rewrites assets/switchsync.ico and assets/switchsync.png.
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 1024
OUTPUT = Path(__file__).resolve().parent.parent / "assets"

TOP = (126, 140, 255)  # #7e8cff
BOTTOM = (176, 107, 255)  # #b06bff
DARK = (11, 13, 16)  # #0b0d10


def _gradient(size: int) -> Image.Image:
    """A soft diagonal gradient, built small and scaled up."""
    small = Image.new("RGB", (32, 32))
    pixels = small.load()
    for y in range(32):
        for x in range(32):
            mix = (x + y) / 62
            pixels[x, y] = (
                int(TOP[0] + (BOTTOM[0] - TOP[0]) * mix),
                int(TOP[1] + (BOTTOM[1] - TOP[1]) * mix),
                int(TOP[2] + (BOTTOM[2] - TOP[2]) * mix),
            )
    return small.resize((size, size), Image.LANCZOS)


def _point(degrees: float, radius: float) -> tuple[float, float]:
    angle = math.radians(degrees)
    center = SIZE / 2
    return (center + radius * math.cos(angle), center + radius * math.sin(angle))


def _swap_arrows(draw: ImageDraw.ImageDraw) -> None:
    """Two thick bars that swap: one save, two devices.

    A swap mark reads at 16 px, where a pair of thin arcs turns to mush.
    """
    white = (255, 255, 255, 255)
    center = SIZE / 2
    bar = SIZE * 0.145
    length = SIZE * 0.50
    head = SIZE * 0.15
    left = center - length / 2
    right = center + length / 2
    top = center - SIZE * 0.20
    bottom = center + SIZE * 0.20

    # Upper bar travels right, lower bar travels left.
    draw.rounded_rectangle(
        (left, top - bar / 2, right - head * 0.9, top + bar / 2),
        radius=bar / 2,
        fill=white,
    )
    draw.polygon(
        [
            (right, top),
            (right - head, top - bar * 0.78),
            (right - head, top + bar * 0.78),
        ],
        fill=white,
    )
    draw.rounded_rectangle(
        (left + head * 0.9, bottom - bar / 2, right, bottom + bar / 2),
        radius=bar / 2,
        fill=white,
    )
    draw.polygon(
        [
            (left, bottom),
            (left + head, bottom - bar * 0.78),
            (left + head, bottom + bar * 0.78),
        ],
        fill=white,
    )


def _arrow(
    draw: ImageDraw.ImageDraw, start: float, end: float, radius: float, width: float
) -> None:
    """One arc with a triangular head that points along the arc."""
    box = (SIZE / 2 - radius, SIZE / 2 - radius, SIZE / 2 + radius, SIZE / 2 + radius)
    head_deg = math.degrees(width * 1.9 / radius)
    base = end - head_deg
    draw.arc(
        box,
        start=start,
        end=base + 0.5,
        fill=(255, 255, 255, 255),
        width=int(width),
    )
    tip = _point(end, radius)
    outer = _point(base, radius + width * 0.62)
    inner = _point(base, radius - width * 0.62)
    draw.polygon([tip, outer, inner], fill=(255, 255, 255, 255))


def build() -> Image.Image:
    tile = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    background = _gradient(SIZE).convert("RGBA")
    mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, SIZE - 1, SIZE - 1), radius=int(SIZE * 0.23), fill=255
    )
    tile.paste(background, (0, 0), mask)

    # A dark disc keeps the arrows readable at 16 px.
    draw = ImageDraw.Draw(tile)
    inset = int(SIZE * 0.105)
    draw.ellipse((inset, inset, SIZE - inset, SIZE - inset), fill=(*DARK, 240))

    _swap_arrows(draw)
    return tile


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    icon = build()
    icon.save(OUTPUT / "switchsync.png")
    icon.save(
        OUTPUT / "switchsync.ico",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print("Wrote", OUTPUT / "switchsync.png", "and", OUTPUT / "switchsync.ico")


if __name__ == "__main__":
    main()
