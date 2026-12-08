"""Correspondence group response contracts.

Mirrors ``src/common/alma_spei/common/contracts/correspondence.cljc`` (``group``,
``group-response``, ``donor-group-response``, ``suggestions-response``).
"""

from alma_spei_tests.contracts.donors import DONOR, IDENTIFIER, VERSION
from alma_spei_tests.contracts.schema import BOOLEAN, STRING, ClosedMap, Maybe, Vector

GROUP = ClosedMap(
    {
        "id": IDENTIFIER,
        "version": VERSION,
        "mailing-header": STRING,
        "primary-donor-id": IDENTIFIER,
        "is-active": BOOLEAN,
        "member-ids": Vector(IDENTIFIER),
    }
)
GROUP_RESPONSE = ClosedMap({"group": GROUP})
DONOR_GROUP_RESPONSE = ClosedMap({"group": Maybe(GROUP), "members": Vector(DONOR)})
SUGGESTIONS_RESPONSE = ClosedMap({"donors": Vector(DONOR), "next-cursor": Maybe(IDENTIFIER)})
