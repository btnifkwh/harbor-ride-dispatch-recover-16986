"""Redis cache for recovery summaries and offer key sets.

When REDIS_HOST is configured the run summary is cached under
a stable key with a time to live, the offered dispatch keys
and quarantined ping identifiers are stored as sets, and a
scratch key proves the write read delete round trip.  Without
a configured host an in memory store with the same interface
serves offline replay and unit checks.  Clients are closed in
finally blocks after every operation batch.
"""

import json
import time

from . import config, reporting

SUMMARY_KEY = "harbor:recovery:summary"
OFFER_KEYS = "harbor:recovery:offer_keys"
DLQ_IDS_KEY = "harbor:recovery:dlq_ids"
SCRATCH_KEY = "harbor:recovery:scratch"


def key_plan():
    """Cache key inventory for operator review."""
    return {"summary": SUMMARY_KEY, "offer_keys": OFFER_KEYS,
            "dlq_ids": DLQ_IDS_KEY, "scratch": SCRATCH_KEY}


class MemoryStore:
    """In memory stand in with expiry, used only offline."""

    def __init__(self):
        self._values = {}
        self._sets = {}
        self._expiry = {}

    def ping(self):
        return True

    def setex(self, key, ttl, value):
        self._values[key] = value
        self._expiry[key] = time.monotonic() + ttl
        return True

    def get(self, key):
        if self._expiry.get(key, 0) < time.monotonic():
            self._values.pop(key, None)
            return None
        return self._values.get(key)

    def delete(self, key):
        existed = key in self._values or key in self._sets
        self._values.pop(key, None)
        self._sets.pop(key, None)
        self._expiry.pop(key, None)
        return 1 if existed else 0

    def sadd(self, key, *members):
        bucket = self._sets.setdefault(key, set())
        before = len(bucket)
        bucket.update(members)
        return len(bucket) - before

    def smembers(self, key):
        return set(self._sets.get(key, set()))

    def expire(self, key, ttl):
        self._expiry[key] = time.monotonic() + ttl
        return True

    def ttl(self, key):
        remaining = self._expiry.get(key, 0) - time.monotonic()
        return int(remaining) if remaining > 0 else -2

    def close(self):
        return None


def connect(cfg):
    """Open one Redis client, or the memory store when offline."""
    if not cfg.get("REDIS_HOST"):
        return MemoryStore()
    import redis

    return redis.Redis(**config.redis_settings(cfg))


def health_check(cfg):
    """True when Redis answers a real PING round trip."""
    if not cfg.get("REDIS_HOST"):
        return False
    client = connect(cfg)
    try:
        return bool(client.ping())
    finally:
        client.close()


def cache_recovery(result, cfg):
    """Cache one run summary and key sets, verifying the round trip."""
    ttl = config.cache_ttl(cfg)
    summary_text = reporting.summary_json(result)
    offer_keys = [row["dispatch_key"]
                  for row in result["dispatch"]["offers"]]
    dlq_ids = [str(value) for value in reporting.dlq_ids(result)
               if value is not None]
    client = connect(cfg)
    try:
        ping_ok = bool(client.ping())
        client.setex(SUMMARY_KEY, ttl, summary_text)
        cached_text = client.get(SUMMARY_KEY)
        client.delete(OFFER_KEYS)
        client.delete(DLQ_IDS_KEY)
        if offer_keys:
            client.sadd(OFFER_KEYS, *offer_keys)
            client.expire(OFFER_KEYS, ttl)
        if dlq_ids:
            client.sadd(DLQ_IDS_KEY, *dlq_ids)
            client.expire(DLQ_IDS_KEY, ttl)
        client.setex(SCRATCH_KEY, 60, "probe")
        scratch_ok = client.get(SCRATCH_KEY) == "probe"
        scratch_deleted = client.delete(SCRATCH_KEY) == 1
        return {
            "live": bool(cfg.get("REDIS_HOST")),
            "ping": ping_ok,
            "summary_roundtrip": cached_text == summary_text,
            "summary": json.loads(cached_text) if cached_text else None,
            "offer_keys_cached": len(offer_keys),
            "dlq_ids_cached": len(dlq_ids),
            "scratch_roundtrip": scratch_ok and scratch_deleted,
            "ttl_seconds": ttl,
        }
    finally:
        client.close()


def read_cached_summary(cfg):
    """Cached summary mapping, or None when nothing is stored."""
    client = connect(cfg)
    try:
        text = client.get(SUMMARY_KEY)
        return json.loads(text) if text else None
    finally:
        client.close()
