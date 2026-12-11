"""E2E tests for choosing a province from the list (#92).

The province cannot be typed any more. The donor card's edit form and the new
donor form of an import exception both offer a native list: "— nie podano —"
(the province is optional) and the 16 voivodeships. A chosen province is saved
and recorded in the donor's history; "— nie podano —" clears it.

The browser borrows the administrator's API session (``signed_in_page``).
"""

from typing import Any

import allure
from assertpy import assert_that
from playwright.sync_api import Page, expect

from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.constants import PROVINCES, AuditAction
from alma_spei_tests.data import BankStatement, DonorProfile, new_donor_profile
from alma_spei_tests.pages import DonorCardPage, DonorMessages
from alma_spei_tests.steps import donors_steps, review_steps, ui_steps
from alma_spei_tests.testbase import BaseE2ETest

#: The options of every province list, in order.
PROVINCE_OPTIONS = [DonorMessages.NO_PROVINCE, *PROVINCES]


@allure.feature("Province list UI")
class TestProvinceOnTheCard(BaseE2ETest):
    def test_the_edit_form_offers_the_16_provinces_and_no_free_text(
        self, signed_in_page: Page, donor: dict[str, Any], donor_profile: DonorProfile, tag: str
    ):
        # 1. Open the donor's card and start editing
        # 2. Verification: the province is a list, not a text box, with "— nie podano —"
        #    and the 16 voivodeships, set to the donor's province
        card = open_card(signed_in_page, donor_profile.name, tag)
        card.start_editing()
        province = card.edit_field("province")
        expect(province).to_have_js_property("tagName", "SELECT")
        expect(province.locator("option")).to_have_text(PROVINCE_OPTIONS)
        expect(province).to_have_value(donor["province"])

    def test_a_chosen_province_is_saved_and_recorded_in_history(
        self,
        signed_in_page: Page,
        api: AlmaSpeiApi,
        donor: dict[str, Any],
        donor_profile: DonorProfile,
        tag: str,
    ):
        # 1. Open the donor's card
        # 2. Choose another province and save
        # 3. Verification: the save is confirmed, the card shows the province, the newest
        #    history entry is an edit, and the API has the province
        other = next(p for p in PROVINCES if p != donor["province"])
        card = open_card(signed_in_page, donor_profile.name, tag)
        ui_steps.choose_and_save(card, "province", other)
        ui_steps.wait_until_saved(card)
        expect(card.profile_value(DonorMessages.PROVINCE_FIELD)).to_have_text(other)
        expect(card.history_entries.first).to_have_text(
            DonorMessages.ACTION_LABELS[AuditAction.UPDATE]
        )
        assert_that(
            donors_steps.get_donor(api, donor["id"]).json()["donor"]["province"]
        ).described_as("the chosen province should reach the backend").is_equal_to(other)

    def test_no_province_clears_it(
        self,
        signed_in_page: Page,
        api: AlmaSpeiApi,
        donor: dict[str, Any],
        donor_profile: DonorProfile,
        tag: str,
    ):
        # 1. Open the donor's card
        # 2. Choose "— nie podano —" and save
        # 3. Verification: the save is confirmed, the card shows no province, and the API
        #    has none
        card = open_card(signed_in_page, donor_profile.name, tag)
        ui_steps.choose_and_save(card, "province", "")
        ui_steps.wait_until_saved(card)
        expect(card.profile_value(DonorMessages.PROVINCE_FIELD)).to_have_text(
            DonorMessages.EMPTY_VALUE
        )
        assert_that(
            donors_steps.get_donor(api, donor["id"]).json()["donor"]["province"]
        ).described_as("'— nie podano —' should clear the province").is_none()


@allure.feature("Province list UI")
class TestProvinceOnANewDonor(BaseE2ETest):
    def test_a_new_donor_for_an_exception_gets_its_province_from_the_list(
        self,
        signed_in_page: Page,
        api: AlmaSpeiApi,
        staged_upload: dict[str, Any],
        bank_statement: BankStatement,
        tag: str,
    ):
        # 1. Open a staged import, run the matching and explain row 1
        # 2. Open the new donor form and check its province list
        # 3. Prepare the new donor in a chosen province
        # 4. Verification: the form offers "— nie podano —" and the 16 voivodeships; the
        #    saved proposal has the chosen province
        batch = staged_upload["batch"]
        profile = new_donor_profile(tag=tag).with_changes(province="warmińsko-mazurskie")
        review = ui_steps.open_review_batch(signed_in_page, batch["id"], batch["original-filename"])
        ui_steps.run_matching(review)
        ui_steps.explain_exception(review, 1, bank_statement.rows[0].sender)
        ui_steps.open_new_donor_form(review)
        expect(review.proposal_field("province").locator("option")).to_have_text(PROVINCE_OPTIONS)
        ui_steps.save_new_donor(review, profile)
        proposals = review_steps.list_proposals(api, batch["id"]).json()["proposals"]
        assert_that([p["profile"]["province"] for p in proposals]).described_as(
            "the proposal should carry the chosen province"
        ).is_equal_to([profile.province])


# --- file-local helpers ------------------------------------------------------------
def open_card(page: Page, name: str, tag: str) -> DonorCardPage:
    donors = ui_steps.search_donors(ui_steps.open_donor_list(page), tag)
    return ui_steps.open_donor_card(donors, name)
