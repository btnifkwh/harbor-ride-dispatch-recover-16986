"""Recovery orchestrator composing every stage module.

The four public stage functions keep their names and return
shapes: dispatch, drain_telemetry, confirm_fares and
reconcile_ledger.  run_recovery validates and normalises one
incident dataset, runs the four stages, assembles service
level metrics, records a hash chained audit trail, and returns
the summary every surface shares.  Persistence and caching
live behind persist_and_cache so the pure run stays replayable
offline while the HTTP and CLI paths write through to real
Postgres and Redis when they are configured.
"""

from . import audit_trail
from . import cache_store
from . import cli
from . import config
from . import dispatch_api
from . import earnings_reconciler
from . import fare_lock
from . import geo
from . import heartbeat
from . import idempotency
from . import metrics
from . import models
from . import money
from . import pg_store
from . import reporting
from . import seed_data
from . import server
from . import surge_worker
from . import validation

HEARTBEAT_TTL_S = heartbeat.HEARTBEAT_TTL_S

dispatch = dispatch_api.dispatch
drain_telemetry = surge_worker.drain_telemetry
confirm_fares = fare_lock.confirm_fares
reconcile_ledger = earnings_reconciler.reconcile_ledger


def _stage_context(dataset, cfg):
    """Cross stage context gathered before the stages run."""
    registry = idempotency.KeyRegistry()
    arrivals = registry.observe(
        [row["dispatch_key"] for row in dataset["requests"]])
    return {
        "config": config.describe(cfg),
        "dataset": seed_data.dataset_profile(dataset),
        "counts": models.dataset_counts(dataset),
        "roster": heartbeat.roster_summary(dataset["drivers"],
                                           dataset["now"]),
        "heartbeat_ages": heartbeat.age_histogram(dataset["drivers"],
                                                  dataset["now"]),
        "zones": geo.zone_counts(dataset["drivers"]),
        "coordinates": geo.coordinate_summary(dataset["pings"]),
        "bounding_box": geo.bounding_box(dataset["pings"]),
        "dispatch_arrivals": arrivals,
        "duplicate_keys": idempotency.duplicate_keys(dataset["requests"]),
        "ledger_cents": money.total_cents(dataset["ledger"],
                                          "amount_cents"),
        "paid_cents": money.total_cents(dataset["payouts"],
                                        "paid_cents"),
        "routes": server.route_table(),
        "cache_keys": cache_store.key_plan(),
        "statements": sorted(pg_store.statement_plan()),
    }


def run_recovery(dataset, cfg=None):
    """Run all four recovery stages over one incident dataset."""
    cfg = config.load_config() if cfg is None else cfg
    validation.validate_dataset(dataset)
    now = dataset["now"]
    context = _stage_context(dataset, cfg)
    log = audit_trail.EventLog()
    log.record("dataset", {"counts": context["counts"], "now": now})

    dispatch_out = dispatch_api.dispatch(
        dataset["drivers"], dataset["requests"], now)
    log.record("dispatch", dispatch_api.dispatch_summary(dispatch_out))

    telemetry_out = surge_worker.drain_telemetry(dataset["pings"])
    log.record("telemetry", surge_worker.telemetry_summary(telemetry_out))

    fare_out = fare_lock.confirm_fares(
        dataset["quotes"], dataset["confirms"], now)
    log.record("fares", fare_lock.fare_summary(fare_out))

    ledger_out = earnings_reconciler.reconcile_ledger(
        dataset["ledger"], dataset["payouts"])
    log.record("ledger", earnings_reconciler.ledger_summary(ledger_out))

    result = metrics.build_metrics(dispatch_out, telemetry_out,
                                   fare_out, ledger_out)
    result["dispatch"] = dispatch_out
    result["telemetry"] = telemetry_out
    result["fares"] = fare_out
    result["ledger"] = ledger_out
    result["context"] = context
    result["audit"] = log.summary()
    result["audit_events"] = log.events()
    result["summary"] = reporting.summary_dict(result)
    result["summary_text"] = cli.format_summary(result)
    result["status_line"] = reporting.status_line(result)
    result["slo"] = metrics.slo_status(result)
    return result


def persist_and_cache(dataset, result, cfg=None, snapshot_key="latest"):
    """Write a run through to Postgres and Redis when configured."""
    cfg = config.load_config() if cfg is None else cfg
    persisted = None
    if cfg.get("PGHOST"):
        persisted = pg_store.persist_recovery(
            dataset, result, cfg, snapshot_key=snapshot_key)
    cached = cache_store.cache_recovery(result, cfg)
    return {"persisted": persisted, "cached": cached}


def make_http_server(host, port):
    """HTTP server bound to the recovery routes."""
    return server.make_server(host, port)
