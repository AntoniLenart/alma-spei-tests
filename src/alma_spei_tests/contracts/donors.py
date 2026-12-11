"""Donor response contracts.

Mirrors ``src/common/alma_spei/common/contracts/donors.cljc`` (``donor``,
``donor-response``, ``donors-response``, ``donation``, ``detail-response``,
``audit-change``, ``audit-event``, ``history-response``, ``group-audit-value``).
"""

from alma_spei_tests.constants import PROVINCES, EntityType
from alma_spei_tests.contracts.schema import (
    BOOLEAN,
    NONBLANK_STRING,
    SAFE_MAXIMUM,
    STRING,
    ClosedMap,
    Enum,
    Int,
    Maybe,
    Predicate,
    Regex,
    Vector,
)

IDENTIFIER = Regex(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
ENTITY_TYPE = Enum(*(t.value for t in EntityType))
#: A donor's province: one of the 16 voivodeships (#92).
PROVINCE = Enum(*PROVINCES)
VERSION = Int(1, SAFE_MAXIMUM)
TOTAL = Int(0, SAFE_MAXIMUM)

DONOR = ClosedMap(
    {
        "id": IDENTIFIER,
        "entity-type": ENTITY_TYPE,
        "name": NONBLANK_STRING,
        "first-name": Maybe(STRING),
        "street": Maybe(STRING),
        "postal-code": Maybe(STRING),
        "city": Maybe(STRING),
        "province": Maybe(PROVINCE),
        "is-active": BOOLEAN,
        "version": VERSION,
    }
)

DONOR_RESPONSE = ClosedMap({"donor": DONOR})
DONORS_RESPONSE = ClosedMap({"donors": Vector(DONOR), "total": TOTAL})

DONATION = ClosedMap(
    {
        "id": IDENTIFIER,
        "amount": Regex(r"-?[0-9]{1,16}\.[0-9]{4}"),
        "currency": Regex(r"[A-Z]{3}"),
        "received-on": Regex(r"[0-9]{4}-[0-9]{2}-[0-9]{2}"),
    }
)

DETAIL_RESPONSE = ClosedMap(
    {"donor": DONOR, "donations": Vector(DONATION), "donations-total": TOTAL}
)

#: What a donor's history records of a correspondence group: the group as it was or
#: became, with its members' ids and names (null when there was or is no group).
GROUP_AUDIT_VALUE = ClosedMap(
    {
        "id": IDENTIFIER,
        "mailing-header": STRING,
        "primary-donor-id": IDENTIFIER,
        "members": Vector(ClosedMap({"id": IDENTIFIER, "name": STRING})),
    }
)
AUDIT_VALUE = Maybe(
    Predicate(
        "a string, a boolean or a correspondence group",
        lambda v: isinstance(v, str | bool) or not GROUP_AUDIT_VALUE.explain(v),
    )
)
AUDIT_CHANGE = ClosedMap(
    {
        "field": Enum(
            "entity-type",
            "name",
            "first-name",
            "street",
            "postal-code",
            "city",
            "province",
            "is-active",
            "correspondence-group",
        ),
        "before": AUDIT_VALUE,
        "after": AUDIT_VALUE,
    }
)
AUDIT_EVENT = ClosedMap(
    {
        "id": IDENTIFIER,
        "actor-id": IDENTIFIER,
        "actor-name": NONBLANK_STRING,
        "occurred-at": STRING,
        "action": Enum("create", "update", "archive", "merge", "correspondence"),
        "changes": Vector(AUDIT_CHANGE),
    }
)
HISTORY_RESPONSE = ClosedMap({"events": Vector(AUDIT_EVENT), "total": TOTAL})
#: The merge route answers both profiles and how many payments moved (task 70).
MERGE_RESPONSE = ClosedMap({"source": DONOR, "target": DONOR, "moved-donations": TOTAL})
