"""Contract tests: correspondence group responses vs contracts/correspondence.cljc.

Also checks a member's history against ``history-response``, whose audit values
may now be a correspondence group snapshot.
"""

from typing import Any

import allure
import pytest

from alma_spei_tests.assertions import assert_matches_contract
from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.contracts import (
    DONOR_GROUP_RESPONSE,
    GROUP_RESPONSE,
    HISTORY_RESPONSE,
    SUGGESTIONS_RESPONSE,
)
from alma_spei_tests.data import DonorFactory, new_household
from alma_spei_tests.steps import correspondence_steps, donors_steps
from alma_spei_tests.steps.correspondence_steps import group_payload
from alma_spei_tests.testbase import BaseContractTest

Donor = dict[str, Any]


@pytest.fixture
def household(donor_factory: DonorFactory, tag: str) -> list[Donor]:
    """Three active donors of this test living at the same address."""
    return [donor_factory(profile) for profile in new_household(tag, 3)]


@allure.feature("Correspondence group contract")
class TestCorrespondenceContract(BaseContractTest):
    def test_group_writes_match_group_response(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Create a group of two donors, update it to all three, then dissolve it
        # 2. Verification: each body satisfies group-response
        first, second, _ = household
        created = correspondence_steps.request_create(
            api, group_payload(f"Państwo {tag}", first, [first, second])
        ).json()
        group = created["group"]
        updated = correspondence_steps.request_update(
            api, group["id"], group_payload(f"Rodzina {tag}", first, household, version=1)
        ).json()
        dissolved = correspondence_steps.request_dissolve(
            api, group["id"], updated["group"]["version"]
        ).json()
        assert_matches_contract(created, GROUP_RESPONSE, "group-response (create)")
        assert_matches_contract(updated, GROUP_RESPONSE, "group-response (update)")
        assert_matches_contract(dissolved, GROUP_RESPONSE, "group-response (dissolve)")

    def test_group_reads_and_history_match_their_contracts(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Group two donors
        # 2. Read a member's group, the third donor's (no group), the suggestions and the
        #    member's history
        # 3. Verification: donor-group-response, suggestions-response and history-response
        first, second, third = household
        correspondence_steps.create_group(api, f"Państwo {tag}", first, [first, second])
        member = correspondence_steps.request_donor_group(api, first["id"]).json()
        outsider = correspondence_steps.request_donor_group(api, third["id"]).json()
        suggestions = correspondence_steps.request_suggestions(api, third["id"]).json()
        history = donors_steps.get_history(api, first["id"]).json()
        assert_matches_contract(member, DONOR_GROUP_RESPONSE, "donor-group-response (member)")
        assert_matches_contract(outsider, DONOR_GROUP_RESPONSE, "donor-group-response (none)")
        assert_matches_contract(suggestions, SUGGESTIONS_RESPONSE, "suggestions-response")
        assert_matches_contract(history, HISTORY_RESPONSE, "history-response")
