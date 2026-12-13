"""API tests for the bank report (financial reports: aggregation and its HTTP read).

``GET /api/reports/bank`` sums committed bank payments per receipt month or year
and original currency, with exact decimal amounts, over an inclusive date range;
undone (reversed) payments drop out. A page of the contributing payments traces
each one to its import batch, worksheet and row. Optional filters: a minimum
amount and the current donor status. Tax and historical source amounts are not
part of these totals (see ``test_report_sources.py``).

Every test commits its payments in a year no other payment uses (``report_year``),
so that year's report holds exactly this test's payments.
"""

import datetime as dt
from collections.abc import Sequence
from http import HTTPStatus
from typing import Any

import allure
import pytest
from assertpy import assert_that, soft_assertions

from alma_spei_tests.assertions import (
    assert_error_includes,
    assert_security_headers,
    assert_status,
)
from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.constants import (
    OTHER_CURRENCY,
    REPORT_DEFAULT_LIMIT,
    REVIEW_CURRENCY,
    FieldErrorCode,
    ReportDonorStatus,
    ReportErrorPayload,
    ReportFieldMessage,
    ReportGrain,
)
from alma_spei_tests.data import DonorFactory, new_donor_profile
from alma_spei_tests.steps import donors_steps, execution_steps, reports_steps
from alma_spei_tests.testbase import BaseApiTest

Donor = dict[str, Any]


@allure.feature("Financial reports: bank totals")
class TestBankTotals(BaseApiTest):
    def test_payments_are_summed_per_month_and_currency(
        self, api: AlmaSpeiApi, donor: Donor, report_year: int, tag: str
    ):
        # 1. Commit four payments: three in January (two PLN, one EUR) and one in February
        # 2. Read the year's report by month
        # 3. Verification: one total per month and currency, ordered by month then currency,
        #    with exact sums and counts; four payments in all
        y = report_year
        reports_steps.commit_payments(
            api,
            tag,
            [
                (dt.date(y, 1, 5), "10,00"),
                (dt.date(y, 1, 20), "0,05"),
                (dt.date(y, 1, 31), "7,50"),
                (dt.date(y, 2, 1), "1,25"),
            ],
            donor,
            [REVIEW_CURRENCY, REVIEW_CURRENCY, OTHER_CURRENCY, REVIEW_CURRENCY],
        )
        report = reports_steps.year_report(api, y, ReportGrain.MONTH)
        with soft_assertions():
            assert_that(totals_of(report)).described_as(
                "the totals should be per receipt month and original currency"
            ).is_equal_to(
                [
                    (f"{y}-01-01", OTHER_CURRENCY, "7.5000", 1),
                    (f"{y}-01-01", REVIEW_CURRENCY, "10.0500", 2),
                    (f"{y}-02-01", REVIEW_CURRENCY, "1.2500", 1),
                ]
            )
            assert_that(report["total-payments"]).described_as(
                "every committed payment of the year should count"
            ).is_equal_to(4)

    def test_a_year_grain_sums_the_whole_year(
        self, api: AlmaSpeiApi, donor: Donor, report_year: int, tag: str
    ):
        # 1. Commit PLN payments in January, June and December and one EUR payment
        # 2. Read the year's report by year
        # 3. Verification: one total per currency, starting on 1 January
        y = report_year
        reports_steps.commit_payments(
            api,
            tag,
            [
                (dt.date(y, 1, 1), "1,00"),
                (dt.date(y, 6, 15), "2,00"),
                (dt.date(y, 12, 31), "3,00"),
                (dt.date(y, 7, 1), "4,00"),
            ],
            donor,
            [REVIEW_CURRENCY, REVIEW_CURRENCY, REVIEW_CURRENCY, OTHER_CURRENCY],
        )
        report = reports_steps.year_report(api, y, ReportGrain.YEAR)
        assert_that(totals_of(report)).described_as(
            "a year grain should give one total per currency for the year"
        ).is_equal_to(
            [
                (f"{y}-01-01", OTHER_CURRENCY, "4.0000", 1),
                (f"{y}-01-01", REVIEW_CURRENCY, "6.0000", 3),
            ]
        )

    @pytest.mark.parametrize(
        ("amounts", "total"),
        [
            pytest.param(("0,1", "0,2"), "0.3000", id="tenths"),
            pytest.param(("0,0001", "0,0002", "1,0049"), "1.0052", id="four-decimals"),
            pytest.param(
                ("9999999999999999,9999", "0,0001"), "10000000000000000.0000", id="beyond-floats"
            ),
        ],
    )
    def test_amounts_are_added_exactly(
        self,
        api: AlmaSpeiApi,
        donor: Donor,
        report_year: int,
        tag: str,
        amounts: Sequence[str],
        total: str,
    ):
        # 1. Commit payments whose sum a binary floating point number would get wrong
        # 2. Read the year's report by year
        # 3. Verification: the total is the exact decimal sum, as text
        payments = [(dt.date(report_year, 3, n), amount) for n, amount in enumerate(amounts, 1)]
        reports_steps.commit_payments(api, tag, payments, donor)
        report = reports_steps.year_report(api, report_year, ReportGrain.YEAR)
        assert_that([t["amount"] for t in report["totals"]]).described_as(
            "the total should be the exact decimal sum"
        ).is_equal_to([total])

    def test_the_date_range_is_inclusive(
        self, api: AlmaSpeiApi, donor: Donor, report_year: int, tag: str
    ):
        # 1. Commit payments on the last day of February, 1 and 31 March and 1 April
        # 2. Read the report from 1 to 31 March
        # 3. Verification: both March payments and only them
        y = report_year
        reports_steps.commit_payments(
            api,
            tag,
            [
                (dt.date(y, 2, 28), "1,00"),
                (dt.date(y, 3, 1), "2,00"),
                (dt.date(y, 3, 31), "3,00"),
                (dt.date(y, 4, 1), "4,00"),
            ],
            donor,
        )
        response = reports_steps.read_bank_report(
            api, reports_steps.bank_params(dt.date(y, 3, 1), dt.date(y, 3, 31))
        )
        report = response.json()
        with soft_assertions():
            assert_status(response, HTTPStatus.OK, "reading the March report")
            assert_that([p["received-on"] for p in report["payments"]]).described_as(
                "both ends of the range should be included, nothing outside it"
            ).is_equal_to([f"{y}-03-01", f"{y}-03-31"])
            assert_that(totals_of(report)).described_as("March should total 5.00").is_equal_to(
                [(f"{y}-03-01", REVIEW_CURRENCY, "5.0000", 2)]
            )

    def test_an_undone_import_leaves_the_report(
        self, api: AlmaSpeiApi, donor: Donor, report_year: int, tag: str
    ):
        # 1. Commit two payments and read the year's report
        # 2. Undo the import and read the report again
        # 3. Verification: the payments counted before the undo, and not after it
        payments = [(dt.date(report_year, 5, 1), "20,00"), (dt.date(report_year, 5, 2), "30,00")]
        committed = reports_steps.commit_payments(api, tag, payments, donor)
        before = reports_steps.year_report(api, report_year)
        execution_steps.undo_import(api, committed)
        after = reports_steps.year_report(api, report_year)
        with soft_assertions():
            assert_that(before["total-payments"]).described_as(
                "the committed payments should be reported"
            ).is_equal_to(2)
            assert_that((after["total-payments"], after["totals"], after["payments"])).described_as(
                "reversed payments should leave the report"
            ).is_equal_to((0, [], []))

    def test_each_payment_traces_to_its_import_row(
        self, api: AlmaSpeiApi, donor: Donor, report_year: int, tag: str
    ):
        # 1. Commit a two-line statement in EUR and PLN
        # 2. Read the year's report
        # 3. Verification: each payment, oldest first, has its donor, date, exact amount and
        #    currency, and points at its import, worksheet 1 and its line
        y = report_year
        committed = reports_steps.commit_payments(
            api,
            tag,
            [(dt.date(y, 8, 2), "12,34"), (dt.date(y, 8, 1), "5,6")],
            donor,
            [OTHER_CURRENCY, REVIEW_CURRENCY],
        )
        payments = reports_steps.year_report(api, y)["payments"]
        traced = [
            (
                p["kind"],
                p["donor-id"],
                p["received-on"],
                p["amount"],
                p["currency"],
                p["provenance"],
            )
            for p in payments
        ]
        source = {"batch-id": committed.batch_id, "worksheet-index": 1}
        assert_that(traced).described_as(
            "each payment should trace to the line of the import it came from"
        ).is_equal_to(
            [
                (
                    "payment",
                    donor["id"],
                    f"{y}-08-01",
                    "5.6000",
                    REVIEW_CURRENCY,
                    {**source, "row-number": 2},
                ),
                (
                    "payment",
                    donor["id"],
                    f"{y}-08-02",
                    "12.3400",
                    OTHER_CURRENCY,
                    {**source, "row-number": 1},
                ),
            ]
        )


@allure.feature("Financial reports: bank filters")
class TestBankFilters(BaseApiTest):
    @pytest.mark.parametrize(
        ("minimum", "kept"),
        [
            pytest.param("5", ["5.0000", "5.0100"], id="whole"),
            pytest.param("5.0001", ["5.0100"], id="four-decimals"),
            pytest.param("0", ["4.9900", "5.0000", "5.0100"], id="zero"),
        ],
    )
    def test_the_minimum_amount_keeps_payments_from_the_threshold(
        self,
        api: AlmaSpeiApi,
        donor: Donor,
        report_year: int,
        tag: str,
        minimum: str,
        kept: list[str],
    ):
        # 1. Commit payments of 4.99, 5.00 and 5.01
        # 2. Read the year's report with a minimum amount
        # 3. Verification: the payments and the total count only amounts at or above it
        y = report_year
        reports_steps.commit_payments(
            api,
            tag,
            [(dt.date(y, 9, 1), "4,99"), (dt.date(y, 9, 2), "5,00"), (dt.date(y, 9, 3), "5,01")],
            donor,
        )
        report = reports_steps.year_report(api, y, **{"minimum-amount": minimum})
        with soft_assertions():
            assert_that([p["amount"] for p in report["payments"]]).described_as(
                f"only payments of at least {minimum} should be listed"
            ).is_equal_to(kept)
            assert_that(report["total-payments"]).described_as(
                "the totals should cover the same payments"
            ).is_equal_to(len(kept))

    def test_the_donor_status_filter_follows_the_current_donor_record(
        self,
        api: AlmaSpeiApi,
        donor_factory: DonorFactory,
        report_year: int,
        tag: str,
    ):
        # 1. Commit a payment for each of two donors, then archive the second donor
        # 2. Read the year's report for active, archived and all donors
        # 3. Verification: each status lists its donor's payment; "all" lists both
        y = report_year
        active = donor_factory(new_donor_profile(tag=f"{tag}-a"))
        archived = donor_factory(new_donor_profile(tag=f"{tag}-b"))
        reports_steps.commit_payments(api, f"{tag}-a", [(dt.date(y, 10, 1), "1,00")], active)
        reports_steps.commit_payments(api, f"{tag}-b", [(dt.date(y, 10, 2), "2,00")], archived)
        current = donors_steps.get_donor(api, archived["id"]).json()["donor"]
        assert_status(
            donors_steps.request_archive(api, archived["id"], current["version"]),
            HTTPStatus.OK,
            "archiving the second donor",
        )
        donors_by_status = {
            status: [
                p["donor-id"]
                for p in reports_steps.year_report(api, y, **{"donor-status": status})["payments"]
            ]
            for status in ReportDonorStatus
        }
        assert_that(donors_by_status).described_as(
            "the donor status should select payments by the donor's current record"
        ).is_equal_to(
            {
                ReportDonorStatus.ALL: [active["id"], archived["id"]],
                ReportDonorStatus.ACTIVE: [active["id"]],
                ReportDonorStatus.ARCHIVED: [archived["id"]],
            }
        )

    def test_payments_are_paged_while_the_totals_cover_them_all(
        self, api: AlmaSpeiApi, donor: Donor, report_year: int, tag: str
    ):
        # 1. Commit three payments
        # 2. Read the year's report two payments at a time
        # 3. Verification: the pages hold 2 and 1 payments, in date order, without overlap;
        #    both pages report all three payments in their totals
        y = report_year
        reports_steps.commit_payments(
            api,
            tag,
            [(dt.date(y, 11, 1), "1,00"), (dt.date(y, 11, 2), "2,00"), (dt.date(y, 11, 3), "3,00")],
            donor,
        )
        first = reports_steps.year_report(api, y, limit=2, offset=0)
        second = reports_steps.year_report(api, y, limit=2, offset=2)
        with soft_assertions():
            assert_that(
                [p["received-on"] for p in first["payments"] + second["payments"]]
            ).described_as("the pages should list every payment once, oldest first").is_equal_to(
                [f"{y}-11-01", f"{y}-11-02", f"{y}-11-03"]
            )
            assert_that(
                (first["total-payments"], second["total-payments"], second["totals"])
            ).described_as("each page should total all the payments").is_equal_to(
                (3, 3, first["totals"])
            )

    def test_a_page_holds_25_payments_by_default(
        self, api: AlmaSpeiApi, donor: Donor, report_year: int, tag: str
    ):
        # 1. Commit 26 payments
        # 2. Read the year's report without a page size
        # 3. Verification: 25 payments listed, 26 counted
        payments = [
            (dt.date(report_year, 12, 1) + dt.timedelta(days=n), f"{n + 1},00")
            for n in range(REPORT_DEFAULT_LIMIT + 1)
        ]
        reports_steps.commit_payments(api, tag, payments, donor)
        report = reports_steps.year_report(api, report_year)
        assert_that((len(report["payments"]), report["total-payments"])).described_as(
            "a page should hold the default 25 payments of the 26"
        ).is_equal_to((REPORT_DEFAULT_LIMIT, REPORT_DEFAULT_LIMIT + 1))


#: Invalid bank report queries: (changes to a valid query, error field, code, message).
#: ``None`` removes the parameter.
INVALID_QUERIES = [
    pytest.param(
        {"from": None},
        ["period", "from"],
        FieldErrorCode.INVALID,
        ReportFieldMessage.PERIOD,
        id="no-start",
    ),
    pytest.param(
        {"from": "2026-02-30"},
        ["period", "from"],
        FieldErrorCode.INVALID,
        ReportFieldMessage.PERIOD,
        id="30-february",
    ),
    pytest.param(
        {"to": "2026-13-01"},
        ["period", "to"],
        FieldErrorCode.INVALID,
        ReportFieldMessage.PERIOD,
        id="month-13",
    ),
    pytest.param(
        {"from": "0000-01-01"},
        ["period", "from"],
        FieldErrorCode.INVALID,
        ReportFieldMessage.PERIOD,
        id="year-zero",
    ),
    pytest.param(
        {"from": "01.01.2026"},
        ["period", "from"],
        FieldErrorCode.INVALID,
        ReportFieldMessage.PERIOD,
        id="polish-date",
    ),
    pytest.param(
        {"from": "2026-12-31", "to": "2026-01-01"},
        ["period"],
        FieldErrorCode.INVALID,
        ReportFieldMessage.PERIOD,
        id="reversed-range",
    ),
    pytest.param(
        {"grain": None},
        ["grain"],
        FieldErrorCode.REQUIRED,
        ReportFieldMessage.GENERIC,
        id="no-grain",
    ),
    pytest.param(
        {"grain": "week"},
        ["grain"],
        FieldErrorCode.INVALID,
        ReportFieldMessage.GENERIC,
        id="weekly",
    ),
    pytest.param(
        {"minimum-amount": "10,50"},
        ["minimum-amount"],
        FieldErrorCode.INVALID,
        ReportFieldMessage.MINIMUM_AMOUNT,
        id="decimal-comma",
    ),
    pytest.param(
        {"minimum-amount": "-1"},
        ["minimum-amount"],
        FieldErrorCode.INVALID,
        ReportFieldMessage.MINIMUM_AMOUNT,
        id="negative-minimum",
    ),
    pytest.param(
        {"minimum-amount": "1.23456"},
        ["minimum-amount"],
        FieldErrorCode.INVALID,
        ReportFieldMessage.MINIMUM_AMOUNT,
        id="five-decimals",
    ),
    pytest.param(
        {"minimum-amount": "1e3"},
        ["minimum-amount"],
        FieldErrorCode.INVALID,
        ReportFieldMessage.MINIMUM_AMOUNT,
        id="exponent",
    ),
    pytest.param(
        {"donor-status": "deleted"},
        ["donor-status"],
        FieldErrorCode.INVALID,
        ReportFieldMessage.DONOR_STATUS,
        id="unknown-status",
    ),
    pytest.param(
        {"limit": "0"},
        ["limit"],
        FieldErrorCode.INVALID,
        ReportFieldMessage.GENERIC,
        id="limit-0",
    ),
    pytest.param(
        {"limit": "101"},
        ["limit"],
        FieldErrorCode.INVALID,
        ReportFieldMessage.GENERIC,
        id="limit-101",
    ),
    pytest.param(
        {"limit": "dużo"},
        ["limit"],
        FieldErrorCode.INVALID,
        ReportFieldMessage.GENERIC,
        id="limit-text",
    ),
    pytest.param(
        {"offset": "-1"},
        ["offset"],
        FieldErrorCode.INVALID,
        ReportFieldMessage.GENERIC,
        id="negative-offset",
    ),
    pytest.param(
        {"currency": "PLN"},
        [],
        FieldErrorCode.UNKNOWN_FIELD,
        ReportFieldMessage.UNKNOWN_FIELD,
        id="unknown-parameter",
    ),
    pytest.param(
        {"tax-year": "2024"},
        [],
        FieldErrorCode.UNKNOWN_FIELD,
        ReportFieldMessage.UNKNOWN_FIELD,
        id="tax-year-on-bank",
    ),
]


@allure.feature("Financial reports: bank filters")
class TestBankQueryRefusals(BaseApiTest):
    @pytest.mark.parametrize(("changes", "field", "code", "message"), INVALID_QUERIES)
    def test_an_invalid_query_is_refused_with_a_polish_message(
        self,
        api: AlmaSpeiApi,
        changes: dict[str, str | None],
        field: list[str],
        code: str,
        message: str,
    ):
        # 1. Read the bank report with one parameter missing, wrong or unknown
        # 2. Verification: 400 with the report's validation payload, an error naming the
        #    parameter with its Polish message, and none of the sent values echoed back
        params = {
            **reports_steps.bank_params(dt.date(2026, 1, 1), dt.date(2026, 12, 31)),
            **changes,
        }
        query = {key: value for key, value in params.items() if value is not None}
        response = reports_steps.read_bank_report(api, query)
        errors = response.json().get("errors", [])
        with soft_assertions():
            assert_error_includes(response, HTTPStatus.BAD_REQUEST, ReportErrorPayload.VALIDATION)
            assert_that(errors).described_as(
                "the refusal should name the parameter with its Polish message"
            ).contains({"field": field, "code": code, "message": message})
            for value in changes.values():
                if value:
                    assert_that(response.text).described_as(
                        "a refusal should not echo the value sent"
                    ).does_not_contain(value)


@allure.feature("Financial reports: access")
class TestBankReportAccess(BaseApiTest):
    def test_a_staff_account_reads_the_report(self, staff_api: AlmaSpeiApi, report_year: int):
        # 1. Read a year's bank report as a staff (non-administrator) account
        # 2. Verification: 200 with the security headers (no-store), an empty year
        response = reports_steps.read_bank_report(staff_api, reports_steps.year_params(report_year))
        with soft_assertions():
            assert_status(response, HTTPStatus.OK, "a staff account reading the report")
            assert_security_headers(response)
            assert_that(response.json()).described_as(
                "an unused year should have an empty report"
            ).is_equal_to({"totals": [], "total-payments": 0, "payments": []})


# --- file-local helpers ------------------------------------------------------------
def totals_of(report: dict[str, Any]) -> list[tuple[str, str, str, int]]:
    return [
        (t["period-start"], t["currency"], t["amount"], t["payment-count"])
        for t in report["totals"]
    ]
