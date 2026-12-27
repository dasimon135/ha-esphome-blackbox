"""Generate the ESPHome Blackbox brand icon.

Home Assistant (>= 2026.3) loads a custom integration's brand images from
``custom_components/<domain>/brand/``, ahead of the ``home-assistant/brands``
CDN, so no pull request to that repository is needed:

- ``icon.png`` (256x256) / ``icon@2x.png`` (512x512): the square icon.
- ``logo.png`` / ``logo@2x.png``: the integration-page logo (a copy of the
  square icon; the project has no separate wordmark).

The motif is original and uses no ESPHome artwork. A flight recorder is
orange, not black, so the mark is an orange recorder on a dark field. The
trace across it is a node's connection: alive, then a gap (the outage), then
alive again. The gap is what the integration records.

Run with a Python that has Pillow::

    python scripts/make_icon.py
"""

from __future__ import annotations

import os

from PIL import Image, ImageDraw, ImageFilter

# Draw large, then downscale with LANCZOS for clean edges.
SS = 4
OUT = os.path.join(
    os.path.dirname(os.path.dirname(__file__)),
    "custom_components",
    "esphome_blackbox",
    "brand",
)

BG_TOP = (24, 28, 38)
BG_BOTTOM = (38, 44, 58)
BOX_TOP = (255, 138, 36)  # flight-recorder orange
BOX_BOTTOM = (232, 96, 16)
TRACE = (255, 250, 242)
GAP = (88, 44, 8)  # the missing stretch, darker than the box


def _vertical_gradient(size: int, top: tuple, bottom: tuple) -> Image.Image:
    column = Image.new("RGB", (1, size))
    px = column.load()
    for y in range(size):
        t = y / (size - 1)
        px[0, y] = tuple(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
    return column.resize((size, size))


def _rounded_mask(size: int, box: list[float], radius: float) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(box, radius=radius, fill=255)
    return mask


def _polyline(draw: ImageDraw.ImageDraw, points: list, width: int) -> None:
    draw.line(points, fill=(*TRACE, 255), width=width, joint="curve")
    r = width / 2
    for x, y in (points[0], points[-1]):
        draw.ellipse([x - r, y - r, x + r, y + r], fill=(*TRACE, 255))


def build(size_out: int) -> Image.Image:
    s = size_out * SS
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    img.paste(
        _vertical_gradient(s, BG_TOP, BG_BOTTOM),
        (0, 0),
        _rounded_mask(s, [0, 0, s - 1, s - 1], s * 0.22),
    )

    # The recorder: an orange block with a soft shadow under it.
    box = [s * 0.14, s * 0.27, s * 0.86, s * 0.73]
    shadow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        [box[0], box[1] + s * 0.03, box[2], box[3] + s * 0.03],
        radius=s * 0.09,
        fill=(0, 0, 0, 150),
    )
    img = Image.alpha_composite(img, shadow.filter(ImageFilter.GaussianBlur(s * 0.03)))
    img.paste(
        _vertical_gradient(s, BOX_TOP, BOX_BOTTOM),
        (0, 0),
        _rounded_mask(s, box, s * 0.09),
    )

    d = ImageDraw.Draw(img)
    mid = s * 0.50
    w = int(s * 0.034)

    # Before the outage: flat, one beat, flat.
    _polyline(
        d,
        [
            (s * 0.21, mid),
            (s * 0.27, mid),
            (s * 0.31, mid - s * 0.11),
            (s * 0.36, mid + s * 0.11),
            (s * 0.40, mid),
            (s * 0.43, mid),
        ],
        w,
    )
    # The outage: three dim dots where the trace should be.
    r = w * 0.42
    for x in (0.495, 0.55, 0.605):
        d.ellipse([s * x - r, mid - r, s * x + r, mid + r], fill=(*GAP, 255))
    # After it: the node is back.
    _polyline(
        d,
        [
            (s * 0.665, mid),
            (s * 0.69, mid),
            (s * 0.72, mid - s * 0.07),
            (s * 0.75, mid),
            (s * 0.79, mid),
        ],
        w,
    )

    return img.resize((size_out, size_out), Image.LANCZOS)


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    icon = build(256)
    icon_2x = build(512)
    icon.save(os.path.join(OUT, "icon.png"))
    icon_2x.save(os.path.join(OUT, "icon@2x.png"))
    icon.save(os.path.join(OUT, "logo.png"))
    icon_2x.save(os.path.join(OUT, "logo@2x.png"))
    print("wrote icon.png, icon@2x.png, logo.png, logo@2x.png to", OUT)


if __name__ == "__main__":
    main()
