"""Runtime configuration for the dispatch recovery service.

Configuration arrives through environment variables in the
container stack and through plain mappings in offline replay.
This module is the single place that reads those variables, so
the Postgres sink, the Redis cache and the HTTP service all agree
on host names, ports and timeouts.  Credential values are carried
only inside the returned mapping for the driver call and are
never included in the human readable description.
"""

import os

DEFAULTS = {
    "PGPORT": "5432",
    "PGDATABASE": "harbor_dispatch",
    "PGUSER": "harbor",
    "REDIS_PORT": "6379",
    "API_HOST": "0.0.0.0",
    "API_PORT": "8080",
    "CACHE_TTL_SECONDS": "3600",
    "CONNECT_TIMEOUT_SECONDS": "5",
}

KNOWN_KEYS = (
    "PGHOST", "PGPORT", "PGDATABASE", "PGUSER", "PGPASSWORD",
    "REDIS_HOST", "REDIS_PORT", "API_HOST", "API_PORT",
    "API_BASE_URL", "REQUIRE_LIVE_INFRA", "CACHE_TTL_SECONDS",
    "CONNECT_TIMEOUT_SECONDS",
)


def load_config(env=None):
    """Return the effective configuration mapping.

    Values present in env win over the built in defaults.  Empty
    strings are treated as unset so a compose file can blank a
    variable without breaking integer parsing downstream.
    """
    source = os.environ if env is None else env
    config = dict(DEFAULTS)
    for key in KNOWN_KEYS:
        value = source.get(key)
        if value is not None and str(value) != "":
            config[key] = str(value)
    return config


def postgres_settings(config):
    """Connection keyword arguments for the Postgres driver."""
    settings = {
        "host": config.get("PGHOST", ""),
        "port": int(config.get("PGPORT", "5432")),
        "database": config.get("PGDATABASE", "harbor_dispatch"),
        "user": config.get("PGUSER", "harbor"),
        "timeout": int(config.get("CONNECT_TIMEOUT_SECONDS", "5")),
    }
    if config.get("PGPASSWORD"):
        settings["password"] = config["PGPASSWORD"]
    return settings


def redis_settings(config):
    """Connection keyword arguments for the Redis client."""
    return {
        "host": config.get("REDIS_HOST", ""),
        "port": int(config.get("REDIS_PORT", "6379")),
        "decode_responses": True,
        "socket_connect_timeout": int(
            config.get("CONNECT_TIMEOUT_SECONDS", "5")),
        "socket_timeout": int(
            config.get("CONNECT_TIMEOUT_SECONDS", "5")),
    }


def live_infra_configured(config):
    """True when both live backing services are addressed."""
    return bool(config.get("PGHOST")) and bool(config.get("REDIS_HOST"))


def live_infra_required(config):
    """True when the caller demands live backing services."""
    return config.get("REQUIRE_LIVE_INFRA") == "1"


def cache_ttl(config):
    """Seconds a cached recovery summary stays readable."""
    ttl = int(config.get("CACHE_TTL_SECONDS", "3600"))
    if ttl <= 0:
        raise ValueError("CACHE_TTL_SECONDS must be positive")
    return ttl


def api_bind(config):
    """Host and port pair for the HTTP service."""
    return (config.get("API_HOST", "0.0.0.0"),
            int(config.get("API_PORT", "8080")))


def describe(config):
    """Operator facing summary with no credential material."""
    return {
        "postgres_host": config.get("PGHOST", ""),
        "postgres_database": config.get("PGDATABASE", ""),
        "postgres_user": config.get("PGUSER", ""),
        "redis_host": config.get("REDIS_HOST", ""),
        "api_port": int(config.get("API_PORT", "8080")),
        "live_configured": live_infra_configured(config),
        "live_required": live_infra_required(config),
        "cache_ttl_seconds": cache_ttl(config),
    }
