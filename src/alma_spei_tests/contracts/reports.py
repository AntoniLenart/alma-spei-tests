"""Financial report response contracts.

Mirrors ``src/common/alma_spei/common/contracts/reports.cljc``: ``bank-response``
(totals per period and currency, and a page of payments) and
``evidence-response`` (one page of one kind of source evidence, dispatched on
``kind`` as ``report-row`` does). Amounts are decimal strings, never numbers.
"""

from alma_spei_tests.contracts.imports import IDENTIFIER, POSITIVE, SOURCE_TEXT
from alma_spei_tests.contracts.schema import (
    BOOLEAN,
    ClosedMap,
    Const,
    Enum,
    Int,
    Maybe,
    Predicate,
    Regex,
    Schema,
    Vector,
)

CALENDAR_DATE = Regex(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
YEAR = Int(1, 9999)
CURRENCY = Regex(r"[A-Z]{3}")
#: A payment fact: signed, exactly four decimals.
PAYMENT_AMOUNT = Regex(r"-?[0-9]{1,16}\.[0-9]{4}")
TOTAL_AMOUNT = Regex(r"-?[0-9]+\.[0-9]{4}")
PRESENCE = Enum("present", "absent", "unknown")

SOURCE_LOCATOR = ClosedMap(
    {"batch-id": IDENTIFIER, "worksheet-index": POSITIVE, "row-number": POSITIVE}
)
PAYMENT_ROW = ClosedMap(
    {
        "kind": Const("payment"),
        "payment-id": IDENTIFIER,
        "donor-id": IDENTIFIER,
        "received-on": CALENDAR_DATE,
        "amount": PAYMENT_AMOUNT,
        "currency": CURRENCY,
        "provenance": Maybe(SOURCE_LOCATOR),
    }
)
TAX_SOURCE_ROW = ClosedMap(
    {
        "kind": Const("tax-source"),
        "provenance": SOURCE_LOCATOR,
        "source-amount": Maybe(SOURCE_TEXT),
        "taxpayer-presence": PRESENCE,
        "spouse-presence": PRESENCE,
    }
)
TAX_EVIDENCE_ROW = ClosedMap(
    {
        "kind": Const("tax-evidence"),
        "provenance": SOURCE_LOCATOR,
        "donor-id": Maybe(IDENTIFIER),
        "subject-role": Enum("taxpayer", "spouse"),
        "tax-year": Maybe(YEAR),
    }
)
HISTORICAL_ROW = ClosedMap(
    {
        "kind": Const("historical-observation"),
        "provenance": SOURCE_LOCATOR,
        "column-index": Int(1, 16384),
        "value": Predicate(
            "a string of 1..32767 chars",
            lambda v: isinstance(v, str) and 1 <= len(v) <= 32767,
        ),
        "source-value-type": Enum("text", "number", "boolean"),
        "year": Maybe(YEAR),
        "month": Maybe(Int(1, 12)),
    }
)


class ReportRow(Schema):
    """``report-row``: a ``[:multi {:dispatch :kind}]`` of the four row shapes."""

    BY_KIND: dict[str, Schema] = {
        "payment": PAYMENT_ROW,
        "tax-source": TAX_SOURCE_ROW,
        "tax-evidence": TAX_EVIDENCE_ROW,
        "historical-observation": HISTORICAL_ROW,
    }

    def explain(self, value: object, path: str = "$") -> list[str]:
        kind = value.get("kind") if isinstance(value, dict) else None
        schema = self.BY_KIND.get(kind) if isinstance(kind, str) else None
        if schema is None:
            return [f"{path}.kind: must be one of {list(self.BY_KIND)}, got {kind!r}"]
        return schema.explain(value, path)


BANK_TOTAL = ClosedMap(
    {
        "period-start": CALENDAR_DATE,
        "currency": CURRENCY,
        "amount": TOTAL_AMOUNT,
        "payment-count": POSITIVE,
    }
)
BANK_REPORT_RESPONSE = ClosedMap(
    {
        "totals": Vector(BANK_TOTAL),
        "total-payments": Int(0),
        "payments": Vector(PAYMENT_ROW),
    }
)
EVIDENCE_RESPONSE = ClosedMap({"rows": Vector(ReportRow()), "has-more": BOOLEAN})
