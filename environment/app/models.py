"""Plain record shapes crossing the recovery stage boundaries.

Every stage consumes and returns plain dictionaries so the same
records move through the offline replay, the HTTP JSON surface
and the Postgres sink without translation layers.  This module
owns copying and light normalisation of those records: string
identifiers are stripped, numeric fields keep their exact type,
and unknown extra fields ride along untouched so callers can
attach their own tracing metadata.
"""

import copy


def copy_record(record):
    """Deep copy one record so stages never mutate caller data."""
    return copy.deepcopy(record)


def copy_records(records):
    """Deep copy a sequence of records into a fresh list."""
    return [copy.deepcopy(record) for record in records]


def _clean_id(value):
    return str(value).strip()


def normalize_driver(driver):
    """Return a driver record with a clean identifier and zone."""
    row = copy_record(driver)
    row["driver_id"] = _clean_id(row["driver_id"])
    row["zone"] = _clean_id(row["zone"])
    row["status"] = _clean_id(row["status"])
    return row


def normalize_drivers(drivers):
    return [normalize_driver(driver) for driver in drivers]


def normalize_request(request):
    row = copy_record(request)
    row["dispatch_key"] = _clean_id(row["dispatch_key"])
    row["zone"] = _clean_id(row["zone"])
    return row


def normalize_requests(requests):
    return [normalize_request(request) for request in requests]


def normalize_ping(ping):
    row = copy_record(ping)
    if row.get("ping_id") is not None:
        row["ping_id"] = _clean_id(row["ping_id"])
    if row.get("driver_id") is not None:
        row["driver_id"] = _clean_id(row["driver_id"])
    return row


def normalize_pings(pings):
    return [normalize_ping(ping) for ping in pings]


def normalize_quote(quote):
    row = copy_record(quote)
    row["quote_id"] = _clean_id(row["quote_id"])
    return row


def normalize_quotes(quotes):
    return [normalize_quote(quote) for quote in quotes]


def normalize_ledger_row(row):
    record = copy_record(row)
    record["trip_id"] = _clean_id(record["trip_id"])
    record["driver_id"] = _clean_id(record["driver_id"])
    return record


def normalize_ledger(ledger):
    return [normalize_ledger_row(row) for row in ledger]


def normalize_payout(row):
    record = copy_record(row)
    record["driver_id"] = _clean_id(record["driver_id"])
    return record


def normalize_payouts(payouts):
    return [normalize_payout(row) for row in payouts]


def index_by(records, field):
    """Index records by one field, keeping the first occurrence."""
    index = {}
    for record in records:
        key = record[field]
        if key not in index:
            index[key] = record
    return index


def group_by(records, field):
    """Group records by one field, preserving arrival order."""
    groups = {}
    for record in records:
        groups.setdefault(record[field], []).append(record)
    return groups


def record_ids(records, field):
    """Identifier list for a record sequence, in arrival order."""
    return [record[field] for record in records]


def dataset_counts(dataset):
    """Record counts per dataset section for operator reports."""
    sections = ("drivers", "requests", "pings", "quotes",
                "confirms", "ledger", "payouts")
    return {name: len(dataset.get(name, [])) for name in sections}
