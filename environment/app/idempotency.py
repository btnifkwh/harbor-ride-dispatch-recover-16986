"""Idempotency key registry for dispatch requests.

Rider clients retry dispatch calls, sometimes many times in
parallel, and every retry carries the same dispatch key.  The
registry records which keys have been seen and which driver a
key was offered to, so a repeat can be answered from the record
instead of creating a second offer.  The registry is also used
to count duplicate arrivals for the operator report even when
a batch is replayed offline.
"""

import threading


class KeyRegistry:
    """Thread safe record of dispatch keys and their offers."""

    def __init__(self):
        self._lock = threading.Lock()
        self._offers = {}
        self._seen = []
        self._duplicates = 0

    def observe(self, keys):
        """Count arrivals and repeats without recording offers."""
        with self._lock:
            fresh = 0
            repeats = 0
            known = set(self._seen)
            for key in keys:
                if key in known:
                    repeats += 1
                else:
                    known.add(key)
                    fresh += 1
            return {"arrivals": len(keys), "fresh_keys": fresh,
                    "repeat_arrivals": repeats}

    def claim(self, key):
        """Record a key arrival.  True when it is a repeat."""
        with self._lock:
            if key in self._offers or key in self._seen:
                self._duplicates += 1
                return True
            self._seen.append(key)
            return False

    def record_offer(self, key, driver_id):
        with self._lock:
            self._offers[key] = driver_id
            if key not in self._seen:
                self._seen.append(key)

    def offer_for(self, key):
        with self._lock:
            return self._offers.get(key)

    def seen_keys(self):
        with self._lock:
            return list(self._seen)

    def duplicate_count(self):
        with self._lock:
            return self._duplicates

    def snapshot(self):
        with self._lock:
            return {"keys_seen": len(self._seen),
                    "offers_recorded": len(self._offers),
                    "duplicate_arrivals": self._duplicates}


def duplicate_keys(requests):
    """Dispatch keys arriving more than once, in first seen order."""
    counts = {}
    order = []
    for request in requests:
        key = request["dispatch_key"]
        if key not in counts:
            order.append(key)
        counts[key] = counts.get(key, 0) + 1
    return [key for key in order if counts[key] > 1]
