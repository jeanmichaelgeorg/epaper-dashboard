"""6-color ACeP e-paper palette: quantization and dithering."""

import numpy as np
from PIL import Image

# E-type panel native color indices and their RGB values
COLORS = {
    0: (0, 0, 0),        # Black
    1: (255, 255, 255),   # White
    2: (255, 255, 0),     # Yellow
    3: (255, 0, 0),       # Red
    5: (0, 0, 255),       # Blue
    6: (0, 255, 0),       # Green
}

# Precompute as arrays for fast distance calculation
_INDICES = np.array(list(COLORS.keys()), dtype=np.uint8)
_RGB = np.array(list(COLORS.values()), dtype=np.float64)


def nearest_color_index(r, g, b):
    """Return the native panel index of the nearest palette color."""
    diff = _RGB - np.array([r, g, b], dtype=np.float64)
    dists = np.sum(diff ** 2, axis=1)
    return int(_INDICES[np.argmin(dists)])


def quantize_nearest(img):
    """Quantize an RGB PIL Image to palette indices (no dithering).
    Returns a 2D numpy array of native color indices (uint8).
    """
    pixels = np.array(img, dtype=np.float64)
    h, w, _ = pixels.shape
    result = np.zeros((h, w), dtype=np.uint8)
    for idx, rgb in zip(_INDICES, _RGB):
        dist = np.sum((pixels - rgb) ** 2, axis=2)
        if idx == _INDICES[0]:
            best_dist = dist.copy()
            result[:] = idx
        else:
            mask = dist < best_dist
            best_dist[mask] = dist[mask]
            result[mask] = idx
    return result


def quantize_dithered(img):
    """Quantize an RGB PIL Image with Floyd-Steinberg dithering.
    Returns a 2D numpy array of native color indices (uint8).
    """
    pixels = np.array(img, dtype=np.float64)
    h, w, _ = pixels.shape
    result = np.zeros((h, w), dtype=np.uint8)

    for y in range(h):
        for x in range(w):
            old = pixels[y, x].copy()
            idx = nearest_color_index(old[0], old[1], old[2])
            result[y, x] = idx
            new = np.array(COLORS[idx], dtype=np.float64)
            err = old - new

            if x + 1 < w:
                pixels[y, x + 1] += err * 7 / 16
            if y + 1 < h:
                if x - 1 >= 0:
                    pixels[y + 1, x - 1] += err * 3 / 16
                pixels[y + 1, x] += err * 5 / 16
                if x + 1 < w:
                    pixels[y + 1, x + 1] += err * 1 / 16

    return result


def _build_pil_palette_image():
    """Build a PIL palette image whose colour positions correspond to our
    6 displayable colours. Returns (pal_image, position_to_native_index).

    PIL's quantize() returns indices 0..N-1 in the order we put them in the
    palette. We then map those positions to the panel's native nibble indices.
    """
    # Order matters: PIL position 0 = first colour we add, etc.
    ordered = [
        (0,   (0, 0, 0)),         # native 0 = black
        (1,   (255, 255, 255)),   # native 1 = white
        (2,   (255, 255, 0)),     # native 2 = yellow
        (3,   (255, 0, 0)),       # native 3 = red
        (5,   (0, 0, 255)),       # native 5 = blue
        (6,   (0, 255, 0)),       # native 6 = green
    ]
    flat = []
    for _, rgb in ordered:
        flat.extend(rgb)
    flat.extend([0, 0, 0] * (256 - len(ordered)))
    pal_img = Image.new("P", (1, 1))
    pal_img.putpalette(flat)
    pos_to_native = np.array([nat for nat, _ in ordered], dtype=np.uint8)
    return pal_img, pos_to_native


_PIL_PAL_IMG, _PIL_POS_TO_NATIVE = _build_pil_palette_image()


def quantize_dithered_pil(img):
    """Fast Floyd-Steinberg dithering via PIL, mapped to native nibble indices.
    Returns a 2D numpy array of native color indices (uint8).
    """
    rgb = img.convert("RGB")
    quantised = rgb.quantize(palette=_PIL_PAL_IMG, dither=Image.FLOYDSTEINBERG)
    positions = np.array(quantised, dtype=np.uint8)  # values 0..5
    return _PIL_POS_TO_NATIVE[positions]


def indices_to_framebuffer(indices):
    """Convert a 2D array of native color indices to 4bpp raw bytes.
    Two pixels per byte: high nibble = first pixel, low nibble = second pixel.
    Returns bytes object of length width*height/2.
    """
    h, w = indices.shape
    flat = indices.flatten()
    # Pack pairs of pixels into bytes
    high = flat[0::2] << 4
    low = flat[1::2] & 0x0F
    return bytes(high | low)


def image_to_framebuffer(img, dither=True):
    """Convert a PIL RGB Image (800x480) to raw 4bpp framebuffer bytes.
    Returns 192000 bytes ready to send to ESP32.

    By default uses Floyd-Steinberg dithering — the 6-colour panel cannot
    show grey/intermediate shades natively, so dithering mixes pixels to
    produce perceived greys, gradients, and photo-like detail.
    """
    if img.size != (800, 480):
        img = img.resize((800, 480), Image.LANCZOS)
    if img.mode != "RGB":
        img = img.convert("RGB")

    if dither:
        indices = quantize_dithered_pil(img)
    else:
        indices = quantize_nearest(img)

    return indices_to_framebuffer(indices)
