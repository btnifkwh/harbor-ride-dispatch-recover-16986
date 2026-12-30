"""Dispatch matching between rider requests and drivers.

Requests arrive as a batch, each carrying a dispatch key and a
zone.  The matcher walks the batch in arrival order, picks a
driver for each request, and reports one status per request:
201 when an offer was created and 409 when the request could
not be filled.  Offers carry the dispatch key, the chosen
driver and the zone, and the result also reports how many
offers went to drivers who were not reachable at match time.
"""

from . import heartbeat, idempotency, models

HEARTBEAT_TTL_S = heartbeat.HEARTBEAT_TTL_S


def _sorted_drivers(drivers):
    return sorted(drivers, key=lambda driver: driver["driver_id"])


def _zone_candidates(drivers, zone):
    return [driver for driver in _sorted_drivers(drivers)
            if driver["zone"] == zone]


def _choose_driver(drivers, zone):
    candidates = _zone_candidates(drivers, zone)
    if candidates:
        return candidates[0]
    ordered = _sorted_drivers(drivers)
    return ordered[0] if ordered else None


def _is_ghost(driver, now):
    if not heartbeat.is_online(driver):
        return True
    return not heartbeat.is_fresh(driver, now, HEARTBEAT_TTL_S)


def dispatch(drivers, requests, now):
    """Match one batch of dispatch requests to drivers."""
    roster = models.normalize_drivers(drivers)
    batch = models.normalize_requests(requests)
    registry = idempotency.KeyRegistry()
    registry.observe([request["dispatch_key"] for request in batch])
    offers = []
    statuses = []
    ghost_offers = 0
    for request in batch:
        chosen = _choose_driver(roster, request["zone"])
        if chosen is None:
            statuses.append(409)
            continue
        if _is_ghost(chosen, now):
            ghost_offers += 1
        offers.append({"dispatch_key": request["dispatch_key"],
                       "driver_id": chosen["driver_id"],
                       "zone": request["zone"]})
        statuses.append(201)
    return {"offers": offers, "statuses": statuses,
            "ghost_offers": ghost_offers,
            "drivers_by_id": models.index_by(roster, "driver_id")}


def dispatch_summary(result):
    """Offer and status tallies for the operator report."""
    return {"offers": len(result["offers"]),
            "created": result["statuses"].count(201),
            "conflicts": result["statuses"].count(409),
            "ghost_offers": result["ghost_offers"]}
