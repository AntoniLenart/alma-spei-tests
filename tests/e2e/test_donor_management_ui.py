"""E2E tests for the merge and archive dialogs of the donor card (task 71, PBI-8).

An active donor card offers "Połącz z innym profilem" and "Archiwizuj profil".
The merge dialog searches another active profile, says which profile stays and
which is archived, asks for the value of every differing field and confirms the
merge; the card then shows the retained profile with all the payments. The
archive dialog explains that the payments and history stay. A profile changed
meanwhile must be reloaded before a new confirmation.

The browser borrows the administrator's API session (``signed_in_page``).
"""

from typing import Any

import allure
from assertpy import assert_that
from playwright.sync_api import Page, expect

from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.constants import MergeChoice
from alma_spei_tests.data import DonorFactory, DonorProfile, new_donor_profile
from alma_spei_tests.pages import DonorCardPage, DonorMessages
from alma_spei_tests.steps import donors_steps, ui_steps
from alma_spei_tests.steps.execution_steps import CommittedImport
from alma_spei_tests.testbase import BaseE2ETest

#: The payments the source donor received from ``committed_import``.
SOURCE_PAYMENTS = 2
#: The edit that makes the open card outdated.
CHANGED_CITY = "Wieliczka"


@allure.feature("Donor merge and archive UI")
class TestMergeDialog(BaseE2ETest):
    def test_a_merge_keeps_the_chosen_profile_with_every_payment(
        self,
        signed_in_page: Page,
        api: AlmaSpeiApi,
        committed_import: CommittedImport,
        donor: dict[str, Any],
        donor_factory: DonorFactory,
        tag: str,
    ):
        # 1. Open the card of the donor with two imported payments
        # 2. Open the merge dialog, search for another active profile and choose it
        # 3. Check the summary, then choose the kept profile's value for every differing
        #    field and confirm
        # 4. Verification: the summary names the kept and the archived profile and counts
        #    the payments to move; confirming needs every choice; afterwards the card shows
        #    the kept profile with both payments, and the source is archived
        target = donor_factory(new_donor_profile(tag=f"{tag}-cel"))
        card = open_card(signed_in_page, donor["name"], tag)
        ui_steps.choose_merge_target(card, f"{tag}-cel", target["name"])
        expect(card.merge_summary).to_contain_text(DonorMessages.KEPT_PROFILE + target["name"])
        expect(card.merge_summary).to_contain_text(DonorMessages.ARCHIVED_PROFILE + donor["name"])
        expect(card.merge_summary).to_contain_text(
            DonorMessages.SOURCE_PAYMENTS.format(count=SOURCE_PAYMENTS)
        )
        expect(card.confirm_merge_button).to_be_disabled()
        ui_steps.choose_every_merge_field(card, MergeChoice.TARGET)
        card.confirm_merge_button.click()
        expect(card.notice(DonorMessages.MERGED)).to_be_visible()
        expect(card.heading).to_have_text(target["name"])
        expect(card.payment_rows).to_have_count(SOURCE_PAYMENTS)
        source = donors_steps.get_donor(api, donor["id"]).json()["donor"]
        expect(card.dialog).to_have_count(0)
        assert_archived(source)

    def test_the_dialog_takes_the_focus_and_cancelling_changes_nothing(
        self, signed_in_page: Page, api: AlmaSpeiApi, donor: dict[str, Any], tag: str
    ):
        # 1. Open the donor's card and its merge dialog
        # 2. Close it with Escape
        # 3. Verification: the dialog starts on "Anuluj"; Escape closes it and returns the
        #    focus to "Połącz z innym profilem"; the donor is unchanged
        card = open_card(signed_in_page, donor["name"], tag)
        card.merge_button.click()
        expect(card.cancel_button).to_be_focused()
        signed_in_page.keyboard.press("Escape")
        expect(card.dialog).to_have_count(0)
        expect(card.merge_button).to_be_focused()
        current = donors_steps.get_donor(api, donor["id"]).json()["donor"]
        expect(card.heading).to_have_text(current["name"])
        assert_unchanged(current, donor)

    def test_a_profile_changed_meanwhile_must_be_reloaded(
        self,
        signed_in_page: Page,
        api: AlmaSpeiApi,
        donor: dict[str, Any],
        donor_profile: DonorProfile,
        donor_factory: DonorFactory,
        tag: str,
    ):
        # 1. Open the donor's card, its merge dialog, and choose another profile and every
        #    field
        # 2. Change the donor's city through the API
        # 3. Confirm the merge, then reload the card from the dialog
        # 4. Verification: the Polish "profile changed" alert with a reload button; after
        #    reloading, the card shows the new city and the donor is still active
        target = donor_factory(new_donor_profile(tag=f"{tag}-cel"))
        card = open_card(signed_in_page, donor["name"], tag)
        ui_steps.choose_merge_target(card, f"{tag}-cel", target["name"])
        ui_steps.choose_every_merge_field(card, MergeChoice.TARGET)
        changed = donor_profile.with_changes(city=CHANGED_CITY).to_payload()
        donors_steps.update_donor(api, donor["id"], changed | {"version": donor["version"]})
        card.confirm_merge_button.click()
        expect(card.dialog_alert).to_have_text(
            DonorMessages.STALE_PROFILE + DonorMessages.RELOAD_CARD
        )
        card.reload_card_button.click()
        expect(card.profile_value(DonorMessages.CITY_FIELD)).to_have_text(CHANGED_CITY)
        assert_active(api, donor["id"])


@allure.feature("Donor merge and archive UI")
class TestArchiveDialog(BaseE2ETest):
    def test_archiving_explains_what_stays_and_archives_the_profile(
        self, signed_in_page: Page, api: AlmaSpeiApi, donor: dict[str, Any], tag: str
    ):
        # 1. Open the donor's card and archive it through its dialog
        # 2. Verification: the dialog explains that payments and history stay; the card
        #    confirms the archive and offers neither archive nor merge any more; the donor
        #    is archived
        card = open_card(signed_in_page, donor["name"], tag)
        ui_steps.archive_via_dialog(card)
        expect(card.archive_button).to_have_count(0)
        expect(card.merge_button).to_have_count(0)
        assert_archived(donors_steps.get_donor(api, donor["id"]).json()["donor"])


# --- file-local helpers ------------------------------------------------------------
def open_card(page: Page, name: str, tag: str) -> DonorCardPage:
    donors = ui_steps.search_donors(ui_steps.open_donor_list(page), tag)
    return ui_steps.open_donor_card(donors, name)


def assert_archived(donor: dict[str, Any]):
    assert_that(donor["is-active"]).described_as("the profile should be archived").is_false()


def assert_unchanged(current: dict[str, Any], before: dict[str, Any]):
    assert_that((current["version"], current["is-active"])).described_as(
        "cancelling the dialog should leave the donor unchanged"
    ).is_equal_to((before["version"], before["is-active"]))


def assert_active(api: AlmaSpeiApi, donor_id: str):
    donor = donors_steps.get_donor(api, donor_id).json()["donor"]
    assert_that(donor["is-active"]).described_as(
        "a refused merge should leave the donor active"
    ).is_true()
