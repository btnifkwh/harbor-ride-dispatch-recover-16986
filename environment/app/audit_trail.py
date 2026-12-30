"""Append only audit trail for recovery stage events.

Each recovery run records one event per stage with the counts
that stage produced.  Events are hash chained: every event
digest covers the previous digest plus its own canonical
payload, so a later reader can tell whether the trail was
edited after the fact.  The trail is returned with the run
result and persisted alongside the snapshot when live backing
services are configured.
"""

import hashlib
import json


def canonical_json(payload):
    """Stable JSON text for hashing and cache storage."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      default=str)


def digest_payload(payload):
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


class EventLog:
    """Hash chained sequence of stage events for one run."""

    def __init__(self):
        self._events = []
        self._head = "genesis"

    def record(self, stage, detail):
        event = {"sequence": len(self._events) + 1, "stage": stage,
                 "detail": detail, "previous": self._head}
        event["digest"] = digest_payload(event)
        self._head = event["digest"]
        self._events.append(event)
        return event

    def events(self):
        return [dict(event) for event in self._events]

    def head(self):
        return self._head

    def verify(self):
        """Recompute the chain and confirm every digest."""
        previous = "genesis"
        for event in self._events:
            if event["previous"] != previous:
                return False
            body = {"sequence": event["sequence"], "stage": event["stage"],
                    "detail": event["detail"], "previous": previous}
            if digest_payload(body) != event["digest"]:
                return False
            previous = event["digest"]
        return previous == self._head

    def summary(self):
        return {"events": len(self._events), "head": self._head,
                "verified": self.verify(),
                "stages": [event["stage"] for event in self._events]}


def ledger_digest(ledger):
    """Digest of the trip ledger exactly as supplied."""
    return digest_payload(ledger)
