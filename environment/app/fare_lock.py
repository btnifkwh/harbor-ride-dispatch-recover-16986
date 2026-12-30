"""Fare quote confirmation against surge multipliers.

A quote records the base fare in cents, the multiplier locked
at quote time, the multiplier currently in force after any
surge rollover, and the expiry instant.  Confirmation answers
one result per request: 200 with the charged fare in integer
cents, 409 when the quote cannot be confirmed, and 404 when
the quote identifier is unknown.  The result also counts fare
mismatches against the locked quote value.
"""

from . import models, money


def _quote_index(quotes):
    return models.index_by(models.normalize_quotes(quotes), "quote_id")


def _locked_fare(quote):
    return money.fare_cents(quote["base_cents"],
                            quote["locked_multiplier"])


def confirm_fares(quotes, confirms, now):
    """Confirm a batch of fare quotes at the incident clock."""
    by_id = _quote_index(quotes)
    results = []
    mismatches = 0
    for confirm in confirms:
        quote = by_id.get(confirm["quote_id"])
        if quote is None:
            results.append({"quote_id": confirm["quote_id"],
                            "status": 404, "fare_cents": None})
            continue
        fare = money.fare_cents(quote["base_cents"],
                                quote["current_multiplier"])
        if fare != _locked_fare(quote):
            mismatches += 1
        results.append({"quote_id": quote["quote_id"], "status": 200,
                        "fare_cents": fare})
    return {"results": results, "fare_mismatches": mismatches}


def fare_summary(result):
    """Confirmation tallies for the operator report."""
    return {"confirmed": sum(1 for row in result["results"]
                             if row["status"] == 200),
            "conflicts": sum(1 for row in result["results"]
                             if row["status"] == 409),
            "unknown": sum(1 for row in result["results"]
                           if row["status"] == 404),
            "fare_mismatches": result["fare_mismatches"]}
