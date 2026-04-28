"""Sunrise/sunset data source using astral library."""

import logging
from datetime import date
from astral import LocationInfo
from astral.sun import sun

log = logging.getLogger(__name__)

# Schondorf am Ammersee area
LOCATION = LocationInfo("Schondorf", "Germany", "Europe/Berlin", 48.05, 11.19)


def fetch():
    """Return today's sunrise and sunset times as HH:MM strings."""
    try:
        s = sun(LOCATION.observer, date=date.today())
        return {
            "sunrise": s["sunrise"].strftime("%H:%M"),
            "sunset": s["sunset"].strftime("%H:%M"),
        }
    except Exception as e:
        log.warning("Failed to compute sun times: %s", e)
        return {"sunrise": "??:??", "sunset": "??:??"}
