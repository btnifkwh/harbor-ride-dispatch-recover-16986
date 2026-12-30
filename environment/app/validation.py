"""Structural validation of incident datasets.

Validation here is about shape, not business outcomes.  A
dataset that is missing a section, carries a record without its
identifier, or stores money as a boolean is rejected before any
stage runs, with a message naming the section and position.
Values that are well formed but operationally interesting, such
as a stale heartbeat or an expired quote, pass validation and
are judged by the stage modules instead.
"""

DATASET_SECTIONS = ("drivers", "requests", "pings", "quotes",
                    "confirms", "ledger", "payouts")

REQUIRED_FIELDS = {
    "drivers": ("driver_id", "status", "zone", "last_heartbeat"),
    "requests": ("dispatch_key", "zone"),
    "pings": ("ping_id",),
    "quotes": ("quote_id", "base_cents", "locked_multiplier",
               "current_multiplier", "expires_at"),
    "confirms": ("quote_id",),
    "ledger": ("trip_id", "driver_id", "amount_cents"),
    "payouts": ("driver_id", "paid_cents"),
}

INTEGER_FIELDS = {
    "drivers": ("last_heartbeat",),
    "quotes": ("base_cents", "expires_at"),
    "ledger": ("amount_cents",),
    "payouts": ("paid_cents",),
}


class DatasetError(ValueError):
    """Raised when a dataset does not carry the required shape."""


def _is_integer(value):
    return isinstance(value, int) and not isinstance(value, bool)


def validate_record(section, position, record):
    """Check one record against its section contract."""
    if not isinstance(record, dict):
        raise DatasetError(
            "%s[%d] must be an object" % (section, position))
    for field in REQUIRED_FIELDS[section]:
        if field not in record:
            raise DatasetError(
                "%s[%d] is missing %s" % (section, position, field))
    for field in INTEGER_FIELDS.get(section, ()):
        if not _is_integer(record[field]):
            raise DatasetError(
                "%s[%d].%s must be an integer"
                % (section, position, field))
    return record


def validate_section(dataset, section):
    """Check one dataset section and return its record list."""
    if section not in dataset:
        raise DatasetError("dataset is missing %s" % section)
    records = dataset[section]
    if not isinstance(records, list):
        raise DatasetError("%s must be a list" % section)
    for position, record in enumerate(records):
        validate_record(section, position, record)
    return records


def validate_dataset(dataset):
    """Check every section plus the incident clock."""
    if not isinstance(dataset, dict):
        raise DatasetError("dataset must be an object")
    if "now" not in dataset or not _is_integer(dataset["now"]):
        raise DatasetError("dataset.now must be an integer")
    for section in DATASET_SECTIONS:
        validate_section(dataset, section)
    return dataset


def validate_drivers(drivers):
    for position, record in enumerate(drivers):
        validate_record("drivers", position, record)
    return drivers


def validate_requests(requests):
    for position, record in enumerate(requests):
        validate_record("requests", position, record)
    return requests


def validate_quotes(quotes):
    for position, record in enumerate(quotes):
        validate_record("quotes", position, record)
    return quotes


def section_sizes(dataset):
    """Validated section sizes, useful for replay banners."""
    validate_dataset(dataset)
    return {name: len(dataset[name]) for name in DATASET_SECTIONS}
