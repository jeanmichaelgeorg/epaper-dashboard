"""Direct nibble test: paint strips of raw panel index values 0..7 onto the
framebuffer, with no quantisation in between, so we can read off the panel's
real index→colour mapping.

The bytes sent to the ESP are 4bpp packed: each byte holds two pixels, high
nibble first. Panel is 800x480 landscape, so 192000 bytes total.

Usage on Pi:
    python3 test_nibbles.py
    # writes /tmp/nibbles.bin (192000 bytes) and /tmp/nibbles_preview.png

Push to the ESP by replacing the dashboard cache (quick & dirty):
    cp /tmp/nibbles.bin /tmp/dashboard.bin
or wire up a route in server.py to serve it directly.
"""
import os, sys

sys.path.insert(0, os.path.dirname(__file__))

from PIL import Image, ImageDraw, ImageFont

W, H = 800, 480              # panel native landscape
N_VALUES = 8                 # nibble can be 0..15, but only 0..7 documented
STRIP_H = H // N_VALUES      # 60 px per strip

# We'll build the framebuffer directly: a list of nibbles row-major, then pack.
# For each strip y∈[i*STRIP_H, (i+1)*STRIP_H), all pixels = nibble i.

def build_nibble_framebuffer():
    fb = bytearray(W * H // 2)
    for i in range(N_VALUES):
        y_start = i * STRIP_H
        y_end = (i + 1) * STRIP_H if i < N_VALUES - 1 else H
        nibble = i & 0x0F
        # Each byte = (nibble << 4) | nibble
        byte_val = (nibble << 4) | nibble
        # Bytes per row = W / 2 = 400
        for y in range(y_start, y_end):
            row_off = y * (W // 2)
            for x in range(W // 2):
                fb[row_off + x] = byte_val
    return bytes(fb)


def overlay_labels_into_fb(fb_bytes):
    """Write big numerals labelling each strip. We pick a *contrasting* nibble
    (the opposite-band nibble) so the digit is visible whatever colour the
    panel maps each strip to.

    Strategy: render labels into a separate PIL 'P' (palette) image whose pixel
    values ARE the nibble values, then merge. Pixels we don't touch stay as
    the strip's nibble; pixels we do touch become the label nibble.
    """
    # Build a PIL 'L' image holding nibble values 0..15
    label_img = Image.new("L", (W, H))
    px = label_img.load()
    # Initialise with each strip's nibble (so untouched pixels match)
    for i in range(N_VALUES):
        y_start = i * STRIP_H
        y_end = (i + 1) * STRIP_H if i < N_VALUES - 1 else H
        for y in range(y_start, y_end):
            for x in range(W):
                px[x, y] = i

    # Now draw labels; we draw with a *label_nibble* that contrasts.
    # Choose label nibble = 0 (black) on light strips, 1 (white) on dark strips.
    # Heuristic guess: 0,3,4 dark; 1,2,5,6,7 light. We'll just draw both nibble
    # colours (white digit with black outline) so it's always visible.
    draw = ImageDraw.Draw(label_img)
    try:
        font = ImageFont.truetype(
            "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Bold.ttf", 36)
    except Exception:
        font = ImageFont.load_default()

    for i in range(N_VALUES):
        y_strip_mid = i * STRIP_H + STRIP_H // 2
        text = f"nibble={i}"
        # Outline (black=0)
        for dx in (-2, 0, 2):
            for dy in (-2, 0, 2):
                if dx == 0 and dy == 0:
                    continue
                draw.text((20 + dx, y_strip_mid + dy), text,
                          fill=0, font=font, anchor="lm")
        # Main text (white=1)
        draw.text((20, y_strip_mid), text, fill=1, font=font, anchor="lm")

        # Also a colour swatch at the right showing what we *expect* in our
        # current map: nothing — leave plain. User reads off the panel instead.

    # Pack to 4bpp framebuffer
    flat = list(label_img.getdata())
    out = bytearray(W * H // 2)
    for i in range(0, len(flat), 2):
        out[i // 2] = ((flat[i] & 0x0F) << 4) | (flat[i + 1] & 0x0F)
    return bytes(out)


def write_preview_png(path):
    """A best-effort preview — assumes our current COLORS map. The PNG won't
    match the panel exactly (that's the whole point of running this), but it
    helps identify which strip is which.
    """
    from palette import COLORS as PAL
    preview = Image.new("RGB", (W, H), (200, 200, 200))
    draw = ImageDraw.Draw(preview)
    try:
        font = ImageFont.truetype(
            "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF/Roboto-Bold.ttf", 28)
    except Exception:
        font = ImageFont.load_default()
    for i in range(N_VALUES):
        y0 = i * STRIP_H
        y1 = (i + 1) * STRIP_H if i < N_VALUES - 1 else H
        guess = PAL.get(i, (180, 180, 180))
        draw.rectangle([0, y0, W, y1], fill=guess)
        text_color = (255, 255, 255) if sum(guess) < 380 else (0, 0, 0)
        draw.text((20, (y0 + y1) // 2), f"nibble={i}  (PC guess: {guess})",
                  fill=text_color, font=font, anchor="lm")
    preview.save(path)


def main():
    fb = overlay_labels_into_fb(build_nibble_framebuffer())
    bin_path = "/tmp/nibbles.bin"
    with open(bin_path, "wb") as f:
        f.write(fb)
    print(f"Wrote {bin_path} ({len(fb)} bytes)")

    png_path = "/tmp/nibbles_preview.png"
    write_preview_png(png_path)
    print(f"Wrote {png_path} (PC-side preview, NOT what panel will show)")


if __name__ == "__main__":
    main()
