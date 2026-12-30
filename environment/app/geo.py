"""Geography helpers for zones and GPS coordinates.

Dispatch works in named zones while telemetry arrives as raw
latitude and longitude pairs.  This module owns the coordinate
contract: finite numbers only, booleans excluded, latitude in
the closed interval from minus ninety to ninety and longitude
in the closed interval from minus one hundred eighty to one
hundred eighty.  Classification returns a stable reason string
so quarantined pings can be grouped by an operator.
"""

import math

LATITUDE_MIN = -90.0
LATITUDE_MAX = 90.0
LONGITUDE_MIN = -180.0
LONGITUDE_MAX = 180.0


def is_number(value):
    """True for real numeric values, excluding booleans."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def classify_coordinate(lat, lon):
    """Return None for a usable pair, else the rejection reason."""
    if lat is None or lon is None:
        return "missing_coordinate"
    if not is_number(lat) or not is_number(lon):
        return "non_numeric_coordinate"
    if not math.isfinite(lat) or not math.isfinite(lon):
        return "non_finite_coordinate"
    if lat < LATITUDE_MIN or lat > LATITUDE_MAX:
        return "latitude_out_of_range"
    if lon < LONGITUDE_MIN or lon > LONGITUDE_MAX:
        return "longitude_out_of_range"
    return None


def coordinate_ok(lat, lon):
    """True when the pair satisfies the coordinate contract."""
    return classify_coordinate(lat, lon) is None


def ping_reason(ping):
    """Rejection reason for one ping record, or None."""
    return classify_coordinate(ping.get("lat"), ping.get("lon"))


def ping_ok(ping):
    return ping_reason(ping) is None


def zone_index(drivers):
    """Map each zone to its driver records in arrival order."""
    index = {}
    for driver in drivers:
        index.setdefault(driver["zone"], []).append(driver)
    return index


def zone_counts(drivers):
    """Driver count per zone, sorted by zone name."""
    counts = {}
    for driver in drivers:
        counts[driver["zone"]] = counts.get(driver["zone"], 0) + 1
    return {zone: counts[zone] for zone in sorted(counts)}


def coordinate_summary(pings):
    """Valid and quarantined tallies grouped by reason."""
    valid = 0
    reasons = {}
    for ping in pings:
        reason = ping_reason(ping)
        if reason is None:
            valid += 1
        else:
            reasons[reason] = reasons.get(reason, 0) + 1
    return {"valid": valid, "invalid": len(pings) - valid,
            "reasons": {name: reasons[name] for name in sorted(reasons)}}


def bounding_box(pings):
    """Smallest box covering the usable pings, or None."""
    points = [(ping["lat"], ping["lon"]) for ping in pings if ping_ok(ping)]
    if not points:
        return None
    return {
        "lat_min": min(point[0] for point in points),
        "lat_max": max(point[0] for point in points),
        "lon_min": min(point[1] for point in points),
        "lon_max": max(point[1] for point in points),
        "points": len(points),
    }
