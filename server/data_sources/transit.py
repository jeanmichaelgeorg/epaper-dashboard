"""Train departures data source — DB IRIS-TTS API.

Uses the official DB IRIS (Integrated Railway Information System) timetable
API instead of the flaky v6.db.transport.rest REST wrapper. IRIS is the same
backend that station departure boards use — no auth, no rate limits, rock solid.
"""

import time
import requests
import logging
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

log = logging.getLogger(__name__)

IRIS_BASE = "https://iris.noncd.db.de/iris-tts/timetable"
TIMEOUT = 10

# EVA station numbers
SCHONDORF_EVA = "8005417"
TURKENFELD_EVA = "8005920"


def _format_when(dt):
    """Format a departure time. Today => 'HH:MM', tomorrow => 'morgen HH:MM',
    further out => 'DD.MM HH:MM'."""
    now = datetime.now()
    today = now.date()
    if dt.date() == today:
        return dt.strftime("%H:%M")
    if dt.date() == today + timedelta(days=1):
        return "mo " + dt.strftime("%H:%M")
    return dt.strftime("%d.%m %H:%M")


def _parse_iris_time(s):
    """Parse IRIS time format YYMMDDHHmm -> datetime."""
    return datetime.strptime(s, "%y%m%d%H%M")


def _fetch_station(eva, direction_keyword, hours_ahead=6, min_results=2):
    """Fetch planned departures from IRIS for a station, filter by direction.
    
    direction_keyword: a string that must appear in the departure's planned path
    (ppth), e.g. 'Geltendorf' or 'Grafrath' (a stop on the Munich-bound S4).
    
    IRIS returns one hour of timetable per request, so we loop through hours
    until we have enough matching departures.
    """
    now = datetime.now()
    results = []
    
    # Also fetch realtime changes for delay info
    changes = {}
    try:
        r = requests.get(f"{IRIS_BASE}/fchg/{eva}", timeout=TIMEOUT)
        if r.status_code == 200:
            root = ET.fromstring(r.content)
            for s in root.findall(".//s"):
                sid = s.get("id", "")
                dp = s.find("dp")
                if dp is not None:
                    changes[sid] = {
                        "ct": dp.get("ct", ""),   # changed (actual) time
                        "cs": dp.get("cs", ""),   # changed status
                    }
    except Exception as e:
        log.debug("IRIS fchg failed for %s: %s", eva, e)
    
    for hour_offset in range(hours_ahead):
        target = now + timedelta(hours=hour_offset)
        date_str = target.strftime("%y%m%d")
        hour_str = target.strftime("%H")
        
        try:
            r = requests.get(
                f"{IRIS_BASE}/plan/{eva}/{date_str}/{hour_str}",
                timeout=TIMEOUT,
            )
            if r.status_code != 200:
                log.debug("IRIS plan %s/%s/%s: HTTP %d", eva, date_str, hour_str, r.status_code)
                continue
            
            root = ET.fromstring(r.content)
            for s in root.findall(".//s"):
                dp = s.find("dp")
                if dp is None:
                    continue
                
                pt_str = dp.get("pt", "")
                line = dp.get("l", "?")
                ppth = dp.get("ppth", "")
                
                if not pt_str:
                    continue
                
                # Filter by direction
                if direction_keyword.lower() not in ppth.lower():
                    continue
                
                # Parse planned time
                try:
                    planned_dt = _parse_iris_time(pt_str)
                except ValueError:
                    continue
                
                # Skip departures in the past
                if planned_dt < now - timedelta(minutes=2):
                    continue
                
                # Check for realtime delay
                sid = s.get("id", "")
                delay_min = 0
                actual_dt = planned_dt
                chg = changes.get(sid)
                if chg and chg.get("ct"):
                    try:
                        actual_dt = _parse_iris_time(chg["ct"])
                        delay_min = int((actual_dt - planned_dt).total_seconds() / 60)
                    except ValueError:
                        pass
                
                # Check for cancellation
                if chg and chg.get("cs") == "c":
                    continue
                
                results.append({
                    "time": _format_when(actual_dt),
                    "delay": delay_min,
                    "line": line,
                    "platform": dp.get("pp", ""),
                    "_when": actual_dt,
                })
        except Exception as e:
            log.warning("IRIS plan fetch failed for %s/%s/%s: %s", eva, date_str, hour_str, e)
            continue
        
        if len(results) >= min_results:
            break
    
    # Sort by time and deduplicate
    results.sort(key=lambda x: x["_when"])
    return results[:min_results]


def fetch():
    """Fetch departures for both routes using IRIS.
    
    Schondorf: filter by 'Geltendorf' in planned path
    Türkenfeld: filter by 'Grafrath' in planned path (Munich-bound S4)
    """
    t0 = time.monotonic()
    
    schondorf = []
    turkenfeld = []
    
    try:
        schondorf = _fetch_station(
            SCHONDORF_EVA,
            direction_keyword="Geltendorf",
            hours_ahead=12,
            min_results=2,
        )
    except Exception as e:
        log.warning("Schondorf IRIS failed: %s", e)
    
    try:
        turkenfeld = _fetch_station(
            TURKENFELD_EVA,
            direction_keyword="Grafrath",  # München-bound S4 goes via Grafrath
            hours_ahead=6,
            min_results=2,
        )
    except Exception as e:
        log.warning("Türkenfeld IRIS failed: %s", e)
    
    elapsed = time.monotonic() - t0
    log.info("Transit (IRIS): schondorf=%d, turkenfeld=%d departures in %.1fs",
             len(schondorf), len(turkenfeld), elapsed)
    
    if not schondorf and not turkenfeld:
        raise RuntimeError("IRIS API unreachable for both stations")
    
    return {
        "schondorf_geltendorf": schondorf,
        "turkenfeld_muenchen": turkenfeld,
    }
