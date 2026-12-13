"""API tests for an import's source evidence (financial reports).

``GET /api/reports/sources/{batch-id}?kind=...`` pages one kind of evidence of a
master or 1.5% tax import that is under review or committed:

* ``tax-source``: each valid tax row with its amount as source text and whether
  the taxpayer and the spouse fields were filled. An anonymous declaration has no
  donor and stays a separate row; tax amounts never enter the bank totals.
* ``tax-evidence``: recorded identifications (role, donor, tax year), filterable
  by ``tax-year``. No app path records them yet, so the tests store them in the
  database for staged rows (the app role may insert them).
* ``historical-observation``: the master's G-X cells with their type and year; a
  persisted observation takes the place of the staged cell.
"""

import uuid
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
    EvidenceKind,
    FieldErrorCode,
    ImportSource,
    ObservationValueType,
    ReportErrorPayload,
    ReportFieldMessage,
    SubjectPresence,
    TaxSubjectRole,
)
from alma_spei_tests.data.sources import (
    TAX_FIRST_DATA_ROW,
    MasterRow,
    TaxRow,
    TaxSubject,
    master_csv,
    tax_csv,
)
from alma_spei_tests.db import DbQueries
from alma_spei_tests.steps import imports_steps, reports_steps
from alma_spei_tests.testbase import BaseApiTest

#: The first (only) data row of a master CSV: row 1 is the header.
MASTER_DATA_ROW = 2
#: The tax rows of ``tax_upload``, from row 4 on: a named taxpayer, an anonymous
#: declaration, a couple; then a row with an unreadable amount (invalid).
TAXPAYER_ROW, ANONYMOUS_ROW, COUPLE_ROW, INVALID_ROW = range(
    TAX_FIRST_DATA_ROW, TAX_FIRST_DATA_ROW + 4
)
PRESENT, ABSENT = SubjectPresence.PRESENT, SubjectPresence.ABSENT
TAXPAYER, SPOUSE = TaxSubjectRole.TAXPAYER, TaxSubjectRole.SPOUSE
EMPTY_PAGE = {"rows": [], "has-more": False}
TAX_SOURCE_KEYS = {"kind", "provenance", "source-amount", "taxpayer-presence", "spouse-presence"}


@pytest.fixture
def tax_upload(api: AlmaSpeiApi, tag: str) -> dict[str, Any]:
    """A staged 1.5% list: a named taxpayer, an anonymous declaration, a couple and an
    invalid row (``*_ROW`` constants)."""
    address = f"ul. Polna 2, 30-002 Kraków {tag}"
    rows = [
        TaxRow("1", TaxSubject("Jan", f"Podatnik {tag}", address), amount="12,50"),
        TaxRow("2", amount="7,05"),
        TaxRow(
            "3",
            TaxSubject("Ewa", f"Małżonka {tag}", address),
            TaxSubject("Adam", f"Małżonek {tag}", address),
            amount="100",
        ),
        TaxRow("4", TaxSubject("Ola", f"Błędna {tag}"), amount="dużo"),
    ]
    return imports_steps.upload_staged(api, f"{tag}.csv", tax_csv(rows), source=ImportSource.TAX)


@pytest.fixture
def master_row(tag: str) -> MasterRow:
    """A master donor whose G-L cells hold five observations (one gap)."""
    return MasterRow(name=f"Jan Historyczny {tag}")


@pytest.fixture
def master_upload(api: AlmaSpeiApi, master_row: MasterRow, tag: str) -> dict[str, Any]:
    return imports_steps.upload_staged(
        api, f"{tag}.csv", master_csv([master_row]), source=ImportSource.MASTER
    )


@allure.feature("Financial reports: source evidence")
class TestTaxSourceRows(BaseApiTest):
    def test_each_valid_tax_row_is_listed_with_its_amount_and_subjects(
        self, api: AlmaSpeiApi, tax_upload: dict[str, Any]
    ):
        # 1. Stage a 1.5% list: a named taxpayer, an anonymous declaration, a couple and a
        #    row whose amount cannot be read
        # 2. Read its tax-source evidence
        # 3. Verification: the three valid rows, in file order, each with its row locator,
        #    its amount as dot-decimal source text and which subjects were filled; the
        #    anonymous declaration has neither, and no row names a donor, currency or period
        batch_id = tax_upload["batch"]["id"]
        response = reports_steps.read_sources(api, batch_id, EvidenceKind.TAX_SOURCE)
        rows = response.json()["rows"]
        with soft_assertions():
            assert_status(response, HTTPStatus.OK, "reading the tax-source evidence")
            assert_that(
                [
                    (
                        r["provenance"],
                        r["source-amount"],
                        r["taxpayer-presence"],
                        r["spouse-presence"],
                    )
                    for r in rows
                ]
            ).described_as("every valid tax row should be listed as it was read").is_equal_to(
                [
                    (locator(batch_id, TAXPAYER_ROW), "12.50", PRESENT, ABSENT),
                    (locator(batch_id, ANONYMOUS_ROW), "7.05", ABSENT, ABSENT),
                    (locator(batch_id, COUPLE_ROW), "100", PRESENT, PRESENT),
                ]
            )
            assert_that({key for r in rows for key in r}).described_as(
                "a tax-source row should name no donor, currency or period"
            ).is_equal_to(TAX_SOURCE_KEYS)
            assert_that(response.json()["has-more"]).described_as(
                "three rows should fit one page"
            ).is_false()

    def test_a_tax_list_adds_nothing_to_the_bank_totals(
        self, api: AlmaSpeiApi, tax_upload: dict[str, Any], report_year: int
    ):
        # 1. Stage a 1.5% list (fixture) in a test with its own report year
        # 2. Read that year's bank report
        # 3. Verification: still empty - tax amounts stay out of the bank totals
        report = reports_steps.year_report(api, report_year)
        assert_that(report["total-payments"]).described_as(
            "a tax list should not create bank payments"
        ).is_equal_to(0)


@allure.feature("Financial reports: source evidence")
class TestTaxEvidence(BaseApiTest):
    def test_recorded_identifications_are_listed_by_row_and_role(
        self,
        api: AlmaSpeiApi,
        db: DbQueries,
        tax_upload: dict[str, Any],
        donor: dict[str, Any],
    ):
        # 1. Stage a 1.5% list; record the taxpayer of row 4 as a donor (2024), and both
        #    subjects of the couple's row 6 without a donor (one with year 2023)
        # 2. Read the tax-evidence of the import
        # 3. Verification: the three identifications ordered by row then role, each with
        #    its donor and year; an unknown donor or year stays null
        batch_id = tax_upload["batch"]["id"]
        record_couple_and_taxpayer(db, batch_id, donor["id"])
        rows = reports_steps.read_sources(api, batch_id, EvidenceKind.TAX_EVIDENCE).json()["rows"]
        assert_that(evidence_of(rows)).described_as(
            "each identification should be listed with its donor and tax year"
        ).is_equal_to(
            [
                (locator(batch_id, TAXPAYER_ROW), TAXPAYER, donor["id"], 2024),
                (locator(batch_id, COUPLE_ROW), SPOUSE, None, None),
                (locator(batch_id, COUPLE_ROW), TAXPAYER, None, 2023),
            ]
        )

    @pytest.mark.parametrize(
        ("tax_year", "expected_years"),
        [
            pytest.param(2024, [2024], id="recorded-year"),
            pytest.param(2023, [2023], id="other-year"),
            pytest.param(2025, [], id="no-match"),
        ],
    )
    def test_the_tax_year_filter_matches_only_a_recorded_year(
        self,
        api: AlmaSpeiApi,
        db: DbQueries,
        tax_upload: dict[str, Any],
        donor: dict[str, Any],
        tax_year: int,
        expected_years: list[int],
    ):
        # 1. Record identifications for 2024, 2023 and one without a year
        # 2. Read the tax-evidence filtered by one tax year
        # 3. Verification: only the identifications recorded for that year; one without a
        #    year never matches
        batch_id = tax_upload["batch"]["id"]
        record_couple_and_taxpayer(db, batch_id, donor["id"])
        rows = reports_steps.read_sources_with(
            api, batch_id, {"kind": EvidenceKind.TAX_EVIDENCE, "tax-year": tax_year}
        ).json()["rows"]
        assert_that([r["tax-year"] for r in rows]).described_as(
            f"only identifications recorded for {tax_year} should match"
        ).is_equal_to(expected_years)


@allure.feature("Financial reports: source evidence")
class TestHistoricalObservations(BaseApiTest):
    def test_the_master_cells_are_listed_with_their_column_type_and_year(
        self, api: AlmaSpeiApi, master_upload: dict[str, Any], master_row: MasterRow
    ):
        # 1. Stage a master CSV of one donor with five filled observation cells
        # 2. Read its historical observations
        # 3. Verification: one row per filled cell, by column, with the source text, its type
        #    and the year of columns G-K (none after K, no month)
        batch_id = master_upload["batch"]["id"]
        rows = reports_steps.read_sources(api, batch_id, EvidenceKind.HISTORICAL).json()["rows"]
        assert_that(observations_of(rows)).described_as(
            "each filled master cell should be listed as written"
        ).is_equal_to(
            [
                (
                    locator(batch_id, MASTER_DATA_ROW),
                    cell["column"],
                    cell["value"],
                    cell["source-type"],
                    cell.get("year"),
                    None,
                )
                for cell in master_row.expected_observations()
            ]
        )

    def test_a_persisted_observation_takes_the_place_of_the_staged_cell(
        self,
        api: AlmaSpeiApi,
        db: DbQueries,
        master_upload: dict[str, Any],
        master_row: MasterRow,
    ):
        # 1. Stage a master CSV; persist a different observation for its column G cell
        #    (number 120, 2021, March)
        # 2. Read its historical observations
        # 3. Verification: column G shows the persisted observation once; the other cells
        #    stay as staged
        batch_id = master_upload["batch"]["id"]
        db.record_observations(
            batch_id,
            [
                {
                    "row_number": MASTER_DATA_ROW,
                    "column_index": 7,
                    "observed_value": "120",
                    "source_value_type": ObservationValueType.NUMBER,
                    "observed_year": 2021,
                    "observed_month": 3,
                }
            ],
        )
        rows = reports_steps.read_sources(api, batch_id, EvidenceKind.HISTORICAL).json()["rows"]
        staged = master_row.expected_observations()
        assert_that(observations_of(rows)).described_as(
            "the persisted observation should replace the staged cell, not repeat it"
        ).is_equal_to(
            [
                (
                    locator(batch_id, MASTER_DATA_ROW),
                    7,
                    "120",
                    ObservationValueType.NUMBER,
                    2021,
                    3,
                ),
                *(
                    (
                        locator(batch_id, MASTER_DATA_ROW),
                        cell["column"],
                        cell["value"],
                        cell["source-type"],
                        cell.get("year"),
                        None,
                    )
                    for cell in staged[1:]
                ),
            ]
        )

    def test_observations_are_paged(self, api: AlmaSpeiApi, master_upload: dict[str, Any]):
        # 1. Stage a master CSV with five observations
        # 2. Read them two at a time: the first page and the page from the fifth
        # 3. Verification: the first page says more follow, the last one does not
        batch_id = master_upload["batch"]["id"]
        first = reports_steps.read_sources(api, batch_id, EvidenceKind.HISTORICAL, limit=2).json()
        last = reports_steps.read_sources(
            api, batch_id, EvidenceKind.HISTORICAL, limit=2, offset=4
        ).json()
        assert_that(
            (len(first["rows"]), first["has-more"], len(last["rows"]), last["has-more"])
        ).described_as("pages should say whether more rows follow").is_equal_to((2, True, 1, False))

    def test_a_cancelled_master_import_has_no_evidence(
        self, api: AlmaSpeiApi, master_upload: dict[str, Any]
    ):
        # 1. Stage a master CSV and cancel the import
        # 2. Read its historical observations
        # 3. Verification: an empty page - only imports under review or committed count
        imports_steps.cancel_import(api, master_upload["batch"])
        response = reports_steps.read_sources(
            api, master_upload["batch"]["id"], EvidenceKind.HISTORICAL
        )
        assert_that(response.json()).described_as(
            "a cancelled import should offer no evidence"
        ).is_equal_to(EMPTY_PAGE)


@allure.feature("Financial reports: source evidence")
class TestEvidenceSelection(BaseApiTest):
    @pytest.mark.parametrize("kind", list(EvidenceKind))
    def test_a_bank_import_has_no_source_evidence(
        self, api: AlmaSpeiApi, staged_batch_id: str, kind: str
    ):
        # 1. Stage a bank statement
        # 2. Read each kind of source evidence of it
        # 3. Verification: an empty page
        response = reports_steps.read_sources(api, staged_batch_id, kind)
        assert_that(response.json()).described_as(
            "a bank import should have no tax or master evidence"
        ).is_equal_to(EMPTY_PAGE)

    def test_an_unknown_import_has_an_empty_page(self, api: AlmaSpeiApi):
        # 1. Read the historical observations of an import id that exists nowhere
        # 2. Verification: 200 with an empty page
        response = reports_steps.read_sources(api, str(uuid.uuid4()), EvidenceKind.HISTORICAL)
        with soft_assertions():
            assert_status(response, HTTPStatus.OK, "reading evidence of an unknown import")
            assert_that(response.json()).described_as("there should be no rows").is_equal_to(
                EMPTY_PAGE
            )

    @pytest.mark.parametrize(
        "batch_id",
        [
            pytest.param("nie-ma-takiego-importu", id="not-a-uuid"),
            pytest.param(str(uuid.uuid4()).upper(), id="upper-case-uuid"),
        ],
    )
    def test_a_malformed_import_id_is_refused(self, api: AlmaSpeiApi, batch_id: str):
        # 1. Read evidence of an import id that is not a canonical UUID
        # 2. Verification: 400 with the Polish message about the import id
        response = reports_steps.read_sources(api, batch_id, EvidenceKind.HISTORICAL)
        assert_error(response, HTTPStatus.BAD_REQUEST, ReportErrorPayload.BAD_IMPORT_ID)

    @pytest.mark.parametrize(
        ("params", "field", "code"),
        [
            pytest.param({}, ["kind"], FieldErrorCode.REQUIRED, id="no-kind"),
            pytest.param({"kind": "payment"}, ["kind"], FieldErrorCode.INVALID, id="payments"),
            pytest.param(
                {"kind": EvidenceKind.TAX_SOURCE, "tax-year": "2024"},
                [],
                FieldErrorCode.INVALID,
                id="tax-year-outside-tax-evidence",
            ),
            pytest.param(
                {"kind": EvidenceKind.TAX_EVIDENCE, "tax-year": "0"},
                ["tax-year"],
                FieldErrorCode.INVALID,
                id="year-zero",
            ),
            pytest.param(
                {"kind": EvidenceKind.HISTORICAL, "limit": "101"},
                ["limit"],
                FieldErrorCode.INVALID,
                id="limit-101",
            ),
        ],
    )
    def test_an_invalid_selection_is_refused(
        self,
        api: AlmaSpeiApi,
        staged_batch_id: str,
        params: dict[str, str],
        field: list[str],
        code: str,
    ):
        # 1. Read evidence of a staged import with a missing, wrong or misplaced parameter
        # 2. Verification: 400 with the report's validation payload naming the parameter
        response = reports_steps.read_sources_with(api, staged_batch_id, params)
        with soft_assertions():
            assert_error_includes(response, HTTPStatus.BAD_REQUEST, ReportErrorPayload.VALIDATION)
            assert_that(response.json().get("errors", [])).described_as(
                "the refusal should name the parameter"
            ).contains({"field": field, "code": code, "message": ReportFieldMessage.GENERIC})

    def test_an_unknown_parameter_is_refused(self, api: AlmaSpeiApi, staged_batch_id: str):
        # 1. Read evidence with a parameter the report does not know
        # 2. Verification: 400 naming an unsupported field
        response = reports_steps.read_sources_with(
            api, staged_batch_id, {"kind": EvidenceKind.TAX_SOURCE, "donor-id": "x"}
        )
        with soft_assertions():
            assert_error_includes(response, HTTPStatus.BAD_REQUEST, ReportErrorPayload.VALIDATION)
            assert_that(response.json().get("errors", [])).described_as(
                "the refusal should name an unsupported field"
            ).contains(
                {
                    "field": [],
                    "code": FieldErrorCode.UNKNOWN_FIELD,
                    "message": ReportFieldMessage.UNKNOWN_FIELD,
                }
            )

    def test_a_staff_account_reads_the_evidence(
        self, staff_api: AlmaSpeiApi, tax_upload: dict[str, Any]
    ):
        # 1. Stage a 1.5% list as the administrator
        # 2. Read its tax-source evidence as a staff account
        # 3. Verification: 200 with the security headers (no-store)
        response = reports_steps.read_sources(
            staff_api, tax_upload["batch"]["id"], EvidenceKind.TAX_SOURCE
        )
        with soft_assertions():
            assert_status(response, HTTPStatus.OK, "a staff account reading the evidence")
            assert_security_headers(response)


# --- file-local helpers ------------------------------------------------------------
def locator(batch_id: str, row_number: int) -> dict[str, object]:
    return {"batch-id": batch_id, "worksheet-index": 1, "row-number": row_number}


def record_couple_and_taxpayer(db: DbQueries, batch_id: str, donor_id: str):
    """Row 4's taxpayer is ``donor_id`` (2024); row 6's spouse has neither donor nor year,
    its taxpayer only the year 2023."""
    db.record_tax_roles(
        batch_id,
        [
            {"row_number": TAXPAYER_ROW, "donor_id": donor_id, "tax_year": 2024},
            {"row_number": COUPLE_ROW, "subject_role": SPOUSE, "tax_year": None},
            {"row_number": COUPLE_ROW, "tax_year": 2023},
        ],
    )


def evidence_of(rows: list[dict[str, Any]]) -> list[tuple[object, ...]]:
    return [(r["provenance"], r["subject-role"], r["donor-id"], r["tax-year"]) for r in rows]


def observations_of(rows: list[dict[str, Any]]) -> list[tuple[object, ...]]:
    return [
        (
            r["provenance"],
            r["column-index"],
            r["value"],
            r["source-value-type"],
            r["year"],
            r["month"],
        )
        for r in rows
    ]
