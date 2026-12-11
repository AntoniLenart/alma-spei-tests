"""API tests for the province list (#92).

A donor's province is optional. When given, it must be one of the 16
voivodeships, written exactly as the app lists them: lower case, with Polish
letters. Creating and editing a donor, and proposing a new donor while an import
is reviewed, refuse any other value with a Polish message on the ``province``
field, also when the API is called directly. (The master database import is more
forgiving: it matches the names whatever their case or Polish letters; see
``test_source_imports``.)
"""

from http import HTTPStatus
from typing import Any

import allure
import pytest
from assertpy import assert_that, soft_assertions

from alma_spei_tests.assertions import (
    assert_donor_validation_error,
    assert_error_includes,
    assert_status,
)
from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.constants import (
    PROVINCES,
    DonorFieldMessage,
    FieldErrorCode,
    ImportErrorPayload,
)
from alma_spei_tests.data import DonorFactory, DonorProfile, new_donor_profile
from alma_spei_tests.steps import donors_steps, review_steps
from alma_spei_tests.testbase import BaseApiTest

#: Provinces written outside the list, each a different way of getting it wrong.
UNLISTED_PROVINCES = [
    pytest.param("Małopolskie", id="capital-letter"),
    pytest.param("MAZOWIECKIE", id="upper-case"),
    pytest.param("slaskie", id="no-polish-letters"),
    pytest.param("małopolska", id="other-form"),
    pytest.param("mazowieckei", id="typo"),
    pytest.param("Kraków", id="city"),
    pytest.param(" pomorskie ", id="outer-spaces"),
    pytest.param("", id="empty-string"),
    pytest.param("x" * 501, id="very-long"),
]
#: A few of them, for the other ways in.
SOME_UNLISTED_PROVINCES = [UNLISTED_PROVINCES[i] for i in (0, 2, 5)]


@allure.feature("Province list")
class TestProvinceOnDonors(BaseApiTest):
    @pytest.mark.parametrize("province", [*PROVINCES, None])
    def test_a_listed_or_missing_province_is_accepted(
        self, api: AlmaSpeiApi, donor_factory: DonorFactory, tag: str, province: str | None
    ):
        # 1. Create a donor in one of the 16 voivodeships, or without a province
        # 2. Verification: the donor is created with exactly that province
        donor = donor_factory(new_donor_profile(tag=tag).with_changes(province=province))
        assert_that(donor["province"]).described_as(
            f"the donor should keep the province {province!r}"
        ).is_equal_to(province)

    @pytest.mark.parametrize("province", UNLISTED_PROVINCES)
    def test_a_province_outside_the_list_is_refused(
        self, api: AlmaSpeiApi, donor_profile: DonorProfile, tag: str, province: str
    ):
        # 1. Submit a donor whose province is not written as the list has it
        # 2. Verification: 400 invalid on the province with the Polish message; no donor
        #    is stored
        payload = donor_profile.with_changes(province=province).to_payload()
        response = donors_steps.request_create(api, payload)
        with soft_assertions():
            assert_donor_validation_error(response, "province", FieldErrorCode.INVALID)
            assert_that(province_messages(response.json())).described_as(
                "the refusal should ask for a province from the list"
            ).is_equal_to([DonorFieldMessage.PROVINCE])
            assert_that(donors_steps.list_tagged(api, tag)).described_as(
                "a refused donor should not be stored"
            ).is_empty()

    def test_an_edit_can_choose_another_province_and_clear_it(
        self, api: AlmaSpeiApi, donor: dict[str, Any], donor_profile: DonorProfile
    ):
        # 1. Update the donor to another listed province
        # 2. Update it again without a province
        # 3. Verification: both updates are accepted; the card shows the new province,
        #    then none
        other = next(p for p in PROVINCES if p != donor["province"])
        moved = donors_steps.update_donor(
            api,
            donor["id"],
            donor_profile.with_changes(province=other).to_update_payload(donor["version"]),
        )
        cleared = donors_steps.update_donor(
            api,
            donor["id"],
            donor_profile.with_changes(province=None).to_update_payload(donor["version"] + 1),
        )
        card = donors_steps.get_donor(api, donor["id"]).json()["donor"]
        with soft_assertions():
            assert_status(moved, HTTPStatus.OK, "choosing another province")
            assert_that(moved.json().get("donor", {}).get("province")).described_as(
                "the first update should store the new province"
            ).is_equal_to(other)
            assert_status(cleared, HTTPStatus.OK, "clearing the province")
            assert_that(card["province"]).described_as(
                "the card should show no province after it is cleared"
            ).is_none()

    @pytest.mark.parametrize("province", SOME_UNLISTED_PROVINCES)
    def test_an_edit_to_a_province_outside_the_list_is_refused(
        self,
        api: AlmaSpeiApi,
        donor: dict[str, Any],
        donor_profile: DonorProfile,
        province: str,
    ):
        # 1. Update the donor with a province that is not on the list
        # 2. Verification: 400 invalid on the province; the donor keeps its province
        #    and version
        payload = donor_profile.with_changes(province=province).to_update_payload(donor["version"])
        response = donors_steps.update_donor(api, donor["id"], payload)
        card = donors_steps.get_donor(api, donor["id"]).json()["donor"]
        with soft_assertions():
            assert_donor_validation_error(response, "province", FieldErrorCode.INVALID)
            assert_that((card["province"], card["version"])).described_as(
                "a refused edit should change nothing"
            ).is_equal_to((donor["province"], donor["version"]))


@allure.feature("Province list")
class TestProvinceOnProposals(BaseApiTest):
    def test_a_proposed_donor_takes_a_listed_province(
        self, api: AlmaSpeiApi, staged_batch_id: str, tag: str
    ):
        # 1. Propose a new donor in a listed province for a staged import
        # 2. Verification: 201 and the proposal keeps the province
        profile = new_donor_profile(tag=tag).with_changes(province="podlaskie")
        response = review_steps.propose_donor(api, staged_batch_id, profile.to_payload())
        with soft_assertions():
            assert_status(response, HTTPStatus.CREATED, "proposing a donor in a listed province")
            assert_that(response.json().get("proposal", {}).get("profile", {})).described_as(
                "the proposal should keep the province"
            ).contains_entry({"province": "podlaskie"})

    @pytest.mark.parametrize("province", SOME_UNLISTED_PROVINCES)
    def test_a_proposed_donor_outside_the_list_is_refused(
        self, api: AlmaSpeiApi, staged_batch_id: str, tag: str, province: str
    ):
        # 1. Propose a new donor whose province is not on the list
        # 2. Verification: 400 import validation, and the import has no proposal
        profile = new_donor_profile(tag=tag).with_changes(province=province)
        response = review_steps.propose_donor(api, staged_batch_id, profile.to_payload())
        proposals = review_steps.list_proposals(api, staged_batch_id).json()["proposals"]
        with soft_assertions():
            assert_error_includes(response, HTTPStatus.BAD_REQUEST, ImportErrorPayload.VALIDATION)
            assert_that(proposals).described_as(
                "a refused proposal should not be stored"
            ).is_empty()


# --- file-local helpers ------------------------------------------------------------
def province_messages(body: dict[str, Any]) -> list[str]:
    return [e["message"] for e in body.get("errors", []) if e.get("field") == ["province"]]
