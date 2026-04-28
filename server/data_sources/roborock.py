"""Roborock robot vacuum data source — fetches from local saugi API."""

import requests
import logging

log = logging.getLogger(__name__)

BASE_URL = "http://localhost:8080"
TIMEOUT = 10


def fetch(token):
    """Fetch robot vacuum status. Returns dict with relevant fields."""
    data = {}

    try:
        r = requests.get(
            f"{BASE_URL}/api/status",
            params={"t": token},
            timeout=TIMEOUT,
        )
        r.raise_for_status()
        status = r.json()

        data["is_busy"] = status.get("is_busy", False)
        data["active_job"] = status.get("active_job")
        data["overdue"] = status.get("overdue", [])

        # Parse schedule — each zone has next_due, days_ago, interval_days
        schedule = status.get("schedule", {})
        zones = {}
        for key, val in schedule.items():
            if isinstance(val, dict) and "next_due" in val:
                zones[key] = {
                    "next_due": val.get("next_due", "?"),
                    "days_ago": val.get("days_ago"),
                    "interval_days": val.get("interval_days"),
                }
        data["zones"] = zones
        data["holiday_mode"] = schedule.get("holiday_mode", False)

    except Exception as e:
        log.warning("Failed to fetch roborock status: %s", e)

    return data
