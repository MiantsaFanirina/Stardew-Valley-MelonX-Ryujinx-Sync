"""Draw the SwitchSync app icon.

The mark is one continuous ribbon folded into an S: two even arcs that meet in
the middle, one save moving from one device to the other. It is drawn on a
glass-dark squircle so it reads as a modern app icon, and the ribbon is thick
enough to stay legible at 16 px in the taskbar.

Run from the project root:

    python tools/make_icon.py

It rewrites assets/switchsync.ico and assets/switchsync.png.
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

SIZE = 1024
RENDER = 2048  # draw large, then downsample for clean edges
OUTPUT = Path(__file__).resolve().parent.parent / "assets"

# Background: midnight indigo warmed by two soft lights.
BASE_TOP = (31, 38, 82)  # #1f2652
BASE_BOTTOM = (13, 11, 30)  # #0d0b1e
GLOW_COOL = (91, 108, 255)  # #5b6cff
GLOW_WARM = (150, 92, 250)  # #965cfa
RIM_LIGHT = (235, 240, 255)

# Ribbon: icy at the top, lavender at the bottom, tied to the UI accent.
RIBBON_TOP = (243, 247, 255)  # #f3f7ff
RIBBON_MID = (201, 214, 255)  # #c9d6ff
RIBBON_BOTTOM = (190, 172, 255)  # #beacff
RIBBON_GLOW = (111, 128, 255)  # #6f80ff
SHADOW = (5, 6, 16)


def _lerp(first: tuple[float, ...], second: tuple[float, ...], t: float) -> tuple:
    return tuple(a + (b - a) * t for a, b in zip(first, second))


def _mix(first: tuple[int, int, int], second: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(int(a + (b - a) * t) for a, b in zip(first, second))


def _squircle_mask(size: int, exponent: float = 5.2, scale: float = 1.0) -> Image.Image:
    """A superellipse: the softer, more app-like rounded square."""
    mask = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(mask)
    steps = 1152
    points = []
    for index in range(steps):
        angle = math.tau * index / steps
        cos_a = math.cos(angle)
        sin_a = math.sin(angle)
        x = math.copysign(abs(cos_a) ** (2.0 / exponent), cos_a) * scale
        y = math.copysign(abs(sin_a) ** (2.0 / exponent), sin_a) * scale
        points.append(((x + 1) * size / 2, (y + 1) * size / 2))
    draw.polygon(points, fill=255)
    return mask


def _linear_gradient(size: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    small = Image.new("RGB", (1, 64))
    pixels = small.load()
    for y in range(64):
        pixels[0, y] = _mix(top, bottom, y / 63)
    return small.resize((size, size), Image.BILINEAR)


def _radial(size: int, center: tuple[float, float], radius: float, colour: tuple[int, int, int]) -> Image.Image:
    """A soft round light on its own transparent layer, built small."""
    small = Image.new("L", (64, 64), 0)
    pixels = small.load()
    cx, cy = center[0] * 64, center[1] * 64
    r = max(0.01, radius * 64)
    for y in range(64):
        for x in range(64):
            distance = math.hypot(x - cx, y - cy) / r
            if distance >= 1:
                continue
            pixels[x, y] = int(255 * (1 - distance) ** 2.1)
    mask = small.resize((size, size), Image.BILINEAR).filter(
        ImageFilter.GaussianBlur(size * 0.015)
    )
    mask = mask.point(lambda v: int(v * 0.5))
    layer = Image.new("RGBA", (size, size), (*colour, 0))
    layer.putalpha(mask)
    return layer


def _background(size: int) -> Image.Image:
    image = _linear_gradient(size, BASE_TOP, BASE_BOTTOM).convert("RGBA")
    image = Image.alpha_composite(image, _radial(size, (0.27, 0.18), 0.92, GLOW_COOL))
    image = Image.alpha_composite(image, _radial(size, (0.85, 0.92), 0.86, GLOW_WARM))
    return image


def _ribbon_points(size: int) -> tuple[list[tuple[float, float]], float]:
    """The S, as a dense polyline, plus its stroke width."""
    cx = size / 2
    yj = size / 2
    rx = size * 0.192
    ry = size * 0.162
    stroke = size * 0.112
    upper = (cx, yj - ry)
    lower = (cx, yj + ry)

    points: list[tuple[float, float]] = []
    # Upper loop: right shoulder, over the top, down the left, to the middle.
    for index in range(181):
        angle = math.radians(-68.0 - 196.0 * index / 180)
        points.append((upper[0] + rx * math.cos(angle), upper[1] + ry * math.sin(angle)))
    # Lower loop: from the middle, around the right, to the lower-left foot.
    for index in range(181):
        angle = math.radians(-90.0 + 196.0 * index / 180)
        points.append((lower[0] + rx * math.cos(angle), lower[1] + ry * math.sin(angle)))
    return points, stroke


def _ribbon_colour(t: float) -> tuple[int, int, int]:
    if t < 0.5:
        return _mix(RIBBON_TOP, RIBBON_MID, t / 0.5)
    return _mix(RIBBON_MID, RIBBON_BOTTOM, (t - 0.5) / 0.5)


def _paint_ribbon(
    size: int,
    points: list[tuple[float, float]],
    width: float,
    colours: list[tuple[int, int, int]] | tuple[int, int, int],
    alpha: int = 255,
) -> Image.Image:
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    radius = width / 2
    for index, point in enumerate(points):
        colour = colours[index] if isinstance(colours, list) else colours
        draw.ellipse(
            (point[0] - radius, point[1] - radius, point[0] + radius, point[1] + radius),
            fill=(*colour, alpha),
        )
    return layer


def build() -> Image.Image:
    size = RENDER
    mask = _squircle_mask(size)
    tile = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    tile.paste(_background(size).convert("RGBA"), (0, 0), mask)

    # A cool glass sheen along the top and a darker settle at the bottom.
    sheen = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    sheen_draw = ImageDraw.Draw(sheen)
    sheen_draw.ellipse(
        (-size * 0.35, -size * 0.72, size * 0.95, size * 0.34),
        fill=(*RIM_LIGHT, 26),
    )
    sheen = sheen.filter(ImageFilter.GaussianBlur(size * 0.09))
    sheen.putalpha(Image.composite(sheen.getchannel("A"), Image.new("L", (size, size), 0), mask))
    tile = Image.alpha_composite(tile, sheen)

    points, stroke = _ribbon_points(size)
    colours = [_ribbon_colour(index / (len(points) - 1)) for index in range(len(points))]

    # The ribbon floats: a blurred coloured glow, a soft drop shadow, then ink.
    glow = _paint_ribbon(size, points, stroke * 1.35, RIBBON_GLOW, 120)
    glow = glow.filter(ImageFilter.GaussianBlur(size * 0.02))
    glow.putalpha(Image.composite(glow.getchannel("A"), Image.new("L", (size, size), 0), mask))
    tile = Image.alpha_composite(tile, glow)

    shadow = _paint_ribbon(
        size,
        [(x + size * 0.004, y + size * 0.012) for x, y in points],
        stroke * 1.02,
        SHADOW,
        150,
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(size * 0.011))
    shadow.putalpha(Image.composite(shadow.getchannel("A"), Image.new("L", (size, size), 0), mask))
    tile = Image.alpha_composite(tile, shadow)

    ribbon = _paint_ribbon(size, points, stroke, colours)
    tile = Image.alpha_composite(tile, ribbon)

    # A thin catch-light along the upper edge gives the ribbon a soft 3D face.
    highlight = _paint_ribbon(
        size,
        [(x - size * 0.002, y - size * 0.006) for x, y in points],
        stroke * 0.30,
        (255, 255, 255),
        105,
    )
    highlight = highlight.filter(ImageFilter.GaussianBlur(size * 0.005))
    highlight.putalpha(Image.composite(highlight.getchannel("A"), Image.new("L", (size, size), 0), mask))
    tile = Image.alpha_composite(tile, highlight)

    # Inner rim: light on top, a whisper of dark at the bottom. The ring hugs
    # the squircle instead of tracing a circle that would dip inside corners.
    outer = _squircle_mask(size, scale=0.988)
    inner = _squircle_mask(size, scale=0.968)
    ring = ImageChops.subtract(outer, inner).filter(ImageFilter.GaussianBlur(size * 0.0012))
    top_ramp = Image.new("L", (1, size), 0)
    bottom_ramp = Image.new("L", (1, size), 0)
    for y in range(size):
        t = y / (size - 1)
        if t < 0.5:
            top_ramp.putpixel((0, y), int(255 * (1 - t / 0.5) ** 1.4))
        else:
            bottom_ramp.putpixel((0, y), int(90 * ((t - 0.5) / 0.5) ** 2))
    light_mask = ImageChops.multiply(ring, top_ramp.resize((size, size)))
    light = Image.new("RGBA", (size, size), (*RIM_LIGHT, 0))
    light.putalpha(light_mask.point(lambda v: int(v * 0.45)))
    tile = Image.alpha_composite(tile, light)

    dark_mask = ImageChops.multiply(ring, bottom_ramp.resize((size, size)))
    dark = Image.new("RGBA", (size, size), (4, 5, 14, 0))
    dark.putalpha(dark_mask.point(lambda v: int(v * 0.55)))
    tile = Image.alpha_composite(tile, dark)

    return tile.resize((SIZE, SIZE), Image.LANCZOS)


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    icon = build()
    icon.save(OUTPUT / "switchsync.png")
    icon.save(
        OUTPUT / "switchsync.ico",
        sizes=[
            (16, 16),
            (24, 24),
            (32, 32),
            (48, 48),
            (64, 64),
            (128, 128),
            (256, 256),
        ],
    )
    print("Wrote", OUTPUT / "switchsync.png", "and", OUTPUT / "switchsync.ico")


if __name__ == "__main__":
    main()
