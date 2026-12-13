"""Mailing-list response contracts.

Mirrors ``src/common/alma_spei/common/contracts/mailings.cljc``: ``preview-response``
(one page of envelopes, the skipped counts and a preview token) and
``history-response`` (one page of the append-only export history).
"""

from alma_spei_tests.constants import PREVIEW_TOKEN_PATTERN, RecipientKind
from alma_spei_tests.contracts.donors import IDENTIFIER
from alma_spei_tests.contracts.schema import (
    NONBLANK_STRING,
    STRING,
    ClosedMap,
    Enum,
    Int,
    Regex,
    Vector,
)

YEAR = Int(1, 9999)
NONNEGATIVE = Int(0)
FILTERS = ClosedMap({}, optional={"bank-year": YEAR, "tax-year": YEAR})
FORMAT = Enum("csv", "xlsx")

RECIPIENT = ClosedMap(
    {
        "kind": Enum(*(kind.value for kind in RecipientKind)),
        "recipient": NONBLANK_STRING,
        "street": NONBLANK_STRING,
        "postal-code": NONBLANK_STRING,
        "city": NONBLANK_STRING,
    }
)
MAILING_PREVIEW_RESPONSE = ClosedMap(
    {
        "rows": Vector(RECIPIENT),
        "row-count": NONNEGATIVE,
        "skipped-incomplete-profiles": NONNEGATIVE,
        "skipped-incomplete-groups": NONNEGATIVE,
        "filters": FILTERS,
        "preview-token": Regex(PREVIEW_TOKEN_PATTERN),
        "offset": NONNEGATIVE,
        "limit": Int(1),
    }
)
EXPORT_ENTRY = ClosedMap(
    {
        "id": IDENTIFIER,
        "created-by": IDENTIFIER,
        "creator-name": STRING,
        "created-at": STRING,
        "format": FORMAT,
        "row-count": NONNEGATIVE,
        "filter-schema-version": Int(1),
        "filters": FILTERS,
    }
)
MAILING_HISTORY_RESPONSE = ClosedMap(
    {
        "exports": Vector(EXPORT_ENTRY),
        "total": NONNEGATIVE,
        "offset": NONNEGATIVE,
        "limit": Int(1),
    }
)
