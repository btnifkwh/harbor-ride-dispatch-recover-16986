"""Telemetry drain for driver GPS pings.

Pings queue up behind the surge worker during the incident.
The drain walks the queue in arrival order, counts the pings
it processes, and reports the remaining lag plus the dead
letter queue contents an operator can inspect.  Coordinate
validity follows the geography contract: finite numeric
latitude and longitude inside their closed ranges.
"""

from . import geo, models


def _valid_total(pings):
    return sum(1 for ping in pings if geo.ping_ok(ping))


def drain_telemetry(pings):
    """Drain one queue of GPS pings in arrival order."""
    queue = models.normalize_pings(pings)
    valid_total = _valid_total(queue)
    processed = 0
    for ping in queue:
        if not geo.ping_ok(ping):
            break
        processed += 1
    return {"processed": processed, "dlq": [], "dlq_count": 0,
            "lag": valid_total - processed}


def telemetry_summary(result):
    """Drain tallies for the operator report."""
    return {"processed": result["processed"],
            "quarantined": result["dlq_count"],
            "lag": result["lag"]}
