"""Driver heartbeat freshness and roster summaries.

Drivers report liveness through a heartbeat timestamp.  The
recovery contract treats a heartbeat no older than thirty
seconds as fresh, with the boundary itself included, and a
heartbeat stamped slightly in the future counts as fresh
because clock skew between handset and server is expected.
This module owns that arithmetic plus roster tallies the
operator report uses to describe the fleet at incident time.
"""

HEARTBEAT_TTL_S = 30


def heartbeat_age(driver, now):
    """Seconds between the last heartbeat and the incident clock."""
    return now - driver["last_heartbeat"]


def is_fresh(driver, now, ttl=HEARTBEAT_TTL_S):
    """True when the heartbeat age is within the freshness window."""
    return heartbeat_age(driver, now) <= ttl


def is_online(driver):
    return driver["status"] == "online"


def classify_driver(driver, now, ttl=HEARTBEAT_TTL_S):
    """One word roster classification for reporting."""
    if not is_online(driver):
        return "offline"
    if is_fresh(driver, now, ttl):
        return "available"
    return "stale"


def roster_summary(drivers, now, ttl=HEARTBEAT_TTL_S):
    """Fleet tallies by classification and by zone."""
    summary = {"total": len(drivers), "available": 0,
               "offline": 0, "stale": 0, "zones": {}}
    for driver in drivers:
        label = classify_driver(driver, now, ttl)
        summary[label] += 1
        zone = summary["zones"].setdefault(
            driver["zone"], {"available": 0, "offline": 0, "stale": 0})
        zone[label] += 1
    summary["zones"] = {name: summary["zones"][name]
                        for name in sorted(summary["zones"])}
    return summary


def freshest(drivers, now):
    """Driver with the smallest heartbeat age, or None."""
    if not drivers:
        return None
    return min(drivers, key=lambda driver: heartbeat_age(driver, now))


def age_histogram(drivers, now):
    """Heartbeat ages bucketed for the operator report."""
    buckets = {"future": 0, "within_ttl": 0, "within_minute": 0,
               "older": 0}
    for driver in drivers:
        age = heartbeat_age(driver, now)
        if age < 0:
            buckets["future"] += 1
        elif age <= HEARTBEAT_TTL_S:
            buckets["within_ttl"] += 1
        elif age <= 60:
            buckets["within_minute"] += 1
        else:
            buckets["older"] += 1
    return buckets
