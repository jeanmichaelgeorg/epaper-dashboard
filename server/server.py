"""E-Paper Dashboard Server — serves framebuffer + web preview."""

import io
import os
import json
import time
import socket
import logging
import threading
import yaml
from datetime import datetime
from flask import Flask, send_file, jsonify, render_template

# Force IPv4 for all outbound HTTP. The Pi has IPv6 in DNS but no working
# IPv6 route, so requests/urllib3 trying AAAA records first will hang
# until TCP timeout (8-15s per upstream). curl works because it falls
# back faster, but Python's getaddrinfo + connect path doesn't.
import urllib3.util.connection
urllib3.util.connection.allowed_gai_family = lambda: socket.AF_INET

from renderer import render_dashboard, render_framebuffer
from palette import image_to_framebuffer
from data_sources import heating, roborock, transit, sun, weather, watering, ammersee, presence

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

app = Flask(__name__)

# Load config
try:
    with open("config.yaml") as f:
        config = yaml.safe_load(f)
except Exception:
    config = {}

ROBOROCK_TOKEN = config.get("roborock_token", "")
CACHE_MAX_AGE = config.get("cache_max_age_seconds", 600)  # 10 min
HA_URL = config.get("ha_url", "")
HA_TOKEN = config.get("ha_token", "")
PRESENCE_ENTITIES = config.get("presence_entities", []) or []

# Cache
_cache = {
    "data": None,
    "image": None,
    "framebuffer": None,
    "rendered_at": 0,
    "errors": [],
}

# Single-flight lock: at most one refresh runs at a time. Concurrent callers
# wait for it; whoever gets it checks the cache again before doing real work.
_refresh_lock = threading.Lock()

# Separate slow-data cache (heating API takes ~2min, only refresh once/day)
HEATING_CACHE_TTL = 86400  # 24 hours
HEATING_CACHE_FILE = "/tmp/epaper_heating_cache.json"

# Transit cache: 10 min TTL + last-good fallback (DB API is flaky/rate-limited)
TRANSIT_CACHE_TTL = 600
_transit_cache = {"data": None, "fetched_at": 0}

# Adaptive prewarm: after each ESP32 poll, schedule a refresh ~28 min later
# so the cache is hot when the ESP32 wakes again (it sleeps 30 min between
# polls). Resets on every poll, so a fresh poll cancels any pending warmer.
PREWARM_AFTER_POLL_S = 28 * 60
_prewarm_timer = None
_prewarm_lock = threading.Lock()


def _prewarm_run():
    """Background prewarm: refresh the cache so the next ESP32 poll is fast."""
    log.info("Prewarm: refreshing cache ahead of next ESP32 poll")
    try:
        # Force a refresh by zeroing the timestamp (otherwise CACHE_MAX_AGE
        # may still consider the cache fresh and skip).
        _cache["rendered_at"] = 0
        _refresh_cache()
    except Exception as e:
        log.warning("Prewarm failed: %s", e)


def _schedule_prewarm():
    """(Re)arm the prewarm timer for PREWARM_AFTER_POLL_S from now."""
    global _prewarm_timer
    with _prewarm_lock:
        if _prewarm_timer is not None:
            _prewarm_timer.cancel()
        t = threading.Timer(PREWARM_AFTER_POLL_S, _prewarm_run)
        t.daemon = True
        t.start()
        _prewarm_timer = t


def _load_heating_cache():
    """Load persisted heating cache from disk so it survives restarts."""
    try:
        with open(HEATING_CACHE_FILE) as f:
            c = json.load(f)
            log.info("Loaded heating cache from %s (age=%ds)",
                     HEATING_CACHE_FILE, int(time.time() - c.get("fetched_at", 0)))
            return c
    except Exception:
        return {"data": None, "fetched_at": 0}


def _save_heating_cache(cache):
    """Persist heating cache to disk."""
    try:
        with open(HEATING_CACHE_FILE, "w") as f:
            json.dump(cache, f)
    except Exception as e:
        log.warning("Failed to save heating cache: %s", e)


_heating_cache = _load_heating_cache()


def _timed(name, fn, errors):
    """Run fn(), log how long it took, and capture any error.
    Returns the result, or {} on error."""
    t0 = time.time()
    try:
        result = fn()
        dt = time.time() - t0
        log.info("  [%5.2fs] %s", dt, name)
        return result
    except Exception as e:
        dt = time.time() - t0
        log.warning("  [%5.2fs] %s FAILED: %s", dt, name, e)
        errors.append(f"{name}: {e}")
        return {}


def _fetch_all_data():
    """Fetch data from all sources, collecting errors."""
    errors = []
    data = {}

    data["sun"] = _timed("sun", sun.fetch, errors)
    data["weather"] = _timed("weather", weather.fetch, errors)

    # Heating: use daily cache (API takes ~2min)
    now = time.time()
    if _heating_cache["data"] and (now - _heating_cache["fetched_at"]) < HEATING_CACHE_TTL:
        age = int(now - _heating_cache["fetched_at"])
        log.info("  [cache] heating (age=%ds)", age)
        data["heating"] = _heating_cache["data"]
    else:
        result = _timed("heating", heating.fetch, errors)
        if result:
            _heating_cache["data"] = result
            _heating_cache["fetched_at"] = now
            _save_heating_cache(_heating_cache)
            data["heating"] = result
        else:
            data["heating"] = _heating_cache["data"] or {}

    data["roborock"] = _timed("roborock", lambda: roborock.fetch(ROBOROCK_TOKEN), errors)

    # Transit: short cache + fall back to last-known-good on failure so a
    # rate-limited DB API doesn't bleed 60+ seconds into every refresh.
    if _transit_cache["data"] and (now - _transit_cache["fetched_at"]) < TRANSIT_CACHE_TTL:
        age = int(now - _transit_cache["fetched_at"])
        log.info("  [cache] transit (age=%ds)", age)
        data["transit"] = _transit_cache["data"]
    else:
        result = _timed("transit", transit.fetch, errors)
        if result:
            _transit_cache["data"] = result
            _transit_cache["fetched_at"] = now
            data["transit"] = result
        elif _transit_cache["data"]:
            age = int(now - _transit_cache["fetched_at"])
            log.info("  [stale-cache] transit (age=%ds, fetch failed)", age)
            data["transit"] = _transit_cache["data"]
        else:
            data["transit"] = {}

    data["watering"] = _timed("watering", watering.fetch, errors)
    data["ammersee"] = _timed("ammersee", ammersee.fetch, errors)

    return data, errors


def _refresh_cache():
    """Re-render dashboard if cache is stale. Single-flight via _refresh_lock."""
    now = time.time()
    if _cache["framebuffer"] and (now - _cache["rendered_at"]) < CACHE_MAX_AGE:
        return

    with _refresh_lock:
        # Re-check inside the lock: another thread may have just refreshed.
        now = time.time()
        if _cache["framebuffer"] and (now - _cache["rendered_at"]) < CACHE_MAX_AGE:
            return
        _do_refresh(now)


def _do_refresh(now):
    log.info("=== Refreshing dashboard ===")
    t_total = time.time()

    t0 = time.time()
    data, errors = _fetch_all_data()
    log.info("  data fetch total: %.2fs", time.time() - t0)

    # Fetch wetteronline chart image
    t0 = time.time()
    chart_img = None
    try:
        chart_img = weather.fetch_chart_image()
        log.info("  [%5.2fs] weather_chart", time.time() - t0)
    except Exception as e:
        log.warning("  [%5.2fs] weather_chart FAILED: %s", time.time() - t0, e)
        errors.append(f"weather_chart: {e}")

    t0 = time.time()
    img = render_dashboard(
        sun_data=data.get("sun"),
        weather_data=data.get("weather"),
        heating_data=data.get("heating"),
        roborock_data=data.get("roborock"),
        transit_data=data.get("transit"),
        watering_data=data.get("watering"),
        ammersee_data=data.get("ammersee"),
        weather_chart_img=chart_img,
        errors=errors,
    )
    log.info("  [%5.2fs] render_dashboard", time.time() - t0)

    # Rotate 90° CCW for the native 800x480 panel before framebuffer conversion
    t0 = time.time()
    img_native = img.rotate(90, expand=True)
    fb = image_to_framebuffer(img_native, dither=True)
    log.info("  [%5.2fs] rotate + framebuffer (dither)", time.time() - t0)

    _cache["data"] = data
    _cache["image"] = img  # Keep portrait for PNG preview
    _cache["framebuffer"] = fb
    _cache["rendered_at"] = now
    _cache["errors"] = errors
    log.info("=== Done in %.2fs (%d bytes, %d errors) ===",
             time.time() - t_total, len(fb), len(errors))


@app.route("/dashboard.bin")
def dashboard_bin():
    """Raw 4bpp framebuffer for ESP32 (192000 bytes)."""
    # Test override: if /tmp/override.bin exists, serve that instead.
    # Useful for pushing test cards (test_nibbles.py, test_colors.py) to ESP.
    override = "/tmp/override.bin"
    if os.path.exists(override):
        with open(override, "rb") as f:
            return send_file(io.BytesIO(f.read()),
                             mimetype="application/octet-stream",
                             as_attachment=False)

    # Skip refresh entirely if HA reports nobody home — saves panel wear
    # and ~10s of CPU. ESP32 sees 204 and goes back to sleep.
    home = presence.is_anyone_home(HA_URL, HA_TOKEN, PRESENCE_ENTITIES)
    if home is False:
        log.info("Presence: nobody home -> skip refresh (204)")
        return ("", 204)

    _refresh_cache()
    # Schedule a background prewarm so the next ESP32 poll (~30 min from
    # now) hits a warm cache instead of triggering a 30-60s fetch.
    _schedule_prewarm()
    return send_file(
        io.BytesIO(_cache["framebuffer"]),
        mimetype="application/octet-stream",
        as_attachment=False,
    )


@app.route("/dashboard.png")
def dashboard_png():
    """PNG preview of the dashboard."""
    _refresh_cache()
    buf = io.BytesIO()
    _cache["image"].save(buf, format="PNG")
    buf.seek(0)
    return send_file(buf, mimetype="image/png")


@app.route("/status")
def status():
    """Health check / status JSON."""
    rendered_at = _cache["rendered_at"]
    return jsonify({
        "ok": True,
        "rendered_at": datetime.fromtimestamp(rendered_at).isoformat() if rendered_at else None,
        "age_seconds": int(time.time() - rendered_at) if rendered_at else None,
        "errors": _cache["errors"],
    })


@app.route("/")
def index():
    """Web dashboard — HTML version for browser prototyping."""
    _refresh_cache()
    data = _cache["data"] or {}
    return render_template(
        "dashboard.html",
        sun=data.get("sun", {}),
        heating=data.get("heating", {}),
        roborock=data.get("roborock", {}),
        transit=data.get("transit", {}),
        watering=data.get("watering", {}),
        rendered_at=datetime.fromtimestamp(_cache["rendered_at"]).strftime("%H:%M"),
    )


if __name__ == "__main__":
    # Warm the cache shortly after startup so the first real request (ESP32
    # poll or browser hit) doesn't have to wait 30-60s for a cold fetch.
    # Run in a background thread so Flask can start serving immediately.
    def _startup_warmup():
        time.sleep(2)  # let Flask finish binding
        log.info("Startup warmup: priming cache")
        try:
            _refresh_cache()
        except Exception as e:
            log.warning("Startup warmup failed: %s", e)

    threading.Thread(target=_startup_warmup, daemon=True).start()
    app.run(host="0.0.0.0", port=5050, debug=False)
