"""API tests for the bank report download (financial reports: export).

``POST /api/reports/bank/export`` takes ``{format, filters}`` as a JSON body, never in
the query string, and answers with the whole bank report as one attachment,
``zestawienie-wplat.csv`` or ``.xlsx``. The file has a row of Polish headings, then a
"Suma okresu" row per period and currency, then a "Wpłata" row per payment. Amounts
have two decimals, rounded half up from the exact sum, and every XLSX cell is text.
A download is a form submission: it needs the CSRF token and the app's Origin.

Not automated: refusing more than 5000 payments would need 5000 committed rows; the
dev integration tests cover it. Negative amounts, the only cells that could start
with a formula sign, cannot be committed yet (no refund policy).
"""

import datetime as dt
from http import HTTPStatus
from typing import Any

import allure
import pytest
from assertpy import assert_that, soft_assertions

from alma_spei_tests.assertions import (
    assert_error,
    assert_error_includes,
    assert_security_headers,
    assert_status,
)
from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.constants import (
    OTHER_CURRENCY,
    REVIEW_CURRENCY,
    ApiErrorPayload,
    ExportFormat,
    FieldErrorCode,
    Header,
    ReportErrorPayload,
    ReportExport,
    ReportFieldMessage,
    ReportGrain,
)
from alma_spei_tests.data.workbooks import read_workbook
from alma_spei_tests.http import HeaderOverrides
from alma_spei_tests.steps import reports_steps
from alma_spei_tests.testbase import BaseApiTest

Donor = dict[str, Any]
HEADINGS = list(ReportExport.HEADINGS)
FOREIGN_ORIGIN = "https://attacker.invalid"


@allure.feature("Financial reports: download")
class TestCsvDownload(BaseApiTest):
    def test_the_csv_is_an_attachment_named_after_the_report(
        self, api: AlmaSpeiApi, report_year: int
    ):
        # 1. Download a year's bank report as CSV
        # 2. Verification: 200, UTF-8 CSV, an attachment named zestawienie-wplat.csv, and
        #    the security headers (no-store)
        response = reports_steps.request_export(api, reports_steps.year_export(report_year))
        with soft_assertions():
            assert_status(response, HTTPStatus.OK, "downloading the bank report as CSV")
            assert_that(response.headers.get(Header.CONTENT_TYPE)).described_as(
                "the download should be UTF-8 CSV"
            ).is_equal_to(ReportExport.CSV_CONTENT_TYPE)
            assert_that(response.headers.get("content-disposition")).described_as(
                "the download should be an attachment named after the report"
            ).is_equal_to(f'attachment; filename="{ReportExport.FILENAME}.csv"')
            assert_security_headers(response)

    def test_a_year_without_payments_downloads_only_the_headings(
        self, api: AlmaSpeiApi, report_year: int
    ):
        # 1. Download the CSV of a year nobody has payments in
        # 2. Verification: one row, the Polish headings
        response = reports_steps.request_export(api, reports_steps.year_export(report_year))
        assert_that(reports_steps.csv_rows(response.content)).described_as(
            "an empty report should still name its columns"
        ).is_equal_to([HEADINGS])

    def test_the_csv_lists_the_totals_then_every_payment(
        self, api: AlmaSpeiApi, donor: Donor, report_year: int, tag: str
    ):
        # 1. Commit three payments: two in May (PLN, EUR) and one in June (PLN)
        # 2. Read the year's bank report, then download it as CSV
        # 3. Verification: the headings, a period total per month and currency, then one
        #    row per payment in date order, tracing it to its donor, import and row - the
        #    same facts the report shows, with two-decimal amounts
        y = report_year
        reports_steps.commit_payments(
            api,
            tag,
            [(dt.date(y, 5, 2), "10,00"), (dt.date(y, 5, 9), "4,50"), (dt.date(y, 6, 1), "1,25")],
            donor,
            [REVIEW_CURRENCY, OTHER_CURRENCY, REVIEW_CURRENCY],
        )
        payments = reports_steps.year_report(api, y)["payments"]
        response = reports_steps.request_export(api, reports_steps.year_export(y))
        assert_that(reports_steps.csv_rows(response.content)).described_as(
            "the download should hold the totals, then every payment"
        ).is_equal_to(
            [
                HEADINGS,
                total_row(f"{y}-05-01", OTHER_CURRENCY, "4.50", 1),
                total_row(f"{y}-05-01", REVIEW_CURRENCY, "10.00", 1),
                total_row(f"{y}-06-01", REVIEW_CURRENCY, "1.25", 1),
                *(
                    payment_row(p, amount)
                    for p, amount in zip(payments, ["10.00", "4.50", "1.25"], strict=True)
                ),
            ]
        )

    def test_amounts_are_rounded_half_up_to_two_decimals(
        self, api: AlmaSpeiApi, donor: Donor, report_year: int, tag: str
    ):
        # 1. Commit three July payments of 2.0050, 1.0049 and 0.0050 PLN
        # 2. Download the year's CSV
        # 3. Verification: the payments show 2.01, 1.00 and 0.01, and the month total shows
        #    3.01: the exact sum 3.0149 rounded, not the sum of the rounded amounts
        y = report_year
        reports_steps.commit_payments(
            api,
            tag,
            [
                (dt.date(y, 7, 1), "2,0050"),
                (dt.date(y, 7, 2), "1,0049"),
                (dt.date(y, 7, 3), "0,0050"),
            ],
            donor,
        )
        response = reports_steps.request_export(api, reports_steps.year_export(y))
        amounts = [row[4] for row in reports_steps.csv_rows(response.content)[1:]]
        assert_that(amounts).described_as(
            "amounts should be rounded half up, the total from its exact sum"
        ).is_equal_to(["3.01", "2.01", "1.00", "0.01"])

    def test_the_download_follows_the_report_filters(
        self, api: AlmaSpeiApi, donor: Donor, report_year: int, tag: str
    ):
        # 1. Commit a 3.00 and an 8.00 PLN payment in different months
        # 2. Download the year's CSV by year with a minimum amount of 5
        # 3. Verification: only the 8.00 payment, under one year total
        y = report_year
        reports_steps.commit_payments(
            api, tag, [(dt.date(y, 1, 15), "3,00"), (dt.date(y, 9, 15), "8,00")], donor
        )
        payload = reports_steps.year_export(y, grain=ReportGrain.YEAR, **{"minimum-amount": "5"})
        rows = reports_steps.csv_rows(reports_steps.request_export(api, payload).content)
        assert_that([(r[0], r[1], r[2], r[4], r[5]) for r in rows[1:]]).described_as(
            "the download should hold only what the filters select"
        ).is_equal_to(
            [
                (ReportExport.TOTAL_ROW, f"{y}-01-01", "", "8.00", "1"),
                (ReportExport.PAYMENT_ROW, "", f"{y}-09-15", "8.00", ""),
            ]
        )


@allure.feature("Financial reports: download")
class TestXlsxDownload(BaseApiTest):
    def test_the_workbook_holds_the_csv_rows_as_text(
        self, api: AlmaSpeiApi, donor: Donor, report_year: int, tag: str
    ):
        # 1. Commit two payments in the report year
        # 2. Download the year's report as XLSX, then as CSV
        # 3. Verification: an attachment named zestawienie-wplat.xlsx with one sheet
        #    "Zestawienie wpłat" holding the same rows as the CSV, every value stored as
        #    text and no formula
        y = report_year
        reports_steps.commit_payments(
            api, tag, [(dt.date(y, 3, 3), "1234,5678"), (dt.date(y, 3, 4), "0,10")], donor
        )
        xlsx = reports_steps.request_export(
            api, reports_steps.year_export(y, file_format=ExportFormat.XLSX)
        )
        csv = reports_steps.request_export(api, reports_steps.year_export(y))
        workbook = read_workbook(xlsx.content)
        cells = [cell for row in workbook.rows for cell in row]
        with soft_assertions():
            assert_status(xlsx, HTTPStatus.OK, "downloading the bank report as XLSX")
            assert_that(
                (xlsx.headers.get(Header.CONTENT_TYPE), xlsx.headers.get("content-disposition"))
            ).described_as("the download should be an XLSX attachment").is_equal_to(
                (
                    ReportExport.XLSX_CONTENT_TYPE,
                    f'attachment; filename="{ReportExport.FILENAME}.xlsx"',
                )
            )
            assert_that(workbook.sheet_names).described_as(
                "the workbook should have one sheet named after the report"
            ).is_equal_to([ReportExport.SHEET])
            assert_that(workbook.values()).described_as(
                "the workbook should hold the same rows as the CSV"
            ).is_equal_to(reports_steps.csv_rows(csv.content))
            assert_that([c.value for c in cells if c.value and not c.is_text]).described_as(
                "amounts, counts and row numbers should be stored as text"
            ).is_empty()
            assert_that([c.formula for c in cells if c.formula]).described_as(
                "no cell should hold a formula"
            ).is_empty()


#: Bodies the download refuses: (body, field path, code, field message).
INVALID_REQUESTS = [
    pytest.param(
        {"format": "pdf"}, ["format"], FieldErrorCode.INVALID, ReportFieldMessage.FORMAT, id="pdf"
    ),
    pytest.param(
        {"format": None},
        ["format"],
        FieldErrorCode.REQUIRED,
        ReportFieldMessage.FORMAT,
        id="no-format",
    ),
    pytest.param(
        {"period": {"kind": "tax-year", "year": 2024}},
        ["filters", "period", "kind"],
        FieldErrorCode.INVALID,
        ReportFieldMessage.GENERIC,
        id="tax-year-period",
    ),
    pytest.param(
        {"minimum-amount": "1,5"},
        ["filters", "minimum-amount"],
        FieldErrorCode.INVALID,
        ReportFieldMessage.GENERIC,
        id="comma-minimum-amount",
    ),
    pytest.param(
        {"limit": 10},
        [],
        FieldErrorCode.UNKNOWN_FIELD,
        ReportFieldMessage.UNKNOWN_FIELD,
        id="paging-in-filters",
    ),
]


@allure.feature("Financial reports: download")
class TestDownloadRefusals(BaseApiTest):
    @pytest.mark.parametrize(("change", "field", "code", "message"), INVALID_REQUESTS)
    def test_an_invalid_request_is_refused(
        self,
        api: AlmaSpeiApi,
        report_year: int,
        change: dict[str, object],
        field: list[str],
        code: str,
        message: str,
    ):
        # 1. Ask for a download with a wrong, missing or unsupported field
        # 2. Verification: 400 with the report's validation payload naming the field
        response = reports_steps.request_export(
            api, changed(reports_steps.year_export(report_year), change)
        )
        with soft_assertions():
            assert_error_includes(response, HTTPStatus.BAD_REQUEST, ReportErrorPayload.VALIDATION)
            assert_that(response.json().get("errors", [])).described_as(
                "the refusal should name the field"
            ).contains({"field": field, "code": code, "message": message})

    def test_parameters_in_the_query_string_are_refused(self, api: AlmaSpeiApi, report_year: int):
        # 1. Ask for a valid download but also pass the format in the query string
        # 2. Verification: 400 asking to send the parameters in the form
        response = reports_steps.request_export(
            api, reports_steps.year_export(report_year), params={"format": ExportFormat.CSV}
        )
        assert_error(response, HTTPStatus.BAD_REQUEST, ReportErrorPayload.EXPORT_QUERY)

    @pytest.mark.parametrize(
        "headers",
        [
            pytest.param({Header.CSRF_TOKEN: None}, id="no-csrf-header"),
            pytest.param({Header.CSRF_TOKEN: "forged.token.value"}, id="forged-csrf-header"),
            pytest.param({Header.ORIGIN: FOREIGN_ORIGIN}, id="foreign-origin"),
        ],
    )
    def test_a_download_without_the_form_token_is_forbidden(
        self, api: AlmaSpeiApi, report_year: int, headers: HeaderOverrides
    ):
        # 1. Ask for a download with the CSRF token or the Origin missing or wrong
        # 2. Verification: 403 csrf - nothing is downloaded
        response = reports_steps.request_export(
            api, reports_steps.year_export(report_year), headers=headers
        )
        assert_error(response, HTTPStatus.FORBIDDEN, ApiErrorPayload.CSRF)

    def test_a_staff_account_downloads_the_report(self, staff_api: AlmaSpeiApi, report_year: int):
        # 1. Download a year's report as a staff account
        # 2. Verification: 200 with the headings
        response = reports_steps.request_export(staff_api, reports_steps.year_export(report_year))
        with soft_assertions():
            assert_status(response, HTTPStatus.OK, "a staff account downloading the report")
            assert_that(reports_steps.csv_rows(response.content)).described_as(
                "the download should hold the headings"
            ).is_equal_to([HEADINGS])


# --- file-local helpers ------------------------------------------------------------
def total_row(period_start: str, currency: str, amount: str, count: int) -> list[str]:
    return [ReportExport.TOTAL_ROW, period_start, "", currency, amount, str(count), *[""] * 5]


def payment_row(payment: dict[str, Any], amount: str) -> list[str]:
    source = payment["provenance"]
    return [
        ReportExport.PAYMENT_ROW,
        "",
        payment["received-on"],
        payment["currency"],
        amount,
        "",
        payment["payment-id"],
        payment["donor-id"],
        source["batch-id"],
        str(source["worksheet-index"]),
        str(source["row-number"]),
    ]


def changed(payload: dict[str, Any], change: dict[str, object]) -> dict[str, Any]:
    """``payload`` with ``format`` set (or dropped, when None) and other keys set in its
    filters (``period`` replaced whole)."""
    result = {**payload, "filters": dict(payload["filters"])}
    for key, value in change.items():
        if key == "format":
            if value is None:
                del result["format"]
            else:
                result["format"] = value
        else:
            result["filters"][key] = value
    return result
