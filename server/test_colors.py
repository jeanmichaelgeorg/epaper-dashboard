"""Render a colour test card to inspect what the e-paper panel can show.

Generates an 800x480 PNG with:
  - the 6 native palette colours as solid blocks
  - a black->white grey ramp (un-dithered)
  - the same ramp dithered through Floyd-Steinberg into the 6-colour palette
  - small text in each colour for legibility check

Run on the Pi:
    python3 test_colors.py        # writes /tmp/color_test.png + /tmp/color_test.bin
    curl -X POST http://localhost:5050/push_test  # (optional, if wired up)

Or just scp the PNG back and inspect, then push the .bin to the ESP via the
existing /dashboard.bin route by symlinking, e.g.:
    sudo cp /tmp/color_test.bin /tmp/dashboard_override.bin
"""
from PIL import Image, ImageDraw, ImageFont
import os, sys

sys.path.insert(0, os.path.dirname(__file__))
from palette import image_to_framebuffer

W_NATIVE, H_NATIVE = 800, 480  # panel native landscape

# 6 native colours
COLORS = [
    ("Black",  (0, 0, 0)),
    ("White",  (255, 255, 255)),
    ("Yellow", (255, 255, 0)),
    ("Red",    (255, 0, 0)),
    ("Blue",   (0, 0, 255)),
    ("Green",  (0, 255, 0)),
]

# Try to load Roboto, fall back to default
def _font(size, bold=False):
    base = "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF"
    name = "Roboto-Bold.ttf" if bold else "Roboto-Regular.ttf"
    path = os.path.join(base, name)
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


def _build_palette_image():
    pal_img = Image.new("P", (1, 1))
    flat = []
    for _, c in COLORS:
        flat.extend(c)
    flat.extend([0, 0, 0] * (256 - len(COLORS)))
    pal_img.putpalette(flat)
    return pal_img


def main():
    img = Image.new("RGB", (W_NATIVE, H_NATIVE), (255, 255, 255))
    draw = ImageDraw.Draw(img)

    # ── Top row: 6 colour blocks with label ──
    block_w = W_NATIVE // 6
    block_h = 120
    for i, (name, rgb) in enumerate(COLORS):
        x0 = i * block_w
        draw.rectangle([x0, 0, x0 + block_w, block_h], fill=rgb)
        # contrast text
        text_color = (255, 255, 255) if name in ("Black", "Blue", "Red") else (0, 0, 0)
        draw.text((x0 + block_w // 2, block_h // 2), name,
                  fill=text_color, font=_font(22, bold=True), anchor="mm")

    # ── Middle row: un-dithered grey ramp (will look blotchy on panel) ──
    y0 = block_h + 10
    ramp_h = 60
    draw.text((10, y0 - 8), "Raw grey ramp (no dither):",
              fill=(0, 0, 0), font=_font(14, bold=True), anchor="lb")
    steps = 32
    sw = W_NATIVE // steps
    for i in range(steps):
        v = int(255 * i / (steps - 1))
        draw.rectangle([i * sw, y0, (i + 1) * sw, y0 + ramp_h], fill=(v, v, v))

    # ── Bottom row: dithered grey ramp ──
    y1 = y0 + ramp_h + 30
    draw.text((10, y1 - 8), "Floyd-Steinberg dithered to 6-colour palette:",
              fill=(0, 0, 0), font=_font(14, bold=True), anchor="lb")
    ramp = Image.new("RGB", (W_NATIVE, ramp_h), (255, 255, 255))
    rdraw = ImageDraw.Draw(ramp)
    for i in range(steps):
        v = int(255 * i / (steps - 1))
        rdraw.rectangle([i * sw, 0, (i + 1) * sw, ramp_h], fill=(v, v, v))
    pal_img = _build_palette_image()
    dithered = ramp.quantize(palette=pal_img, dither=Image.FLOYDSTEINBERG).convert("RGB")
    img.paste(dithered, (0, y1))

    # ── Bottom: text legibility check in each colour ──
    y2 = y1 + ramp_h + 20
    label_x = 10
    for name, rgb in COLORS:
        draw.text((label_x, y2), f"{name} ABCabc 1234",
                  fill=rgb, font=_font(18, bold=True), anchor="lt")
        label_x += 130

    # Save preview PNG
    png_path = "/tmp/color_test.png"
    img.save(png_path)
    print(f"Wrote {png_path}")

    # Also write framebuffer for ESP
    fb = image_to_framebuffer(img)
    bin_path = "/tmp/color_test.bin"
    with open(bin_path, "wb") as f:
        f.write(fb)
    print(f"Wrote {bin_path} ({len(fb)} bytes)")


if __name__ == "__main__":
    main()
