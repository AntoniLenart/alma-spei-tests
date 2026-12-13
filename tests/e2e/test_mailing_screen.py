"""E2E tests for the mailing-list screen ("Listy wysyłkowe").

The browser borrows the administrator's API session. A preview by bank year shows
the envelope count, the skipped profiles and groups, and the recipients with their
kind (a single recipient or a correspondence group). The downloads take the
applied preview; changing the filters asks for a new one. A download refreshes the
export history.

Each test previews a bank year no other payment uses (``report_year``), so the list
holds exactly the donors the test paid in it.
"""

import datetime as dt
from typing import Any

import allure
from assertpy import assert_that, soft_assertions
from playwright.sync_api import Page, expect

from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.constants import MailingExport, MailingFieldMessage
from alma_spei_tests.data import DonorFactory, new_donor_profile
from alma_spei_tests.pages import LoginPage, MailingMessages, MailingsPage
from alma_spei_tests.steps import correspondence_steps, reports_steps
from alma_spei_tests.testbase import BaseE2ETest

Donor = dict[str, Any]


@allure.feature("Mailing lists UI")
class TestMailingScreen(BaseE2ETest):
    def test_the_sidebar_opens_the_mailing_screen(self, signed_in_page: Page):
        # 1. Open the app and choose "Listy wysyłkowe" in the sidebar
        # 2. Verification: the screen heading, the year fields and the export history;
        #    no download buttons before a preview
        mailings = MailingsPage(signed_in_page).open_from_nav()
        expect(mailings.heading).to_be_visible()
        expect(mailings.bank_year).to_be_visible()
        expect(mailings.tax_year).to_be_visible()
        expect(mailings.history_heading).to_be_visible()
        expect(mailings.download_csv).to_have_count(0)

    def test_a_preview_shows_the_counts_and_the_recipients(
        self,
        signed_in_page: Page,
        api: AlmaSpeiApi,
        donor_factory: DonorFactory,
        report_year: int,
        tag: str,
    ):
        # 1. Pay a single donor and a member of a correspondence group in the report year
        # 2. Open the mailing screen and preview that bank year
        # 3. Verification: two envelopes and nothing skipped; the single donor and the
        #    group's header are listed with their kind
        single, header = paid_single_and_group(api, donor_factory, report_year, tag)
        mailings = MailingsPage(signed_in_page).open_from_nav().preview(bank_year=report_year)
        expect(mailings.summary_value(MailingMessages.ENVELOPES)).to_have_text("2")
        expect(mailings.summary_value(MailingMessages.SKIPPED_PROFILES)).to_have_text("0")
        expect(mailings.summary_value(MailingMessages.SKIPPED_GROUPS)).to_have_text("0")
        expect(mailings.recipient_rows.filter(has_text=single["name"])).to_contain_text(
            MailingMessages.SINGLE_RECIPIENT
        )
        expect(mailings.recipient_rows.filter(has_text=header)).to_contain_text(
            MailingMessages.GROUP_RECIPIENT
        )

    def test_changing_the_filters_asks_for_a_new_preview(
        self,
        signed_in_page: Page,
        api: AlmaSpeiApi,
        donor_factory: DonorFactory,
        report_year: int,
        tag: str,
    ):
        # 1. Pay a donor in the report year; preview that bank year
        # 2. Change the bank year without previewing again
        # 3. Verification: the screen asks for a new preview and both downloads are disabled
        paid_single_and_group(api, donor_factory, report_year, tag)
        mailings = MailingsPage(signed_in_page).open_from_nav().preview(bank_year=report_year)
        expect(mailings.download_csv).to_be_enabled()
        mailings.bank_year.fill(str(report_year + 1))
        expect(mailings.filters_changed).to_be_visible()
        expect(mailings.download_csv).to_be_disabled()
        expect(mailings.download_xlsx).to_be_disabled()

    def test_a_download_saves_the_list_and_refreshes_the_history(
        self,
        signed_in_page: Page,
        api: AlmaSpeiApi,
        donor_factory: DonorFactory,
        report_year: int,
        tag: str,
    ):
        # 1. Pay a single donor and a group member in the report year; preview that year
        # 2. Download the CSV
        # 3. Verification: the file lista-wysylkowa.csv with the headings and two envelopes;
        #    the screen confirms the download; the newest history entry is a CSV of two
        #    envelopes for that bank year
        paid_single_and_group(api, donor_factory, report_year, tag)
        mailings = MailingsPage(signed_in_page).open_from_nav().preview(bank_year=report_year)
        expect(mailings.download_csv).to_be_enabled()
        with signed_in_page.expect_download() as download_info:
            mailings.download_csv.click()
        download = download_info.value
        rows = reports_steps.csv_rows(download.path().read_bytes())
        expect(mailings.download_started).to_be_visible()
        newest = mailings.history_rows.first
        expect(newest).to_contain_text("CSV")
        expect(newest).to_contain_text(MailingMessages.BANK_YEAR_CRITERIA.format(year=report_year))
        check_file(download.suggested_filename, rows)

    def test_the_screen_works_from_the_keyboard(
        self,
        signed_in_page: Page,
        api: AlmaSpeiApi,
        donor_factory: DonorFactory,
        report_year: int,
        tag: str,
    ):
        # 1. Pay a donor and a group member in the report year
        # 2. Focus "Listy wysyłkowe" in the sidebar and press Enter; type the bank year and
        #    press Enter
        # 3. Verification: the screen opens and the preview shows two envelopes
        paid_single_and_group(api, donor_factory, report_year, tag)
        LoginPage(signed_in_page).open().nav_button(MailingMessages.NAV).press("Enter")
        mailings = MailingsPage(signed_in_page)
        expect(mailings.heading).to_be_focused()
        mailings.bank_year.fill(str(report_year))
        mailings.bank_year.press("Enter")
        expect(mailings.summary_value(MailingMessages.ENVELOPES)).to_have_text("2")

    def test_an_invalid_year_shows_the_polish_message(self, signed_in_page: Page):
        # 1. Open the mailing screen and preview the bank year "20x4"
        # 2. Verification: the Polish message about the payment year
        mailings = MailingsPage(signed_in_page).open_from_nav().preview(bank_year="20x4")
        expect(mailings.errors).to_have_text([MailingFieldMessage.BANK_YEAR])


# --- file-local helpers ------------------------------------------------------------
def paid_single_and_group(
    api: AlmaSpeiApi, donor_factory: DonorFactory, year: int, tag: str
) -> tuple[Donor, str]:
    """A single donor and a two-member group, the single donor and the non-primary member
    paid in ``year``; returns the single donor and the group's header."""
    single, primary, member = (donor_factory(new_donor_profile(tag=f"{tag}-{n}")) for n in range(3))
    header = f"Rodzina Ekranowa {tag}"
    correspondence_steps.create_group(api, header, primary, [primary, member])
    reports_steps.commit_donor_payments(
        api, tag, [(single, dt.date(year, 5, 1), "10,00"), (member, dt.date(year, 5, 2), "10,00")]
    )
    return single, header


def check_file(filename: str, rows: list[list[str]]):
    with soft_assertions():
        assert_that(filename).described_as("the file should be named after the list").is_equal_to(
            f"{MailingExport.FILENAME}.csv"
        )
        assert_that((rows[0], len(rows))).described_as(
            "the file should hold the headings and both envelopes"
        ).is_equal_to((list(MailingExport.HEADINGS), 3))
