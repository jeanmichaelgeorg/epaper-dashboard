"""Ammersee water temperature — GKD Bayern Stegen station (official)."""

import json
import re
import requests
import logging

log = logging.getLogger(__name__)

# GKD overview page contains JSON data for all stations including Stegen (16602008)
GKD_URL = "https://www.gkd.bayern.de/de/seen/wassertemperatur"
STATION_ID = "16602008"  # Stegen am Ammersee
TIMEOUT = 10
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux armv7l) epaper-dashboard/1.0"}


def _try_gkd():
    """Parse Stegen station temp from GKD overview page JSON data."""
    try:
        r = requests.get(GKD_URL, timeout=TIMEOUT, headers=HEADERS)
        r.raise_for_status()
        # The overview page embeds JSON station objects; find Stegen's
        # Pattern: {"p":"16602008","n":"Stegen",...,"w":"9,8"}
        idx = r.text.find(f'"p":"{STATION_ID}"')
        if idx < 0:
            idx = r.text.find(STATION_ID)
        if idx < 0:
            return None
        # Find the enclosing JSON object braces
        obj_start = r.text.rfind("{", 0, idx)
        obj_end = r.text.find("}", idx)
        if obj_start < 0 or obj_end < 0:
            return None
        obj_str = r.text[obj_start:obj_end + 1]
        try:
            obj = json.loads(obj_str)
            temp_str = obj.get("w", "").replace(",", ".")
            if temp_str:
                return float(temp_str)
        except (json.JSONDecodeError, ValueError):
            # Fallback: regex for "w":"value"
            m = re.search(r'"w"\s*:\s*"([^"]+)"', obj_str)
            if m:
                return float(m.group(1).replace(",", "."))
    except Exception as e:
        log.debug("GKD Stegen fetch failed: %s", e)
    return None


def fetch():
    """Fetch current Ammersee water temperature (Stegen station)."""
    temp = _try_gkd()
    if temp is not None:
        log.info("Ammersee temp from GKD Stegen: %.1f°C", temp)
        return {"water_temp": temp}

    log.warning("Could not fetch Ammersee water temp from GKD Stegen")
    return {}
