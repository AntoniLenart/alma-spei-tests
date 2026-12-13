"""E2E tests for the financial reports screen ("Zestawienia finansowe").

The browser borrows the administrator's API session. The bank section shows the
totals per month and currency and the contributing payments for the applied
filters (the minimum amount takes a Polish decimal comma) and downloads them as
CSV or XLSX; changed filters must be applied before a download. The source data
section lists the tax and master imports and shows the evidence of the chosen one.

Each bank test reports a year no other payment uses (``report_year``), so the
report holds exactly the payments the test committed in it.
"""

import datetime as dt
from typing import Any

import allure
from assertpy import assert_that, soft_assertions
from playwright.sync_api import Page, expect

from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.constants import (
    REVIEW_CURRENCY,
    ImportSource,
    ReportExport,
    ReportFieldMessage,
)
from alma_spei_tests.data.sources import TAX_FIRST_DATA_ROW, TaxRow, TaxSubject, tax_csv
from alma_spei_tests.pages import LoginPage, ReportMessages, ReportsPage
from alma_spei_tests.steps import imports_steps, reports_steps
from alma_spei_tests.testbase import BaseE2ETest

Donor = dict[str, Any]


@allure.feature("Financial reports UI")
class TestBankReportScreen(BaseE2ETest):
    def test_the_sidebar_opens_the_bank_report_of_the_current_year(self, signed_in_page: Page):
        # 1. Open the app and choose "Zestawienia finansowe" in the sidebar
        # 2. Verification: the screen heading, the bank section chosen, and the filters set
        #    to the whole current year by month for all donors
        reports = ReportsPage(signed_in_page).open_from_nav()
        year = dt.date.today().year
        expect(reports.heading).to_be_visible()
        expect(reports.section_button(ReportMessages.BANK_SECTION)).to_have_attribute(
            "aria-pressed", "true"
        )
        expect(reports.field(ReportMessages.FROM)).to_have_value(f"{year}-01-01")
        expect(reports.field(ReportMessages.TO)).to_have_value(f"{year}-12-31")
        expect(reports.select(ReportMessages.GRAIN)).to_have_value("month")
        expect(reports.select(ReportMessages.DONOR_STATUS)).to_have_value("all")

    def test_the_report_shows_the_totals_and_the_payments(
        self, signed_in_page: Page, api: AlmaSpeiApi, donor: Donor, report_year: int, tag: str
    ):
        # 1. Commit payments of 10.00 in January and 2.50 in February of the report year
        # 2. Show that year's report
        # 3. Verification: a total per month with its amount and count, and each payment
        #    with its date, amount, a link to the donor and its import row
        y = report_year
        reports_steps.commit_payments(
            api, tag, [(dt.date(y, 1, 15), "10,00"), (dt.date(y, 2, 1), "2,50")], donor
        )
        reports = ReportsPage(signed_in_page).open_from_nav().show_year(y)
        expect(reports.table_rows(ReportMessages.TOTALS_TABLE)).to_have_text(
            [
                f"01.{y}{REVIEW_CURRENCY}10,001",
                f"02.{y}{REVIEW_CURRENCY}2,501",
            ]
        )
        payments = reports.table_rows(ReportMessages.PAYMENTS_TABLE)
        expect(payments).to_have_count(2)
        expect(payments.first).to_contain_text(f"15.01.{y}")
        expect(payments.first).to_contain_text("10,00")
        expect(
            payments.first.get_by_role("link", name=ReportMessages.SOURCE_ROW.format(row=1))
        ).to_be_visible()
        expect(payments.nth(1).get_by_role("link")).to_have_count(2)

    def test_the_minimum_amount_takes_a_decimal_comma(
        self, signed_in_page: Page, api: AlmaSpeiApi, donor: Donor, report_year: int, tag: str
    ):
        # 1. Commit payments of 4.99 and 5.00 in the report year
        # 2. Show that year's report from a minimum of "5,00"
        # 3. Verification: only the 5.00 payment is reported
        y = report_year
        reports_steps.commit_payments(
            api, tag, [(dt.date(y, 6, 1), "4,99"), (dt.date(y, 6, 2), "5,00")], donor
        )
        reports = ReportsPage(signed_in_page).open_from_nav().show_year(y, minimum="5,00")
        expect(reports.table_rows(ReportMessages.TOTALS_TABLE)).to_have_text(
            [f"06.{y}{REVIEW_CURRENCY}5,001"]
        )

    def test_changed_filters_must_be_applied_before_downloading(
        self, signed_in_page: Page, api: AlmaSpeiApi, donor: Donor, report_year: int, tag: str
    ):
        # 1. Commit a payment in the report year and show that year's report
        # 2. Change the minimum amount without applying it
        # 3. Verification: the screen asks to apply the filters and both downloads are
        #    disabled
        reports_steps.commit_payments(api, tag, [(dt.date(report_year, 3, 1), "7,00")], donor)
        reports = ReportsPage(signed_in_page).open_from_nav().show_year(report_year)
        expect(reports.download_csv).to_be_enabled()
        reports.field(ReportMessages.MINIMUM).fill("100")
        expect(reports.status(ReportMessages.APPLY_FILTERS)).to_be_visible()
        expect(reports.download_csv).to_be_disabled()
        expect(reports.download_xlsx).to_be_disabled()

    def test_a_download_saves_the_applied_report(
        self, signed_in_page: Page, api: AlmaSpeiApi, donor: Donor, report_year: int, tag: str
    ):
        # 1. Commit two payments in one month of the report year and show that year
        # 2. Download the CSV
        # 3. Verification: zestawienie-wplat.csv with the headings, the month total and both
        #    payments
        y = report_year
        reports_steps.commit_payments(
            api, tag, [(dt.date(y, 9, 1), "1,00"), (dt.date(y, 9, 2), "2,00")], donor
        )
        reports = ReportsPage(signed_in_page).open_from_nav().show_year(y)
        expect(reports.download_csv).to_be_enabled()
        with signed_in_page.expect_download() as download_info:
            reports.download_csv.click()
        download = download_info.value
        rows = reports_steps.csv_rows(download.path().read_bytes())
        with soft_assertions():
            assert_that(download.suggested_filename).described_as(
                "the file should be named after the report"
            ).is_equal_to(f"{ReportExport.FILENAME}.csv")
            assert_that([row[0] for row in rows]).described_as(
                "the file should hold the headings, the month total and both payments"
            ).is_equal_to(
                [
                    ReportExport.HEADINGS[0],
                    ReportExport.TOTAL_ROW,
                    ReportExport.PAYMENT_ROW,
                    ReportExport.PAYMENT_ROW,
                ]
            )

    def test_the_report_works_from_the_keyboard(
        self, signed_in_page: Page, api: AlmaSpeiApi, donor: Donor, report_year: int, tag: str
    ):
        # 1. Commit a payment in the report year
        # 2. Focus "Zestawienia finansowe" in the sidebar and press Enter; set the dates, then
        #    press Enter in the minimum amount field
        # 3. Verification: the screen opens with its heading focused and the report of the
        #    year is shown
        reports_steps.commit_payments(api, tag, [(dt.date(report_year, 4, 1), "3,00")], donor)
        LoginPage(signed_in_page).open().nav_button(ReportMessages.NAV).press("Enter")
        reports = ReportsPage(signed_in_page)
        expect(reports.heading).to_be_focused()
        reports.field(ReportMessages.FROM).fill(f"{report_year:04d}-01-01")
        reports.field(ReportMessages.TO).fill(f"{report_year:04d}-12-31")
        reports.field(ReportMessages.MINIMUM).press("Enter")
        expect(reports.table_rows(ReportMessages.TOTALS_TABLE)).to_have_text(
            [f"04.{report_year}{REVIEW_CURRENCY}3,001"]
        )

    def test_a_reversed_range_shows_the_polish_message(self, signed_in_page: Page):
        # 1. Show the report from 31 December to 1 January of the same year
        # 2. Verification: the Polish message about the period
        reports = ReportsPage(signed_in_page).open_from_nav()
        reports.field(ReportMessages.FROM).fill("2026-12-31")
        reports.field(ReportMessages.TO).fill("2026-01-01")
        reports.show_report.click()
        expect(reports.errors).to_have_text([ReportFieldMessage.PERIOD])


@allure.feature("Financial reports UI")
class TestSourceDataScreen(BaseE2ETest):
    def test_a_tax_list_shows_its_rows_with_amounts_and_subjects(
        self, signed_in_page: Page, api: AlmaSpeiApi, tag: str
    ):
        # 1. Stage a 1.5% list with a named taxpayer (12,50) and an anonymous declaration
        #    (7,05)
        # 2. Open "Dane źródłowe", choose the list and show its data
        # 3. Verification: one row per entry - "Z danymi" with the taxpayer given and
        #    "Anonimowy" with neither - each with its amount and its row
        filename = f"{tag}.csv"
        rows = [
            TaxRow("1", TaxSubject("Jan", f"Ekranowy {tag}", "ul. Polna 2, 30-002 Kraków")),
            TaxRow("2", amount="7,05"),
        ]
        batch = imports_steps.upload_staged(api, filename, tax_csv(rows), source=ImportSource.TAX)[
            "batch"
        ]
        reports = ReportsPage(signed_in_page).open_from_nav().open_sources()
        expect(reports.source_option(filename)).to_have_count(1)
        reports.source_file.select_option(value=batch["id"])
        reports.show_sources.click()
        table = reports.table_rows(ReportMessages.TAX_SOURCE_TABLE)
        expect(table).to_have_count(2)
        expect(table.first).to_contain_text(ReportMessages.WITH_SUBJECTS)
        expect(table.first).to_contain_text("12,50")
        expect(table.first).to_contain_text(
            ReportMessages.SOURCE_ROW.format(row=TAX_FIRST_DATA_ROW)
        )
        expect(table.nth(1)).to_contain_text(ReportMessages.ANONYMOUS)
        expect(table.nth(1)).to_contain_text("7,05")
