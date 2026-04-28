"""Home Assistant presence check.

Returns True if anyone tracked is home, False if everyone is explicitly
away (state == 'not_home'), and None if presence cannot be determined
(network error, unknown state, no entities configured).

Callers should treat None as "assume present" so the dashboard fails
open — we'd rather over-refresh than leave a stale screen because HA
was briefly unreachable.
"""

import logging
import requests

log = logging.getLogger(__name__)


def is_anyone_home(ha_url: str, ha_token: str, entities: list[str],
                   timeout: float = 3.0):
    """Query HA for the given person/device_tracker entities.

    Returns:
        True  - at least one entity has a non-away state
        False - every entity is explicitly 'not_home'
        None  - couldn't determine (network error, no entities, all unknown)
    """
    if not ha_url or not ha_token or not entities:
        return None

    headers = {"Authorization": f"Bearer {ha_token}"}
    base = ha_url.rstrip("/")
    seen_known = False
    any_home = False

    for ent in entities:
        try:
            r = requests.get(f"{base}/api/states/{ent}",
                             headers=headers, timeout=timeout)
            if r.status_code != 200:
                log.warning("HA %s -> HTTP %d", ent, r.status_code)
                continue
            state = (r.json().get("state") or "").lower()
        except Exception as e:
            log.warning("HA %s lookup failed: %s", ent, e)
            continue

        if state in ("unknown", "unavailable", ""):
            continue
        seen_known = True
        # Home indicators: person/device_tracker use 'home', input_boolean
        # uses 'on'. Away indicators: 'not_home', 'off', 'away'.
        if state in ("home", "on", "true"):
            any_home = True
            break  # one home is enough

    if not seen_known:
        return None
    return any_home
