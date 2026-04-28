"""Heating system data source — fetches from local heating dashboard API."""

import requests
import logging
from datetime import datetime, timedelta

log = logging.getLogger(__name__)

BASE_URL = "http://localhost:5003"
TIMEOUT = 10


def fetch():
    """Fetch heating dashboard data. Returns dict with relevant fields."""
    data = {}

    # 24h cost/hours
    try:
        r = requests.get(f"{BASE_URL}/api/data", params={"hours": 24}, timeout=TIMEOUT)
        r.raise_for_status()
        stats = r.json()
        cost = stats.get("cost_data", {})
        data["cost_total"] = cost.get("total_cost")
        data["heating_hours"] = round(cost.get("heating_time_min", 0) / 60, 1)
    except Exception as e:
        log.warning("Failed to fetch heating stats: %s", e)

    # Oil tank prediction from the heating dashboard's weather-adjusted model
    try:
        r = requests.get(f"{BASE_URL}/api/oil_tank/summary", timeout=120)
        r.raise_for_status()
        summary = r.json()

        estimate = summary.get("ordering_estimate", {})
        data["oil_level_cm"] = estimate.get("estimated_current_level_cm") or summary.get("estimated_current", {}).get("estimated_level_cm") or summary.get("current_level_cm")
        data["oil_order_date"] = estimate.get("order_date")
        data["oil_threshold_date"] = estimate.get("threshold_date")

        days_until = estimate.get("days_until_order")
        if days_until is not None:
            data["oil_days_left"] = int(days_until)
    except Exception as e:
        log.warning("Failed to fetch oil tank summary (may be slow): %s", e)
        _fallback_oil_prediction(data)

    # Daily oil avg from analysis
    try:
        r = requests.get(f"{BASE_URL}/api/analysis", params={"days": 7}, timeout=10)
        r.raise_for_status()
        summary = r.json().get("summary", {})
        oil_info = summary.get("oil", {})
        data["oil_daily_avg"] = oil_info.get("daily_avg")
    except Exception as e:
        log.warning("Failed to fetch analysis: %s", e)

    return data


def _fallback_oil_prediction(data):
    """Simple fallback prediction using oil tank events if summary endpoint is too slow."""
    try:
        r = requests.get(f"{BASE_URL}/api/oil_tank/events", timeout=5)
        r.raise_for_status()
        raw = r.json()
        events = raw if isinstance(raw, list) else raw.get("events", [])

        readings = sorted(
            [e for e in events if e.get("type") == "reading" and e.get("level_cm")],
            key=lambda e: e["date"],
            reverse=True,
        )

        # Include fillup as a data point
        fillups = sorted(
            [e for e in events if e.get("type") == "fillup" and e.get("level_after_cm")],
            key=lambda e: e["date"],
        )

        if readings:
            data["oil_level_cm"] = readings[0]["level_cm"]

        # Use the full history from fillup to latest reading for annual avg rate
        if fillups and readings:
            fillup = fillups[-1]
            latest = readings[0]
            d_fillup = datetime.strptime(fillup["date"], "%Y-%m-%d")
            d_latest = datetime.strptime(latest["date"], "%Y-%m-%d")
            days_total = (d_latest - d_fillup).days or 1
            cm_drop = fillup["level_after_cm"] - latest["level_cm"]
            if cm_drop > 0:
                cm_per_day = cm_drop / days_total
                cm_remaining = latest["level_cm"] - 20  # 20cm threshold
                if cm_remaining > 0:
                    days_left = cm_remaining / cm_per_day
                    order_date = d_latest + timedelta(days=days_left - 30)
                    data["oil_order_date"] = order_date.strftime("%Y-%m-%d")
                    data["oil_days_left"] = int(days_left - 30)
    except Exception as e:
        log.warning("Failed fallback oil prediction: %s", e)
