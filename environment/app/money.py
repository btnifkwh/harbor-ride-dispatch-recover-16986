"""Exact money arithmetic in integer cents.

Fares and payouts never travel through binary floating point
multiplication.  Multipliers arrive as decimal values on the
wire, are converted through their written form into Decimal,
and the product with the base fare is rounded half up to whole
cents.  Ledger totals stay in integer cents end to end, so a
reconciliation either closes to exactly zero or reports the
precise cent difference that remains.
"""

from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("1")


def multiplier_decimal(value):
    """Exact Decimal for a wire multiplier value."""
    if isinstance(value, bool):
        raise ValueError("multiplier must be numeric")
    return Decimal(str(value))


def fare_cents(base_cents, multiplier):
    """Base fare scaled by a multiplier, rounded half up."""
    if isinstance(base_cents, bool) or not isinstance(base_cents, int):
        raise ValueError("base_cents must be an integer")
    product = Decimal(base_cents) * multiplier_decimal(multiplier)
    return int(product.quantize(CENT, rounding=ROUND_HALF_UP))


def total_cents(rows, field):
    """Sum one integer cent field across records."""
    total = 0
    for row in rows:
        value = row[field]
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("%s must be integer cents" % field)
        total += value
    return total


def totals_by_driver(rows, field):
    """Per driver cent totals for ledger or payout records."""
    totals = {}
    for row in rows:
        value = row[field]
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("%s must be integer cents" % field)
        driver_id = row["driver_id"]
        totals[driver_id] = totals.get(driver_id, 0) + value
    return totals


def format_cents(cents):
    """Human readable amount for operator reports."""
    sign = "-" if cents < 0 else ""
    magnitude = abs(cents)
    return "%s%d.%02d" % (sign, magnitude // 100, magnitude % 100)


def split_cents(total, parts):
    """Split a cent total into near equal parts summing exactly."""
    if parts <= 0:
        raise ValueError("parts must be positive")
    base, remainder = divmod(total, parts)
    return [base + (1 if index < remainder else 0)
            for index in range(parts)]
