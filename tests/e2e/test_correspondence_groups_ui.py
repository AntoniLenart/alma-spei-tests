"""E2E tests for the correspondence group on the donor card (PBI-9, the interface).

The card shows the donor's correspondence group: the mailing header, the members
as links to their cards and the primary recipient. An active donor can create
or edit a group in a native <dialog>, which says that each donor's payments stay
separate, suggests active donors from the same address without ticking any of
them, and can search any active donor. Leaving fewer than two members dissolves
the group after a confirmation. The dialog opens with the focus on "Anuluj",
Escape closes it, and the focus goes back to the button that opened it.

The browser borrows the administrator's API session (``signed_in_page``).
"""

from typing import Any

import allure
import pytest
from assertpy import assert_that, soft_assertions
from playwright.sync_api import Dialog, Page, expect

from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.constants import DonorStatusFilter
from alma_spei_tests.data import DonorFactory, new_donor_profile, new_household
from alma_spei_tests.pages import DonorCardPage, GroupUiMessages
from alma_spei_tests.steps import correspondence_steps, donors_steps, ui_steps
from alma_spei_tests.testbase import BaseE2ETest

Donor = dict[str, Any]


@pytest.fixture
def household(donor_factory: DonorFactory, tag: str) -> list[Donor]:
    """Three active donors of this test living at the same address."""
    return [donor_factory(profile) for profile in new_household(tag, 3)]


@allure.feature("Correspondence groups UI")
class TestGroupSection(BaseE2ETest):
    def test_a_donor_outside_any_group_is_told_so_and_can_start_one(
        self, signed_in_page: Page, household: list[Donor], tag: str
    ):
        # 1. Open the card of a donor that is in no group
        # 2. Verification: the group section says so and offers "Utwórz grupę"
        card = open_card(signed_in_page, household[0]["name"], tag)
        expect(card.group_section).to_contain_text(GroupUiMessages.NO_GROUP)
        expect(card.group_button(GroupUiMessages.CREATE)).to_be_enabled()

    def test_the_section_shows_the_group_and_links_to_the_other_members(
        self, signed_in_page: Page, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Group the first two donors through the API, the second as primary recipient
        # 2. Open the first donor's card
        # 3. Follow the link to the second member
        # 4. Verification: the section shows the header and both members with the primary
        #    recipient marked; the link opens the second member's card
        first, second, _ = household
        correspondence_steps.create_group(api, f"Państwo {tag}", second, [first, second])
        card = open_card(signed_in_page, first["name"], tag)
        expect(card.group_header).to_have_text(f"Państwo {tag}")
        expect(card.group_members).to_have_count(2)
        expect(card.group_member(second["name"])).to_contain_text(GroupUiMessages.PRIMARY_MARK)
        expect(card.group_member(first["name"])).not_to_contain_text(GroupUiMessages.PRIMARY_MARK)
        expect(card.group_button(GroupUiMessages.EDIT)).to_be_enabled()
        card.group_member(second["name"]).get_by_role("button").click()
        expect(card.heading).to_have_text(second["name"])

    def test_an_archived_donor_card_offers_no_group_change(
        self, signed_in_page: Page, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Archive a donor through the API
        # 2. Open its card from the list of archived donors
        # 3. Verification: the section says it is in no group and offers no button
        donor = household[0]
        donors_steps.request_archive(api, donor["id"], donor["version"])
        donors = ui_steps.open_donor_list(signed_in_page)
        donors.filter_by_status(DonorStatusFilter.ARCHIVED)
        card = ui_steps.open_donor_card(ui_steps.search_donors(donors, tag), donor["name"])
        expect(card.group_section).to_contain_text(GroupUiMessages.NO_GROUP)
        expect(card.group_section.get_by_role("button")).to_have_count(0)


@allure.feature("Correspondence groups UI")
class TestGroupDialog(BaseE2ETest):
    def test_a_group_is_made_from_an_address_suggestion(
        self, signed_in_page: Page, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Open the first donor's card and start a group
        # 2. Check the dialog: the note about separate payments and both housemates
        #    suggested, neither ticked
        # 3. Tick the second donor, type the header and save
        # 4. Verification: the card confirms the save and shows the group with the first
        #    donor (the default) as primary recipient; the API has the same group
        first, second, third = household
        card = ui_steps.open_group_dialog(
            open_card(signed_in_page, first["name"], tag), GroupUiMessages.CREATE
        )
        expect(card.group_dialog).to_contain_text(GroupUiMessages.PAYMENTS_STAY_APART)
        for mate in (second, third):
            expect(card.group_checkbox(mate["name"], card.group_suggestions)).not_to_be_checked()
        ui_steps.tick_group_member(card, second["name"], card.group_suggestions)
        card.group_header_input.fill(f"Państwo {tag}")
        ui_steps.save_group(card)
        expect(card.group_header).to_have_text(f"Państwo {tag}")
        expect(card.group_member(first["name"])).to_contain_text(GroupUiMessages.PRIMARY_MARK)
        group = correspondence_steps.donor_group(api, first["id"])["group"]
        with soft_assertions():
            assert_that(sorted(group["member-ids"])).described_as(
                "the saved group should hold the donor and the ticked housemate"
            ).is_equal_to(sorted([first["id"], second["id"]]))
            assert_that(group["primary-donor-id"]).described_as(
                "the card's donor should be the default primary recipient"
            ).is_equal_to(first["id"])

    def test_any_active_donor_can_be_found_and_made_primary(
        self,
        signed_in_page: Page,
        api: AlmaSpeiApi,
        household: list[Donor],
        donor_factory: DonorFactory,
        tag: str,
    ):
        # 1. Create a donor at another address
        # 2. Open the first donor's card and start a group
        # 3. Search the other donor, tick it, make it the primary recipient and save
        # 4. Verification: the API has the group of both, the found donor as primary
        first = household[0]
        elsewhere = donor_factory(new_donor_profile(tag=f"{tag}-daleko"))
        card = ui_steps.open_group_dialog(
            open_card(signed_in_page, first["name"], tag), GroupUiMessages.CREATE
        )
        card.group_search.get_by_label(GroupUiMessages.SEARCH_FIELD).fill(f"{tag}-daleko")
        card.group_search.get_by_role("button", name=GroupUiMessages.SEARCH_BUTTON).click()
        ui_steps.tick_group_member(card, elsewhere["name"], card.group_search)
        card.group_header_input.fill(f"Przyjaciele {tag}")
        card.group_primary_select.select_option(label=elsewhere["name"])
        ui_steps.save_group(card)
        group = correspondence_steps.donor_group(api, first["id"])["group"]
        assert_that((sorted(group["member-ids"]), group["primary-donor-id"])).described_as(
            "the found donor should join as primary recipient"
        ).is_equal_to((sorted([first["id"], elsewhere["id"]]), elsewhere["id"]))

    def test_the_dialog_starts_on_cancel_and_escape_closes_it(
        self, signed_in_page: Page, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Open the first donor's card and start a group
        # 2. Check the focus, then press Escape
        # 3. Verification: the focus starts on "Anuluj"; Escape closes the dialog and
        #    returns the focus to "Utwórz grupę"; no group is created
        first = household[0]
        card = ui_steps.open_group_dialog(
            open_card(signed_in_page, first["name"], tag), GroupUiMessages.CREATE
        )
        expect(card.group_dialog_button(GroupUiMessages.CANCEL)).to_be_focused()
        signed_in_page.keyboard.press("Escape")
        expect(card.group_dialog).to_have_count(0)
        expect(card.group_button(GroupUiMessages.CREATE)).to_be_focused()
        assert_that(correspondence_steps.donor_group(api, first["id"])["group"]).described_as(
            "closing the dialog should create nothing"
        ).is_none()

    def test_leaving_one_member_dissolves_the_group_after_confirmation(
        self, signed_in_page: Page, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Group the first two donors through the API
        # 2. Open the first donor's card, edit the group and untick the second donor
        # 3. Press "Rozwiąż grupę" and accept the confirmation
        # 4. Verification: the confirmation asked about dissolving; the card says the
        #    donor is in no group; the API agrees
        first, second, _ = household
        correspondence_steps.create_group(api, f"Państwo {tag}", first, [first, second])
        card = ui_steps.open_group_dialog(
            open_card(signed_in_page, first["name"], tag), GroupUiMessages.EDIT
        )
        ui_steps.untick_group_member(card, second["name"])
        questions: list[str] = []

        def accept(dialog: Dialog):
            questions.append(dialog.message)
            dialog.accept()

        signed_in_page.once("dialog", accept)
        ui_steps.save_group(card, GroupUiMessages.DISSOLVE)
        expect(card.group_section).to_contain_text(GroupUiMessages.NO_GROUP)
        with soft_assertions():
            assert_that(questions).described_as("dissolving should be confirmed first").is_equal_to(
                [GroupUiMessages.DISSOLVE_QUESTION]
            )
            assert_that(correspondence_steps.donor_group(api, second["id"])["group"]).described_as(
                "the group should be dissolved"
            ).is_none()


# --- file-local helpers ------------------------------------------------------------
def open_card(page: Page, name: str, tag: str) -> DonorCardPage:
    donors = ui_steps.search_donors(ui_steps.open_donor_list(page), tag)
    return ui_steps.open_donor_card(donors, name)
