"""Dashboard renderer — Pillow-based layout engine for 480x800 portrait e-paper.

Renders portrait (480x800) then rotates 90° CCW for the native 800x480 panel.
Professional design with Roboto font, uniform styling, and section icons.

IMPORTANT: The 6-color ACeP e-paper only supports Black, White, Yellow, Red,
Blue, and Green. Any grey/intermediate colors get quantized poorly and look
flakey. ALL text and graphics must use only these 6 colors.
"""

import logging
import math
from datetime import datetime
from PIL import Image, ImageDraw, ImageFont
from palette import image_to_framebuffer

log = logging.getLogger(__name__)

W, H = 480, 800  # Portrait dimensions

# Only the 6 colors the e-paper can actually display
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)
RED = (255, 0, 0)
BLUE = (0, 0, 255)
YELLOW = (255, 255, 0)
GREEN = (0, 255, 0)

_FC = {}
_FONT_BASE = "/usr/share/fonts/truetype/roboto/unhinted/RobotoTTF"
_FONT_COND = "/usr/share/fonts/truetype/roboto/unhinted"


def _f(size, bold=False, medium=False):
    key = (size, bold, medium)
    if key not in _FC:
        if bold:
            paths = [f"{_FONT_BASE}/Roboto-Bold.ttf",
                     f"{_FONT_COND}/RobotoCondensed-Bold.ttf"]
        elif medium:
            paths = [f"{_FONT_BASE}/Roboto-Medium.ttf",
                     f"{_FONT_COND}/RobotoCondensed-Medium.ttf"]
        else:
            paths = [f"{_FONT_BASE}/Roboto-Regular.ttf",
                     f"{_FONT_COND}/RobotoCondensed-Regular.ttf"]
        for p in paths:
            try:
                _FC[key] = ImageFont.truetype(p, size)
                break
            except OSError:
                pass
        else:
            _FC[key] = ImageFont.load_default()
    return _FC[key]


# ── Layout constants ──────────────────────────────────────────
M = 14  # margin
# Uniform fonts for body text
FONT_SECTION = lambda: _f(15, bold=True)  # Section titles
FONT_BODY = lambda: _f(14)                # Regular body text
FONT_BODY_B = lambda: _f(14, bold=True)   # Bold body text
FONT_SMALL = lambda: _f(12)               # Small labels
FONT_SMALL_B = lambda: _f(12, bold=True)  # Small bold labels
LINE_H = 22  # uniform line height for body text rows


def _pill(draw, x, y, text, bg, fg=WHITE, font=None):
    font = font or FONT_SMALL_B()
    bb = font.getbbox(text)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    pw, ph = tw + 10, th + 6
    draw.rounded_rectangle([x, y, x + pw, y + ph], radius=4, fill=bg)
    draw.text((x + 5, y + 2), text, fill=fg, font=font)
    return pw


def _thin_rule(draw, y, indent=M, width=None):
    w = width or (W - indent * 2)
    draw.line([(indent, y), (indent + w, y)], fill=BLACK, width=1)


# ── Section icon drawing ──────────────────────────────────────

def _icon_sun(draw, x, y, sz=16):
    cx, cy = x + sz // 2, y + sz // 2
    r = sz // 4
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=YELLOW)
    for a in range(0, 360, 45):
        rad = math.radians(a)
        x1 = cx + int((r + 2) * math.cos(rad))
        y1 = cy + int((r + 2) * math.sin(rad))
        x2 = cx + int((r + 4) * math.cos(rad))
        y2 = cy + int((r + 4) * math.sin(rad))
        draw.line([(x1, y1), (x2, y2)], fill=YELLOW, width=2)


def _icon_flame(draw, x, y, sz=16):
    cx, cy = x + sz // 2, y + sz // 2
    pts = [(cx, cy - sz // 2 + 1), (cx + sz // 4, cy + sz // 4),
           (cx, cy + sz // 2 - 1), (cx - sz // 4, cy + sz // 4)]
    draw.polygon(pts, fill=RED)
    inner = [(cx, cy - 1), (cx + 3, cy + 4), (cx, cy + 6), (cx - 3, cy + 4)]
    draw.polygon(inner, fill=YELLOW)


def _icon_vacuum(draw, x, y, sz=16):
    cx, cy = x + sz // 2, y + sz // 2
    r = sz // 2 - 1
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=BLACK, width=2)
    draw.ellipse([cx - 3, cy - 3, cx + 3, cy + 3], fill=BLACK)


def _icon_train(draw, x, y, sz=16):
    l, t = x + 2, y + 2
    w, h = sz - 4, sz - 4
    draw.rounded_rectangle([l, t, l + w, t + h], radius=3, fill=BLUE)
    draw.rectangle([l + 2, t + 2, l + w - 2, t + h // 2], fill=WHITE)
    draw.ellipse([l + 2, t + h - 3, l + 5, t + h], fill=WHITE)
    draw.ellipse([l + w - 5, t + h - 3, l + w - 2, t + h], fill=WHITE)


def _icon_water(draw, x, y, sz=16):
    cx, cy = x + sz // 2, y + sz // 2
    draw.polygon([(cx, cy - sz // 3), (cx + sz // 3, cy + sz // 4),
                  (cx - sz // 3, cy + sz // 4)], fill=BLUE)
    draw.ellipse([cx - sz // 3, cy + 1, cx + sz // 3, cy + sz // 3], fill=BLUE)


def _icon_plant(draw, x, y, sz=16):
    cx, cy = x + sz // 2, y + sz // 2
    # Stem
    draw.line([(cx, cy + sz // 3), (cx, cy - sz // 4)], fill=GREEN, width=2)
    # Leaf
    draw.ellipse([cx - 4, cy - sz // 3, cx + 4, cy], fill=GREEN)


def _section_header(draw, x, y, icon_fn, text):
    icon_fn(draw, x, y + 1, sz=16)
    draw.text((x + 22, y), text, fill=BLACK, font=FONT_SECTION())
    return y + 22


def _wind_direction(degrees):
    dirs = ["N", "NO", "O", "SO", "S", "SW", "W", "NW"]
    idx = int((degrees + 22.5) / 45) % 8
    return dirs[idx]


def _wind_arrow(draw, cx, cy, degrees, sz=28):
    """Draw a wind direction arrow pointing where the wind blows TO."""
    rad = math.radians((degrees + 180) % 360)
    tip_x = cx + int(sz * 0.45 * math.sin(rad))
    tip_y = cy - int(sz * 0.45 * math.cos(rad))
    tail_x = cx - int(sz * 0.45 * math.sin(rad))
    tail_y = cy + int(sz * 0.45 * math.cos(rad))
    # Arrow shaft
    draw.line([(tail_x, tail_y), (tip_x, tip_y)], fill=BLACK, width=2)
    # Arrow head — scale with arrow size
    head_len = max(6, sz // 3)
    head_rad1 = math.radians((degrees + 180 + 150) % 360)
    head_rad2 = math.radians((degrees + 180 - 150) % 360)
    h1_x = tip_x + int(head_len * math.sin(head_rad1))
    h1_y = tip_y - int(head_len * math.cos(head_rad1))
    h2_x = tip_x + int(head_len * math.sin(head_rad2))
    h2_y = tip_y - int(head_len * math.cos(head_rad2))
    draw.polygon([(tip_x, tip_y), (h1_x, h1_y), (h2_x, h2_y)], fill=BLACK)


# ═══════════════════════════════════════════════════════════════
# SECTION RENDERERS
# ═══════════════════════════════════════════════════════════════

def _render_header(draw):
    draw.rectangle([0, 0, W, 30], fill=BLACK)
    now = datetime.now()
    wdays_de = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
    months_de = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun",
                 "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"]
    date_str = f"{wdays_de[now.weekday()]}, {now.day}. {months_de[now.month - 1]} {now.year}"
    draw.text((W - M, 15), date_str,
              fill=WHITE, font=_f(14, bold=True), anchor="rm")


def _render_weather(draw, img, data, ammersee_data, y, chart_img=None):
    """Weather: chart on the left, 3 stat cards (temp/wind/water) stacked on the right."""
    ly = _section_header(draw, M, y, _icon_sun, "Wetter")

    if not data:
        draw.text((M, ly), "Keine Daten", fill=RED, font=FONT_BODY())
        return ly + LINE_H

    temp = data.get("current_temp")
    desc = data.get("current_desc", "")
    wind = data.get("current_wind")
    wind_dir = data.get("current_wind_dir")
    water_temp = (ammersee_data or {}).get("water_temp")

    avail_w = W - M * 2  # total horizontal space for content

    # ── Sizing: chart takes ~85% width, narrow card column on right ──
    # Right column reserves enough for "100" + "Ammersee" label (~92px)
    right_w = 92
    gap_between = 6
    chart_w = avail_w - right_w - gap_between
    if chart_img is not None:
        # Use cropped aspect (we strip 15px L/R, 10px T/B of white border below)
        cw, ch = chart_img.size
        cropped_w = max(1, cw - 30)
        cropped_h = max(1, ch - 20)
        aspect = cropped_h / cropped_w
    else:
        aspect = 0.75
    chart_h = int(chart_w * aspect)

    right_x = M + chart_w + gap_between
    gap = 6
    card_h = 50

    # ── Left: chart ──
    if chart_img is not None:
        # Crop the white border baked into the wetteronline PNG (~15px L/R, ~10px T/B).
        cw, ch = chart_img.size
        cropped = chart_img.crop((15, 10, max(16, cw - 15), max(11, ch - 10)))
        resized = cropped.resize((chart_w, chart_h), Image.LANCZOS)
        # No per-chart quantisation: image_to_framebuffer() applies global
        # Floyd-Steinberg dithering so grey renders as a fine B/W pattern.
        img.paste(resized, (M, ly))

    # ── Right: 3 stacked stat cards (vertically centred against chart) ──
    stack_h = 3 * card_h + 2 * gap
    stack_top = ly + max(0, (chart_h - stack_h) // 2)
    card_ys = [stack_top + i * (card_h + gap) for i in range(3)]
    for cy in card_ys:
        draw.rounded_rectangle(
            [right_x, cy, right_x + right_w, cy + card_h],
            radius=6, outline=BLACK, width=1,
        )

    # Card 1: Temperature
    cy = card_ys[0]
    if temp is not None:
        draw.text((right_x + right_w // 2, cy + 3), f"{temp:.0f}°",
                  fill=BLACK, font=_f(26, bold=True), anchor="mt")
    draw.text((right_x + right_w // 2, cy + card_h - 4), desc[:10],
              fill=BLACK, font=_f(10), anchor="mb")

    # Card 2: Wind
    cy = card_ys[1]
    if wind is not None:
        draw.text((right_x + right_w // 2, cy + 3), f"{wind:.0f}",
                  fill=BLACK, font=_f(26, bold=True), anchor="mt")
    wind_label = "km/h"
    if wind_dir is not None:
        wind_label = f"km/h {_wind_direction(wind_dir)}"
        _wind_arrow(draw, right_x + right_w - 12, cy + 14, wind_dir, sz=18)
    draw.text((right_x + right_w // 2, cy + card_h - 4), wind_label,
              fill=BLACK, font=_f(10), anchor="mb")

    # Card 3: Ammersee
    cy = card_ys[2]
    if water_temp is not None:
        t_str = f"{water_temp:.1f}°" if isinstance(water_temp, float) else f"{water_temp}°"
        draw.text((right_x + right_w // 2, cy + 3), t_str,
                  fill=BLUE, font=_f(26, bold=True), anchor="mt")
    else:
        draw.text((right_x + right_w // 2, cy + 3), "--",
                  fill=BLACK, font=_f(26, bold=True), anchor="mt")
    draw.text((right_x + right_w // 2, cy + card_h - 4), "Ammersee",
              fill=BLACK, font=_f(10), anchor="mb")

    return ly + chart_h + 8


def _render_heating(draw, data, y):
    ly = _section_header(draw, M, y, _icon_flame, "Heizung")

    if not data:
        draw.text((M, ly), "Keine Daten", fill=RED, font=FONT_BODY())
        return ly + LINE_H

    # Oil gauge bar
    oil_cm = data.get("oil_level_cm")
    if oil_cm is not None:
        gw, gh = W - M * 2, 16
        draw.rounded_rectangle([M, ly, M + gw, ly + gh], radius=4, outline=BLACK, width=1)
        fill_pct = min(1.0, max(0, (oil_cm - 10) / 80))
        fill_w = int(gw * fill_pct)
        bar_color = GREEN if fill_pct > 0.3 else YELLOW if fill_pct > 0.15 else RED
        if fill_w > 2:
            draw.rounded_rectangle([M + 1, ly + 1, M + fill_w, ly + gh - 1],
                                   radius=3, fill=bar_color)
        draw.text((M + gw // 2, ly + gh // 2), f"{oil_cm:.0f} cm",
                  fill=BLACK, font=FONT_SMALL_B(), anchor="mm")
        ly += gh + 6

    # Order prediction + days left on same row
    order_date = data.get("oil_order_date")
    days_left = data.get("oil_days_left")
    if order_date:
        try:
            dt = datetime.strptime(order_date, "%Y-%m-%d")
            months_de = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun",
                         "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"]
            order_str = f"{dt.day}. {months_de[dt.month - 1]} {dt.year}"
        except ValueError:
            order_str = order_date
        urgent = days_left is not None and days_left < 60
        c = RED if urgent else BLACK
        draw.text((M, ly), "Bestellen:", fill=BLACK, font=FONT_BODY())
        draw.text((M + 90, ly), order_str, fill=c, font=FONT_BODY_B())
        if days_left is not None and days_left > 0:
            draw.text((W - M, ly), f"~{days_left} Tage",
                      fill=c, font=FONT_BODY(), anchor="ra")
        ly += LINE_H

    # 24h cost
    cost = data.get("cost_total")
    hours = data.get("heating_hours", 0)
    if cost is not None:
        parts = [f"24h: \u20ac{cost:.2f}"]
        if hours > 0:
            parts.append(f"({hours}h)")
        draw.text((M, ly), "  ".join(parts), fill=BLACK, font=FONT_SMALL())
        ly += 18

    return ly + 4


def _render_saugi(draw, data, y):
    ly = _section_header(draw, M, y, _icon_vacuum, "Saugi")

    if not data:
        draw.text((M, ly), "Keine Daten", fill=RED, font=FONT_BODY())
        return ly + LINE_H

    overdue = data.get("overdue", [])
    zones = data.get("zones", {})

    if overdue:
        for zone in overdue:
            draw.text((M, ly), zone, fill=RED, font=FONT_BODY_B())
            _pill(draw, M + 130, ly + 1, "FÄLLIG", RED)
            ly += LINE_H
    elif zones:
        for name, info in zones.items():
            nxt = info.get("next_due", "?")
            is_today = nxt == "today"
            c = RED if is_today else BLACK
            draw.text((M, ly), name, fill=c,
                      font=FONT_BODY_B() if is_today else FONT_BODY())
            draw.text((W - M, ly), nxt, fill=c, font=FONT_BODY(), anchor="ra")
            ly += LINE_H
    else:
        draw.text((M, ly), "Alles sauber", fill=GREEN, font=FONT_BODY())
        ly += LINE_H

    return ly + 2


def _render_trains(draw, data, y):
    routes = [
        ("Schondorf", "schondorf_geltendorf"),
        ("Türkenfeld", "turkenfeld_muenchen"),
    ]

    # Shared section header
    ly_start = _section_header(draw, M, y, _icon_train, "Züge")

    # Two columns
    avail_w = W - M * 2
    col_gap = 12
    col_w = (avail_w - col_gap) // 2
    col_xs = [M, M + col_w + col_gap]

    max_ly = ly_start
    for (subtitle, key), col_x in zip(routes, col_xs):
        # Subtitle (destination) for the column
        draw.text((col_x, ly_start), subtitle, fill=BLACK, font=FONT_SMALL_B())
        ly = ly_start + 18

        deps = (data or {}).get(key, [])
        if not deps:
            draw.text((col_x, ly), "Keine Abfahrten", fill=BLACK, font=FONT_SMALL())
            ly += LINE_H
        else:
            for dep in deps[:2]:
                t = dep["time"]
                delay = dep.get("delay", 0)
                line = dep.get("line", "")
                pw = _pill(draw, col_x, ly, line, BLACK)
                draw.text((col_x + pw + 6, ly + 2), t, fill=BLACK, font=FONT_BODY_B())
                if delay > 0:
                    # Estimate text width to place delay pill after the time
                    bb = FONT_BODY_B().getbbox(t)
                    tw = bb[2] - bb[0]
                    _pill(draw, col_x + pw + 6 + tw + 6, ly, f"+{delay}", RED)
                ly += LINE_H + 2

        if ly > max_ly:
            max_ly = ly

    return max_ly + 4


def _render_watering(draw, data, y):
    """Watering / irrigation section — placeholder for future data."""
    ly = _section_header(draw, M, y, _icon_plant, "Bewässerung")

    if not data:
        draw.text((M, ly), "Keine Daten", fill=BLACK, font=FONT_BODY())
        return ly + LINE_H

    # Future: render watering schedule / soil moisture data
    zones = data.get("zones", {})
    for name, info in zones.items():
        status = info.get("status", "")
        c = GREEN if status == "ok" else RED if status == "dry" else BLACK
        draw.text((M, ly), name, fill=c, font=FONT_BODY())
        draw.text((W - M, ly), status, fill=c, font=FONT_BODY(), anchor="ra")
        ly += LINE_H

    return ly + 2


def _render_footer(draw, errors=None):
    now_str = datetime.now().strftime("Aktualisiert %H:%M")
    if errors:
        # Extract the source name (substring before first ':') from each entry,
        # de-duplicate while preserving order, cap to keep the footer readable.
        names = []
        for e in errors:
            n = str(e).split(":", 1)[0].strip()
            if n and n not in names:
                names.append(n)
        if names:
            shown = ", ".join(names[:4])
            if len(names) > 4:
                shown += f" +{len(names) - 4}"
            now_str = f"{now_str}  •  Fehler: {shown}"
    draw.text((W // 2, H - 10), now_str, fill=BLACK, font=_f(10), anchor="mm")


# ═══════════════════════════════════════════════════════════════
# MAIN RENDER
# ═══════════════════════════════════════════════════════════════

def render_dashboard(
    sun_data=None,
    weather_data=None,
    heating_data=None,
    roborock_data=None,
    transit_data=None,
    watering_data=None,
    ammersee_data=None,
    weather_chart_img=None,
    errors=None,
):
    img = Image.new("RGB", (W, H), WHITE)
    draw = ImageDraw.Draw(img)

    weather_data = weather_data or {}
    heating_data = heating_data or {}
    roborock_data = roborock_data or {}
    transit_data = transit_data or {}
    ammersee_data = ammersee_data or {}

    _render_header(draw)
    y = 38

    y = _render_weather(draw, img, weather_data, ammersee_data, y, chart_img=weather_chart_img)
    _thin_rule(draw, y)
    y += 8

    y = _render_heating(draw, heating_data, y)
    _thin_rule(draw, y)
    y += 8

    y = _render_saugi(draw, roborock_data, y)
    _thin_rule(draw, y)
    y += 8

    y = _render_trains(draw, transit_data, y)
    _thin_rule(draw, y)
    y += 8

    # Watering at bottom (with remaining space)
    y = _render_watering(draw, watering_data, y)

    _render_footer(draw, errors=errors)

    return img


def render_framebuffer(**kwargs):
    """Render dashboard and convert to raw 4bpp framebuffer bytes."""
    img = render_dashboard(**kwargs)
    img_native = img.rotate(90, expand=True)
    return image_to_framebuffer(img_native, dither=True)
