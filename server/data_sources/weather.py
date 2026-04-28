"""Weather data source — Open-Meteo API + wetteronline.de chart image."""

import io
import time
import requests
import logging
from datetime import datetime
from PIL import Image

log = logging.getLogger(__name__)

TIMEOUT = 15
RETRIES = 2  # one extra attempt on timeout/5xx
# Schondorf am Ammersee
LAT, LON = 48.05, 11.19

WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
CHART_URL = "https://www.wetteronline.de/?diagram=true&gid=10866&pid=p_city_local&timestamp=&trendchart=true"


def _wmo_icon(code):
    """Map WMO weather code to a short label."""
    icons = {
        0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast",
        45: "Fog", 48: "Rime fog",
        51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle",
        61: "Light rain", 63: "Rain", 65: "Heavy rain",
        71: "Light snow", 73: "Snow", 75: "Heavy snow",
        80: "Rain showers", 81: "Rain showers", 82: "Heavy showers",
        95: "Thunderstorm", 96: "Hail storm", 99: "Heavy hail",
    }
    return icons.get(code, f"Code {code}")


def fetch():
    """Fetch 14-day weather forecast from Open-Meteo."""
    last_err = None
    for attempt in range(RETRIES):
        try:
            r = requests.get(WEATHER_URL, params={
                "latitude": LAT,
                "longitude": LON,
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weathercode",
                "hourly": "temperature_2m,precipitation_probability,weathercode,windspeed_10m",
                "current_weather": "true",
                "timezone": "Europe/Berlin",
                "forecast_days": 14,
            }, timeout=TIMEOUT)
            r.raise_for_status()
            data = r.json()
            break
        except Exception as e:
            last_err = e
            log.warning("weather attempt %d/%d failed: %s", attempt + 1, RETRIES, e)
            if attempt + 1 < RETRIES:
                time.sleep(1.5)
    else:
        raise last_err

    current = data.get("current_weather", {})
    hourly = data.get("hourly", {})
    daily = data.get("daily", {})

    # Current conditions
    result = {
        "current_temp": current.get("temperature"),
        "current_code": current.get("weathercode"),
        "current_desc": _wmo_icon(current.get("weathercode", 0)),
        "current_wind": current.get("windspeed"),
        "current_wind_dir": current.get("winddirection"),
    }

    # 14-day daily forecast for the chart
    result["daily_max"] = daily.get("temperature_2m_max", [])
    result["daily_min"] = daily.get("temperature_2m_min", [])
    result["daily_precip"] = daily.get("precipitation_probability_max", [])
    result["daily_codes"] = daily.get("weathercode", [])
    raw_dates = daily.get("time", [])
    result["daily_dates"] = [d[5:] for d in raw_dates]  # "MM-DD"

    # Next 24h hourly (for detail if needed)
    now_hour = datetime.now().hour
    result["hourly_temps"] = hourly.get("temperature_2m", [])[now_hour:now_hour + 24]
    result["hourly_precip"] = hourly.get("precipitation_probability", [])[now_hour:now_hour + 24]
    result["hourly_codes"] = hourly.get("weathercode", [])[now_hour:now_hour + 24]
    times = hourly.get("time", [])[now_hour:now_hour + 24]
    result["hourly_times"] = [t.split("T")[1][:5] if "T" in t else t for t in times]

    return result


# Chart changes slowly (14-day trend). Cache for 30 min so a single
# slow wetteronline fetch doesn't stall every refresh.
_chart_cache = {"img": None, "fetched_at": 0.0}
CHART_CACHE_TTL = 30 * 60
CHART_WAIT = 8.0  # max seconds the render path is willing to wait

# Single shared executor so an in-flight slow fetch keeps running in the
# background and populates the cache, while later refresh calls don't
# stack new requests on top of it.
import threading
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
_chart_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="chart")
_chart_future = None
_chart_lock = threading.Lock()


def _do_fetch_chart():
    r = requests.get(CHART_URL, timeout=(5, 10), headers={
        "User-Agent": "Mozilla/5.0 (X11; Linux armv7l) AppleWebKit/537.36",
    })
    r.raise_for_status()
    img = Image.open(io.BytesIO(r.content)).convert("RGB")
    _chart_cache["img"] = img
    _chart_cache["fetched_at"] = time.monotonic()
    return img


def fetch_chart_image():
    """Return the wetteronline 14-day trend chart as a PIL Image.

    - Serves a cached image if fresh (<30 min).
    - Otherwise kicks off a background fetch and waits at most CHART_WAIT
      seconds. If the fetch exceeds that budget, returns the last cached
      image (even if stale) — the in-flight fetch keeps running and will
      populate the cache for the next refresh.
    - Returns None only if no chart has ever been cached and the first
      fetch couldn't complete in time.
    """
    global _chart_future
    now = time.monotonic()
    if _chart_cache["img"] is not None and (now - _chart_cache["fetched_at"]) < CHART_CACHE_TTL:
        return _chart_cache["img"]

    with _chart_lock:
        if _chart_future is None or _chart_future.done():
            _chart_future = _chart_executor.submit(_do_fetch_chart)
        fut = _chart_future

    try:
        return fut.result(timeout=CHART_WAIT)
    except FuturesTimeout:
        log.warning("wetteronline chart fetch exceeded %.0fs; using cached/none", CHART_WAIT)
        return _chart_cache["img"]
    except Exception as e:
        log.warning("Failed to fetch wetteronline chart: %s", e)
        return _chart_cache["img"]
