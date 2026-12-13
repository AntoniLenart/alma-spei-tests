"""API tests for the mailing-list download and its history (mailing lists: export).

``POST /api/mailings/export`` takes ``{format, filters, preview-token}`` as a JSON
body. The token comes from a preview of the same filters in the same session, is
valid for ten minutes and is bound to the previewed selection: if the envelopes
changed since, the preview must be loaded again. The download holds every
envelope of the selection, across all preview pages, as ``lista-wysylkowa.csv``
or ``.xlsx`` with the columns Adresat, Ulica, Kod pocztowy and Miejscowość. CSV
cells that a spreadsheet would read as a formula start with an apostrophe;
XLSX cells are text. Each download appends an entry to the export history (who,
when, format, envelope count and the year filters, never names or addresses).

Not automated: the 5000-profile selection limit (would need 5000 donors).
"""

import datetime as dt
import time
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
    PREVIEW_TOKEN_SECONDS,
    ApiErrorPayload,
    ExportFormat,
    FieldErrorCode,
    Header,
    MailingErrorPayload,
    MailingExport,
    MailingFieldMessage,
    ReportExport,
)
from alma_spei_tests.data import DonorFactory, ProvisionedAccount, new_donor_profile
from alma_spei_tests.data.workbooks import read_workbook
from alma_spei_tests.http import HeaderOverrides
from alma_spei_tests.steps import mailings_steps, reports_steps
from alma_spei_tests.testbase import BaseApiTest

Donor = dict[str, Any]
HEADINGS = list(MailingExport.HEADINGS)
FOREIGN_ORIGIN = "https://attacker.invalid"
#: A signature of the right shape that no session ever issued.
FORGED_SIGNATURE = "A" * 43
#: Leading characters a spreadsheet would start a formula with.
FORMULA_LEADS = ["=", "+", "-", "@"]


@allure.feature("Mailing lists: download")
class TestMailingDownload(BaseApiTest):
    def test_the_csv_holds_every_envelope_of_the_selection(
        self, api: AlmaSpeiApi, donor_factory: DonorFactory, report_year: int, tag: str
    ):
        # 1. Pay three donors in the report year
        # 2. Preview the list one envelope per page, then download it as CSV with that token
        # 3. Verification: an attachment named lista-wysylkowa.csv (UTF-8, no-store) with the
        #    headings and all three envelopes in list order, not just the previewed page
        donors = paid_donors(api, donor_factory, report_year, tag, count=3)
        filters = {"bank-year": report_year}
        token = mailings_steps.preview(api, {**filters, "limit": 1})["preview-token"]
        response = mailings_steps.request_export(api, mailings_steps.export_payload(filters, token))
        with soft_assertions():
            assert_status(response, HTTPStatus.OK, "downloading the mailing list as CSV")
            assert_that(
                (
                    response.headers.get(Header.CONTENT_TYPE),
                    response.headers.get("content-disposition"),
                )
            ).described_as("the download should be a UTF-8 CSV attachment").is_equal_to(
                (
                    ReportExport.CSV_CONTENT_TYPE,
                    f'attachment; filename="{MailingExport.FILENAME}.csv"',
                )
            )
            assert_security_headers(response)
            assert_that(reports_steps.csv_rows(response.content)).described_as(
                "the file should hold every envelope of the selection"
            ).is_equal_to([HEADINGS, *file_rows(donors)])

    def test_the_xlsx_holds_the_csv_rows_as_text(
        self, api: AlmaSpeiApi, donor_factory: DonorFactory, report_year: int, tag: str
    ):
        # 1. Pay two donors in the report year
        # 2. Download the list as XLSX, then as CSV
        # 3. Verification: an XLSX attachment with one sheet "Lista wysyłkowa" holding the
        #    CSV's rows, every value stored as text and no formula
        paid_donors(api, donor_factory, report_year, tag, count=2)
        filters = {"bank-year": report_year}
        xlsx = mailings_steps.download(api, filters, ExportFormat.XLSX)
        csv = mailings_steps.download(api, filters)
        workbook = read_workbook(xlsx.content)
        cells = [cell for row in workbook.rows for cell in row]
        with soft_assertions():
            assert_that(
                (xlsx.headers.get(Header.CONTENT_TYPE), xlsx.headers.get("content-disposition"))
            ).described_as("the download should be an XLSX attachment").is_equal_to(
                (
                    ReportExport.XLSX_CONTENT_TYPE,
                    f'attachment; filename="{MailingExport.FILENAME}.xlsx"',
                )
            )
            assert_that(workbook.sheet_names).described_as(
                "the workbook should have one sheet named after the list"
            ).is_equal_to([MailingExport.SHEET])
            assert_that(workbook.values()).described_as(
                "the workbook should hold the same rows as the CSV"
            ).is_equal_to(reports_steps.csv_rows(csv.content))
            assert_that([c.value for c in cells if c.value and not c.is_text]).described_as(
                "every value should be stored as text"
            ).is_empty()

    @pytest.mark.parametrize("lead", FORMULA_LEADS)
    def test_a_name_that_looks_like_a_formula_stays_text(
        self, api: AlmaSpeiApi, donor_factory: DonorFactory, report_year: int, tag: str, lead: str
    ):
        # 1. Create a donor whose name starts with a formula character and pay it
        # 2. Download the list as CSV and as XLSX
        # 3. Verification: the CSV cell starts with an apostrophe before the name; the XLSX
        #    cell holds the name exactly, as text, with no formula
        name = f"{lead}SUMA(A1:A9) {tag}"
        donor = donor_factory(new_donor_profile(tag=tag).with_changes(name=name))
        reports_steps.commit_donor_payments(
            api, tag, [(donor, dt.date(report_year, 4, 1), "10,00")]
        )
        filters = {"bank-year": report_year}
        csv_rows = reports_steps.csv_rows(mailings_steps.download(api, filters).content)
        xlsx = read_workbook(mailings_steps.download(api, filters, ExportFormat.XLSX).content)
        cell = xlsx.rows[1][0]
        with soft_assertions():
            assert_that(csv_rows[1][0]).described_as(
                "the CSV should neutralise a formula-like name"
            ).is_equal_to(f"'{name}")
            assert_that((cell.value, cell.is_text, cell.formula)).described_as(
                "the XLSX should keep the name as plain text"
            ).is_equal_to((name, True, None))


@allure.feature("Mailing lists: export history")
class TestExportHistory(BaseApiTest):
    def test_a_download_is_recorded_with_its_author_and_criteria(
        self,
        api: AlmaSpeiApi,
        staff_api: AlmaSpeiApi,
        staff: ProvisionedAccount,
        donor_factory: DonorFactory,
        report_year: int,
        tag: str,
    ):
        # 1. Pay two donors in the report year; read the history total
        # 2. Download that year's list as XLSX as a staff account, then read the history
        # 3. Verification: one more entry, newest first, naming the staff account, the
        #    format, two envelopes and the bank year - no names or addresses
        paid_donors(api, donor_factory, report_year, tag, count=2)
        before = mailings_steps.history(api)["total"]
        mailings_steps.download(staff_api, {"bank-year": report_year}, ExportFormat.XLSX)
        after = mailings_steps.history(api)
        entry = after["exports"][0]
        with soft_assertions():
            assert_that(after["total"]).described_as(
                "the download should add one history entry"
            ).is_equal_to(before + 1)
            assert_that(
                {key: entry[key] for key in ("created-by", "creator-name", "format", "row-count")}
            ).described_as("the entry should say who exported what").is_equal_to(
                {
                    "created-by": staff.id,
                    "creator-name": staff.display_name,
                    "format": ExportFormat.XLSX,
                    "row-count": 2,
                }
            )
            assert_that((entry["filter-schema-version"], entry["filters"])).described_as(
                "the entry should keep only the versioned year filters"
            ).is_equal_to((MailingExport.FILTER_SCHEMA_VERSION, {"bank-year": report_year}))
            assert_that(dt.datetime.fromisoformat(entry["created-at"]).tzinfo).described_as(
                "the generation time should be an instant with a time zone"
            ).is_not_none()

    def test_the_history_is_paged(self, api: AlmaSpeiApi):
        # 1. Read the export history one entry at a time
        # 2. Verification: at most one entry, with the page echoed
        body = mailings_steps.history(api, limit=1, offset=0)
        assert_that((len(body["exports"]) <= 1, body["limit"], body["offset"])).described_as(
            "the history should honour the page size"
        ).is_equal_to((True, 1, 0))

    @pytest.mark.parametrize(
        ("query", "field", "code"),
        [
            pytest.param({"limit": "0"}, ["limit"], FieldErrorCode.INVALID, id="limit-0"),
            pytest.param({"offset": "x"}, ["offset"], FieldErrorCode.INVALID, id="offset-text"),
            pytest.param({"bank-year": "2024"}, [], FieldErrorCode.UNKNOWN_FIELD, id="year-filter"),
        ],
    )
    def test_an_invalid_history_query_is_refused(
        self, api: AlmaSpeiApi, query: dict[str, str], field: list[str], code: str
    ):
        # 1. Read the history with a wrong or unsupported parameter
        # 2. Verification: 400 with the mailing validation payload naming the parameter
        response = mailings_steps.request_history(api, query)
        with soft_assertions():
            assert_error_includes(response, HTTPStatus.BAD_REQUEST, MailingErrorPayload.VALIDATION)
            assert_that(
                [(e["field"], e["code"]) for e in response.json().get("errors", [])]
            ).described_as("the refusal should name the parameter").contains((field, code))


@allure.feature("Mailing lists: download")
class TestStalePreview(BaseApiTest):
    def test_a_changed_selection_needs_a_new_preview(
        self, api: AlmaSpeiApi, donor_factory: DonorFactory, report_year: int, tag: str
    ):
        # 1. Pay a donor in the report year and preview that year
        # 2. Pay another donor in the same year, then download with the earlier token
        # 3. Verification: 409 "the list changed", and nothing is added to the history
        paid_donors(api, donor_factory, report_year, tag, count=1)
        filters = {"bank-year": report_year}
        token = mailings_steps.preview(api, filters)["preview-token"]
        paid_donors(api, donor_factory, report_year, f"{tag}-late", count=1)
        before = mailings_steps.history(api)["total"]
        response = mailings_steps.request_export(api, mailings_steps.export_payload(filters, token))
        with soft_assertions():
            assert_error(response, HTTPStatus.CONFLICT, MailingErrorPayload.SELECTION_CHANGED)
            assert_that(mailings_steps.history(api)["total"]).described_as(
                "a refused download should not be recorded"
            ).is_equal_to(before)

    def test_other_filters_than_the_previewed_ones_are_refused(
        self, api: AlmaSpeiApi, report_year: int
    ):
        # 1. Preview a bank year
        # 2. Download with that token but with a tax year added to the filters
        # 3. Verification: 409 "the list changed"
        token = mailings_steps.preview(api, {"bank-year": report_year})["preview-token"]
        payload = mailings_steps.export_payload(
            {"bank-year": report_year, "tax-year": report_year}, token
        )
        response = mailings_steps.request_export(api, payload)
        assert_error(response, HTTPStatus.CONFLICT, MailingErrorPayload.SELECTION_CHANGED)

    def test_a_token_from_another_session_is_refused(
        self, api: AlmaSpeiApi, staff_api: AlmaSpeiApi, report_year: int
    ):
        # 1. Preview a bank year as the administrator
        # 2. Download with that token as a staff account
        # 3. Verification: 409 "the list changed" - a token is bound to its session
        filters = {"bank-year": report_year}
        token = mailings_steps.preview(api, filters)["preview-token"]
        response = mailings_steps.request_export(
            staff_api, mailings_steps.export_payload(filters, token)
        )
        assert_error(response, HTTPStatus.CONFLICT, MailingErrorPayload.SELECTION_CHANGED)

    @pytest.mark.parametrize(
        "expires_in",
        [
            pytest.param(None, id="long-expired"),
            pytest.param(-60, id="expired-a-minute-ago"),
            pytest.param(PREVIEW_TOKEN_SECONDS + 3600, id="beyond-ten-minutes"),
        ],
    )
    def test_a_token_outside_its_ten_minutes_is_refused(
        self, api: AlmaSpeiApi, report_year: int, expires_in: int | None
    ):
        # 1. Download with a token whose expiry is in the past or further ahead than a
        #    preview ever issues
        # 2. Verification: 409 "the preview expired"
        expiry = 1 if expires_in is None else int(time.time()) + expires_in
        payload = mailings_steps.export_payload(
            {"bank-year": report_year}, f"{expiry}.{FORGED_SIGNATURE}"
        )
        response = mailings_steps.request_export(api, payload)
        assert_error(response, HTTPStatus.CONFLICT, MailingErrorPayload.PREVIEW_EXPIRED)

    def test_a_forged_signature_is_refused(self, api: AlmaSpeiApi, report_year: int):
        # 1. Download with a current expiry but a signature no session issued
        # 2. Verification: 409 "the list changed"
        payload = mailings_steps.export_payload(
            {"bank-year": report_year}, f"{int(time.time()) + 60}.{FORGED_SIGNATURE}"
        )
        response = mailings_steps.request_export(api, payload)
        assert_error(response, HTTPStatus.CONFLICT, MailingErrorPayload.SELECTION_CHANGED)


#: Bodies the download refuses: (changes to a valid body, error field, code, message);
#: ``None`` drops the key.
INVALID_REQUESTS = [
    pytest.param(
        {"format": "pdf"}, ["format"], FieldErrorCode.INVALID, MailingFieldMessage.FORMAT, id="pdf"
    ),
    pytest.param(
        {"preview-token": None},
        ["preview-token"],
        FieldErrorCode.REQUIRED,
        MailingFieldMessage.PREVIEW_TOKEN,
        id="no-token",
    ),
    pytest.param(
        {"preview-token": "podgląd"},
        ["preview-token"],
        FieldErrorCode.INVALID,
        MailingFieldMessage.PREVIEW_TOKEN,
        id="malformed-token",
    ),
    pytest.param(
        {"filters": {"bank-year": 0}},
        ["filters", "bank-year"],
        FieldErrorCode.INVALID,
        MailingFieldMessage.GENERIC,
        id="year-0",
    ),
    pytest.param(
        {"filters": {"donor-status": "active"}},
        [],
        FieldErrorCode.UNKNOWN_FIELD,
        MailingFieldMessage.UNKNOWN_FIELD,
        id="unknown-filter",
    ),
]


@allure.feature("Mailing lists: download")
class TestDownloadRefusals(BaseApiTest):
    @pytest.mark.parametrize(("changes", "field", "code", "message"), INVALID_REQUESTS)
    def test_an_invalid_request_is_refused(
        self,
        api: AlmaSpeiApi,
        report_year: int,
        changes: dict[str, object],
        field: list[str],
        code: str,
        message: str,
    ):
        # 1. Preview a bank year, then download with one field wrong, missing or unknown
        # 2. Verification: 400 with the mailing validation payload naming the field
        filters = {"bank-year": report_year}
        token = mailings_steps.preview(api, filters)["preview-token"]
        body = {**mailings_steps.export_payload(filters, token), **changes}
        payload = {key: value for key, value in body.items() if value is not None}
        response = mailings_steps.request_export(api, payload)
        with soft_assertions():
            assert_error_includes(response, HTTPStatus.BAD_REQUEST, MailingErrorPayload.VALIDATION)
            assert_that(response.json().get("errors", [])).described_as(
                "the refusal should name the field"
            ).contains({"field": field, "code": code, "message": message})

    def test_parameters_in_the_query_string_are_refused(self, api: AlmaSpeiApi, report_year: int):
        # 1. Download a previewed list but also pass the format in the query string
        # 2. Verification: 400 asking to send the parameters in the form
        filters = {"bank-year": report_year}
        token = mailings_steps.preview(api, filters)["preview-token"]
        response = mailings_steps.request_export(
            api, mailings_steps.export_payload(filters, token), params={"format": "csv"}
        )
        assert_error(response, HTTPStatus.BAD_REQUEST, MailingErrorPayload.EXPORT_QUERY)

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
        # 1. Download a previewed list with the CSRF token or the Origin missing or wrong
        # 2. Verification: 403 csrf
        filters = {"bank-year": report_year}
        token = mailings_steps.preview(api, filters)["preview-token"]
        response = mailings_steps.request_export(
            api, mailings_steps.export_payload(filters, token), headers=headers
        )
        assert_error(response, HTTPStatus.FORBIDDEN, ApiErrorPayload.CSRF)


# --- file-local helpers ------------------------------------------------------------
def paid_donors(
    api: AlmaSpeiApi, donor_factory: DonorFactory, year: int, tag: str, *, count: int
) -> list[Donor]:
    """``count`` new donors, each paid once in April of ``year``."""
    donors = [donor_factory(new_donor_profile(tag=f"{tag}-{n}")) for n in range(1, count + 1)]
    reports_steps.commit_donor_payments(
        api, tag, [(donor, dt.date(year, 4, n), "10,00") for n, donor in enumerate(donors, 1)]
    )
    return donors


def file_rows(donors: list[Donor]) -> list[list[str]]:
    """The donors' file rows (recipient, street, postal code, city), in list order."""
    envelopes = mailings_steps.in_list_order([mailings_steps.donor_envelope(d) for d in donors])
    return [list(envelope[1:]) for envelope in envelopes]
