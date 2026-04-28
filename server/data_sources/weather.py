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


def fetch_chart_image():
    """Fetch the wetteronline 14-day trend chart as a PIL Image."""
    r = requests.get(CHART_URL, timeout=(5, 10), headers={
        "User-Agent": "Mozilla/5.0 (X11; Linux armv7l) AppleWebKit/537.36",
    })
    r.raise_for_status()
    return Image.open(io.BytesIO(r.content)).convert("RGB")
