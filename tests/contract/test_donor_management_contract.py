"""Contract tests: donor merge and archive responses vs contracts/donors.cljc (task 70)."""

from typing import Any

import allure

from alma_spei_tests.assertions import assert_matches_contract
from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.constants import MERGE_FIELDS, MergeChoice
from alma_spei_tests.contracts import DONOR_RESPONSE, HISTORY_RESPONSE, MERGE_RESPONSE
from alma_spei_tests.data import DonorFactory, new_donor_profile
from alma_spei_tests.steps import donors_steps
from alma_spei_tests.testbase import BaseContractTest


@allure.feature("Donor contract")
class TestDonorManagementContract(BaseContractTest):
    def test_merge_response_and_history_match_contract(
        self, api: AlmaSpeiApi, donor: dict[str, Any], donor_factory: DonorFactory, tag: str
    ):
        # 1. Merge the donor into another one, keeping the target's values
        # 2. Read the source's history
        # 3. Verification: the merge body satisfies merge-response and the history with its
        #    "merge" entry satisfies history-response
        target = donor_factory(new_donor_profile(tag=f"{tag}-cel"))
        choices = {f: MergeChoice.TARGET for f in MERGE_FIELDS if donor.get(f) != target.get(f)}
        merged = donors_steps.merge_donors(api, donor, target, choices)
        history = donors_steps.get_history(api, donor["id"]).json()
        assert_matches_contract(merged, MERGE_RESPONSE, "merge-response")
        assert_matches_contract(history, HISTORY_RESPONSE, "history-response")

    def test_archive_response_matches_contract(self, api: AlmaSpeiApi, donor: dict[str, Any]):
        # 1. Archive the donor
        # 2. Verification: the body satisfies donor-response
        body = donors_steps.request_archive(api, donor["id"], donor["version"]).json()
        assert_matches_contract(body, DONOR_RESPONSE, "donor-response")
