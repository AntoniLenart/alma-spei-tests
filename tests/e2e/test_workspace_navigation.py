"""E2E tests for workspace navigation and the sign-in form (tasks 86 and 88).

The donor list and every donor card have their own address (``#donors`` and
``#donors/<id>``), so the browser's Back button returns to the list instead of
leaving the app, and a card can be opened directly. The sidebar item of the
current section takes a card back to the list, and on a narrow screen the menu
folds again after a choice. A refused sign-in keeps the username and clears
the password.
"""

import re
from typing import Any

import allure
from playwright.sync_api import Page, ViewportSize, expect

from alma_spei_tests.pages import (
    AuthMessages,
    DonorCardPage,
    DonorListPage,
    DonorMessages,
    LoginPage,
)
from alma_spei_tests.steps import ui_steps
from alma_spei_tests.testbase import BaseE2ETest

#: A phone-sized screen, where the menu folds behind a toggle.
NARROW_VIEWPORT: ViewportSize = {"width": 390, "height": 844}
#: The address of the donor list.
DONOR_LIST_URL = re.compile(r"#donors$")
#: A password that signs nobody in.
WRONG_PASSWORD = "Nieprawidlowe#Haslo1"


def card_url(donor_id: str) -> re.Pattern[str]:
    return re.compile(rf"#donors/{donor_id}$")


@allure.feature("Workspace navigation")
class TestDonorAddresses(BaseE2ETest):
    def test_back_from_a_donor_card_returns_to_the_list(
        self, signed_in_page: Page, donor: dict[str, Any], tag: str
    ):
        # 1. Open the donor list and the donor's card
        # 2. Go back in the browser
        # 3. Verification: the list and the card have their own addresses, and Back
        #    returns from the card to the list inside the app
        donors = ui_steps.search_donors(ui_steps.open_donor_list(signed_in_page), tag)
        expect(signed_in_page).to_have_url(DONOR_LIST_URL)
        ui_steps.open_donor_card(donors, donor["name"])
        expect(signed_in_page).to_have_url(card_url(donor["id"]))
        signed_in_page.go_back()
        expect(DonorListPage(signed_in_page).heading).to_be_visible()
        expect(signed_in_page).to_have_url(DONOR_LIST_URL)

    def test_a_card_address_opens_the_card(self, signed_in_page: Page, donor: dict[str, Any]):
        # 1. Open the app at the donor card's address
        # 2. Verification: the card of that donor is shown
        signed_in_page.goto(f"/#donors/{donor['id']}")
        expect(DonorCardPage(signed_in_page).heading).to_have_text(donor["name"])

    def test_the_current_sidebar_item_takes_a_card_back_to_the_list(
        self, signed_in_page: Page, donor: dict[str, Any], tag: str
    ):
        # 1. Open the donor's card
        # 2. Choose "Darczyńcy" in the sidebar
        # 3. Verification: the donor list is shown
        donors = ui_steps.search_donors(ui_steps.open_donor_list(signed_in_page), tag)
        ui_steps.open_donor_card(donors, donor["name"])
        LoginPage(signed_in_page).nav_button(DonorMessages.LIST_HEADING).click()
        expect(DonorListPage(signed_in_page).heading).to_be_visible()
        expect(signed_in_page).to_have_url(DONOR_LIST_URL)

    def test_a_narrow_menu_folds_after_a_choice(self, signed_in_page: Page):
        # 1. Open the app on a phone-sized screen and open the menu
        # 2. Choose "Darczyńcy"
        # 3. Verification: the donor list is shown and the menu is folded again
        signed_in_page.set_viewport_size(NARROW_VIEWPORT)
        login = LoginPage(signed_in_page).open()
        login.menu_toggle.click()
        login.nav_button(DonorMessages.LIST_HEADING).click()
        expect(DonorListPage(signed_in_page).heading).to_be_visible()
        expect(login.menu_toggle).to_have_text(AuthMessages.OPEN_MENU)
        expect(login.main_nav).to_be_hidden()


@allure.feature("Workspace navigation")
class TestSignInForm(BaseE2ETest):
    def test_a_refused_sign_in_keeps_the_username_and_clears_the_password(
        self, page: Page, tag: str
    ):
        # 1. Open the sign-in form and sign in with a wrong password
        # 2. Verification: the refusal is shown; the username stays and the password field
        #    is empty
        username = f"qa.{tag.lower()}"
        login = ui_steps.open_login(page)
        ui_steps.log_in_via_form(login, username, WRONG_PASSWORD)
        expect(login.alert).to_have_text(AuthMessages.INVALID_CREDENTIALS)
        expect(login.username_input).to_have_value(username)
        expect(login.password_input).to_have_value("")
