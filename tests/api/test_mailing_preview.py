"""API tests for the mailing-list preview (mailing lists: recipient selection).

``GET /api/mailings/preview`` lists one envelope per active donor with a complete
address (street, postal code and city), optionally only donors with a committed
bank payment received in ``bank-year`` and/or a tax identification recorded for
``tax-year``. A correspondence group gets one envelope with its header at the
primary member's address, when that address is complete and at least one of its
matching members has a complete address; otherwise the group is left out and
counted. Donors at the same address who are not grouped keep separate envelopes.

The preview covers every active donor, so each test selects by a bank year no
other payment uses (``report_year``), and that year's list holds exactly the
donors this test paid in it.
"""

import datetime as dt
import re
from http import HTTPStatus
from typing import Any

import allure
import pytest
from assertpy import assert_that, soft_assertions

from alma_spei_tests.assertions import assert_error_includes, assert_security_headers, assert_status
from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.constants import (
    MAILING_DEFAULT_LIMIT,
    PREVIEW_TOKEN_PATTERN,
    FieldErrorCode,
    ImportSource,
    MailingErrorPayload,
    MailingFieldMessage,
)
from alma_spei_tests.data import DonorFactory, new_donor_profile, new_household
from alma_spei_tests.data.sources import TAX_FIRST_DATA_ROW, TaxRow, TaxSubject, tax_csv
from alma_spei_tests.db import DbQueries
from alma_spei_tests.steps import (
    correspondence_steps,
    donors_steps,
    execution_steps,
    imports_steps,
    mailings_steps,
    reports_steps,
)
from alma_spei_tests.testbase import BaseApiTest

Donor = dict[str, Any]
EMPTY_COUNTS = {"row-count": 0, "skipped-incomplete-profiles": 0, "skipped-incomplete-groups": 0}


@allure.feature("Mailing lists: recipients")
class TestRecipientSelection(BaseApiTest):
    def test_a_bank_year_lists_the_donors_paid_that_year(
        self, api: AlmaSpeiApi, donor_factory: DonorFactory, report_year: int, tag: str
    ):
        # 1. Create two donors and commit a payment for each in the report year
        # 2. Preview the mailing list for that bank year
        # 3. Verification: one envelope per donor with its name and address, in list order;
        #    nothing skipped; the filters echoed; the first page of 25 with a preview token
        first, second = donors_with_payments(api, donor_factory, report_year, tag, count=2)
        body = mailings_steps.preview(api, {"bank-year": report_year})
        with soft_assertions():
            assert_that(mailings_steps.envelopes(body)).described_as(
                "each donor paid that year should get an envelope"
            ).is_equal_to(
                mailings_steps.in_list_order(
                    [mailings_steps.donor_envelope(first), mailings_steps.donor_envelope(second)]
                )
            )
            assert_that(counts_of(body)).described_as(
                "two envelopes should be counted and nothing skipped"
            ).is_equal_to({**EMPTY_COUNTS, "row-count": 2})
            assert_that((body["filters"], body["offset"], body["limit"])).described_as(
                "the preview should echo its filters and page"
            ).is_equal_to(({"bank-year": report_year}, 0, MAILING_DEFAULT_LIMIT))
            assert_that(re.fullmatch(PREVIEW_TOKEN_PATTERN, body["preview-token"])).described_as(
                "the preview should carry a download token"
            ).is_not_none()

    def test_a_donor_without_a_full_address_is_skipped_and_counted(
        self, api: AlmaSpeiApi, donor_factory: DonorFactory, report_year: int, tag: str
    ):
        # 1. Create a donor without a street and pay it in the report year
        # 2. Preview the list for that bank year
        # 3. Verification: no envelope, one skipped incomplete profile
        donor = donor_factory(new_donor_profile(tag=tag).with_changes(street=None))
        pay(api, tag, report_year, [donor])
        body = mailings_steps.preview(api, {"bank-year": report_year})
        assert_that((mailings_steps.envelopes(body), counts_of(body))).described_as(
            "an incomplete address should be skipped, not addressed"
        ).is_equal_to(([], {**EMPTY_COUNTS, "skipped-incomplete-profiles": 1}))

    def test_an_archived_donor_gets_no_envelope(
        self, api: AlmaSpeiApi, donor_factory: DonorFactory, report_year: int, tag: str
    ):
        # 1. Pay two donors in the report year, then archive the second one
        # 2. Preview the list for that bank year
        # 3. Verification: only the active donor's envelope; the archived one is not counted
        active, archived = donors_with_payments(api, donor_factory, report_year, tag, count=2)
        archive(api, archived)
        body = mailings_steps.preview(api, {"bank-year": report_year})
        assert_that((mailings_steps.envelopes(body), counts_of(body))).described_as(
            "archived donors should leave the mailing list"
        ).is_equal_to(([mailings_steps.donor_envelope(active)], {**EMPTY_COUNTS, "row-count": 1}))

    def test_an_undone_payment_no_longer_selects_its_donor(
        self, api: AlmaSpeiApi, donor_factory: DonorFactory, report_year: int, tag: str
    ):
        # 1. Pay a donor in the report year, then undo that import
        # 2. Preview the list for that bank year
        # 3. Verification: an empty list - only committed, unreversed payments count
        donor = donor_factory(new_donor_profile(tag=tag))
        committed = pay(api, tag, report_year, [donor])
        execution_steps.undo_import(api, committed)
        body = mailings_steps.preview(api, {"bank-year": report_year})
        assert_that((body["rows"], counts_of(body))).described_as(
            "a reversed payment should not select its donor"
        ).is_equal_to(([], EMPTY_COUNTS))

    def test_a_payment_in_another_year_does_not_select_the_donor(
        self, api: AlmaSpeiApi, donor_factory: DonorFactory, report_year: int, tag: str
    ):
        # 1. Pay a donor on 31 December of the report year
        # 2. Preview the list for the following bank year
        # 3. Verification: the donor is not on it (the year runs 1 January - 31 December)
        donor = donor_factory(new_donor_profile(tag=tag))
        reports_steps.commit_donor_payments(
            api, tag, [(donor, dt.date(report_year, 12, 31), "10,00")]
        )
        body = mailings_steps.preview(api, {"bank-year": report_year + 1})
        assert_that(mailings_steps.envelopes(body)).described_as(
            "a payment of another year should not select the donor"
        ).does_not_contain(mailings_steps.donor_envelope(donor))

    def test_donors_sharing_an_address_keep_separate_envelopes(
        self, api: AlmaSpeiApi, donor_factory: DonorFactory, report_year: int, tag: str
    ):
        # 1. Create two ungrouped donors at the same address and pay both
        # 2. Preview the list for that bank year
        # 3. Verification: two envelopes to the same address
        household = [donor_factory(profile) for profile in new_household(tag, 2)]
        pay(api, tag, report_year, household)
        body = mailings_steps.preview(api, {"bank-year": report_year})
        assert_that(mailings_steps.envelopes(body)).described_as(
            "independent donors at one address should get an envelope each"
        ).is_equal_to(
            mailings_steps.in_list_order([mailings_steps.donor_envelope(d) for d in household])
        )


@allure.feature("Mailing lists: correspondence groups")
class TestGroupEnvelopes(BaseApiTest):
    def test_a_group_gets_one_envelope_at_its_primary_address(
        self, api: AlmaSpeiApi, donor_factory: DonorFactory, report_year: int, tag: str
    ):
        # 1. Group three donors under a header with the first as primary; pay the second
        #    and the third (not the primary) in the report year
        # 2. Preview the list for that bank year
        # 3. Verification: one group envelope with the header at the primary's address,
        #    and no separate envelopes for the members
        primary, *paid = (donor_factory(new_donor_profile(tag=f"{tag}-{n}")) for n in range(3))
        header = f"Rodzina Grupowa {tag}"
        correspondence_steps.create_group(api, header, primary, [primary, *paid])
        pay(api, tag, report_year, paid)
        body = mailings_steps.preview(api, {"bank-year": report_year})
        assert_that((mailings_steps.envelopes(body), counts_of(body))).described_as(
            "a group should get one envelope, at the primary member's address"
        ).is_equal_to(
            (
                [mailings_steps.group_envelope(header, primary)],
                {**EMPTY_COUNTS, "row-count": 1},
            )
        )

    def test_a_group_with_an_incomplete_primary_address_is_left_out(
        self, api: AlmaSpeiApi, donor_factory: DonorFactory, report_year: int, tag: str
    ):
        # 1. Group a primary without a street and a complete member; pay the member
        # 2. Preview the list for that bank year
        # 3. Verification: no envelope at all; one skipped group, no skipped profile
        primary = donor_factory(new_donor_profile(tag=f"{tag}-p").with_changes(street=None))
        member = donor_factory(new_donor_profile(tag=f"{tag}-m"))
        correspondence_steps.create_group(
            api, f"Rodzina Niepełna {tag}", primary, [primary, member]
        )
        pay(api, tag, report_year, [member])
        body = mailings_steps.preview(api, {"bank-year": report_year})
        assert_that((mailings_steps.envelopes(body), counts_of(body))).described_as(
            "a group without a deliverable address should be left out as a unit"
        ).is_equal_to(([], {**EMPTY_COUNTS, "skipped-incomplete-groups": 1}))

    def test_a_group_whose_selected_members_lack_an_address_is_left_out(
        self, api: AlmaSpeiApi, donor_factory: DonorFactory, report_year: int, tag: str
    ):
        # 1. Group a complete primary and a member without a street; pay only the member
        # 2. Preview the list for that bank year
        # 3. Verification: no envelope; the group and the member's profile are both counted
        #    as skipped
        primary = donor_factory(new_donor_profile(tag=f"{tag}-p"))
        member = donor_factory(new_donor_profile(tag=f"{tag}-m").with_changes(street=None))
        correspondence_steps.create_group(
            api, f"Rodzina Bez Ulicy {tag}", primary, [primary, member]
        )
        pay(api, tag, report_year, [member])
        body = mailings_steps.preview(api, {"bank-year": report_year})
        assert_that((mailings_steps.envelopes(body), counts_of(body))).described_as(
            "a group qualifies only through a selected member with a full address"
        ).is_equal_to(
            ([], {**EMPTY_COUNTS, "skipped-incomplete-profiles": 1, "skipped-incomplete-groups": 1})
        )


@allure.feature("Mailing lists: recipients")
class TestTaxYearSelection(BaseApiTest):
    def test_the_tax_year_selects_donors_identified_for_it(
        self,
        api: AlmaSpeiApi,
        db: DbQueries,
        donor_factory: DonorFactory,
        report_year: int,
        tag: str,
    ):
        # 1. Pay donors A and B in the report year; record tax identifications for that
        #    year (as a tax year) of A and C, plus one without a donor
        # 2. Preview by tax year, and by both years
        # 3. Verification: the tax year selects A and C; both years only A, who has both;
        #    the anonymous identification adds no envelope
        a, b, c = (donor_factory(new_donor_profile(tag=f"{tag}-{n}")) for n in "abc")
        pay(api, tag, report_year, [a, b])
        record_identifications(api, db, tag, report_year, [a, c, None])
        by_tax = mailings_steps.preview(api, {"tax-year": report_year})
        by_both = mailings_steps.preview(api, {"bank-year": report_year, "tax-year": report_year})
        with soft_assertions():
            assert_that(mailings_steps.envelopes(by_tax)).described_as(
                "the tax year should select the donors identified for it"
            ).is_equal_to(
                mailings_steps.in_list_order(
                    [mailings_steps.donor_envelope(a), mailings_steps.donor_envelope(c)]
                )
            )
            assert_that(mailings_steps.envelopes(by_both)).described_as(
                "both years should select only donors with both"
            ).is_equal_to([mailings_steps.donor_envelope(a)])


@allure.feature("Mailing lists: recipients")
class TestPreviewPaging(BaseApiTest):
    def test_the_preview_is_paged_while_the_counts_cover_the_whole_list(
        self, api: AlmaSpeiApi, donor_factory: DonorFactory, report_year: int, tag: str
    ):
        # 1. Pay three donors in the report year
        # 2. Preview two envelopes at a time: the first page, the second, and one past the end
        # 3. Verification: the pages hold 2, 1 and 0 envelopes of the full list, each page
        #    counting all three
        donors_with_payments(api, donor_factory, report_year, tag, count=3)
        filters = {"bank-year": report_year}
        whole = mailings_steps.envelopes(mailings_steps.preview(api, filters))
        pages = [
            mailings_steps.preview(api, {**filters, "limit": 2, "offset": offset})
            for offset in (0, 2, 4)
        ]
        with soft_assertions():
            assert_that([mailings_steps.envelopes(page) for page in pages]).described_as(
                "the pages should split the list without overlap"
            ).is_equal_to([whole[:2], whole[2:], []])
            assert_that([page["row-count"] for page in pages]).described_as(
                "each page should count the whole list"
            ).is_equal_to([3, 3, 3])


#: Invalid preview queries: (query, error field, code, field message).
INVALID_QUERIES = [
    pytest.param(
        {"bank-year": "0"},
        ["bank-year"],
        FieldErrorCode.INVALID,
        MailingFieldMessage.BANK_YEAR,
        id="bank-year-0",
    ),
    pytest.param(
        {"bank-year": "10000"},
        ["bank-year"],
        FieldErrorCode.INVALID,
        MailingFieldMessage.BANK_YEAR,
        id="bank-year-10000",
    ),
    pytest.param(
        {"bank-year": "dwa tysiące"},
        ["bank-year"],
        FieldErrorCode.INVALID,
        MailingFieldMessage.BANK_YEAR,
        id="bank-year-words",
    ),
    pytest.param(
        {"tax-year": "-2024"},
        ["tax-year"],
        FieldErrorCode.INVALID,
        MailingFieldMessage.TAX_YEAR,
        id="negative-tax-year",
    ),
    pytest.param(
        {"limit": "101"},
        ["limit"],
        FieldErrorCode.INVALID,
        MailingFieldMessage.GENERIC,
        id="limit-101",
    ),
    pytest.param(
        {"limit": "0"}, ["limit"], FieldErrorCode.INVALID, MailingFieldMessage.GENERIC, id="limit-0"
    ),
    pytest.param(
        {"offset": "-1"},
        ["offset"],
        FieldErrorCode.INVALID,
        MailingFieldMessage.GENERIC,
        id="negative-offset",
    ),
    pytest.param(
        {"donor-status": "active"},
        [],
        FieldErrorCode.UNKNOWN_FIELD,
        MailingFieldMessage.UNKNOWN_FIELD,
        id="unknown-parameter",
    ),
]


@allure.feature("Mailing lists: recipients")
class TestPreviewRefusals(BaseApiTest):
    @pytest.mark.parametrize(("query", "field", "code", "message"), INVALID_QUERIES)
    def test_an_invalid_query_is_refused_with_a_polish_message(
        self,
        api: AlmaSpeiApi,
        query: dict[str, str],
        field: list[str],
        code: str,
        message: str,
    ):
        # 1. Preview the mailing list with a wrong or unknown parameter
        # 2. Verification: 400 with the mailing validation payload naming the parameter
        response = mailings_steps.request_preview(api, query)
        with soft_assertions():
            assert_error_includes(response, HTTPStatus.BAD_REQUEST, MailingErrorPayload.VALIDATION)
            assert_that(response.json().get("errors", [])).described_as(
                "the refusal should name the parameter with its Polish message"
            ).contains({"field": field, "code": code, "message": message})

    def test_a_staff_account_previews_the_list(self, staff_api: AlmaSpeiApi, report_year: int):
        # 1. Preview an unused bank year as a staff (non-administrator) account
        # 2. Verification: 200 with the security headers (no-store) and an empty list
        response = mailings_steps.request_preview(staff_api, {"bank-year": report_year})
        with soft_assertions():
            assert_status(response, HTTPStatus.OK, "a staff account previewing the mailing list")
            assert_security_headers(response)
            assert_that(counts_of(response.json())).described_as(
                "an unused year should have no envelopes"
            ).is_equal_to(EMPTY_COUNTS)


# --- file-local helpers ------------------------------------------------------------
def counts_of(body: dict[str, Any]) -> dict[str, int]:
    return {key: body[key] for key in EMPTY_COUNTS}


def pay(
    api: AlmaSpeiApi, tag: str, year: int, donors: list[Donor]
) -> execution_steps.CommittedImport:
    """One committed payment per donor, on consecutive days of March of ``year``."""
    return reports_steps.commit_donor_payments(
        api, tag, [(donor, dt.date(year, 3, n), "10,00") for n, donor in enumerate(donors, 1)]
    )


def donors_with_payments(
    api: AlmaSpeiApi, donor_factory: DonorFactory, year: int, tag: str, *, count: int
) -> list[Donor]:
    donors = [donor_factory(new_donor_profile(tag=f"{tag}-{n}")) for n in range(1, count + 1)]
    pay(api, tag, year, donors)
    return [donors_steps.get_donor(api, d["id"]).json()["donor"] for d in donors]


def archive(api: AlmaSpeiApi, donor: Donor):
    current = donors_steps.get_donor(api, donor["id"]).json()["donor"]
    assert_status(
        donors_steps.request_archive(api, donor["id"], current["version"]),
        HTTPStatus.OK,
        "archiving a donor",
    )


def record_identifications(
    api: AlmaSpeiApi, db: DbQueries, tag: str, tax_year: int, donors: list[Donor | None]
):
    """Stage a 1.5% list with one row per entry and record each row's taxpayer as that
    donor (None: no donor) for ``tax_year``."""
    rows = [
        TaxRow(str(n), TaxSubject("Jan", f"Podatnik {tag} {n}", "ul. Polna 2, 30-002 Kraków"))
        for n in range(1, len(donors) + 1)
    ]
    batch = imports_steps.upload_staged(
        api, f"{tag}-tax.csv", tax_csv(rows), source=ImportSource.TAX
    )
    db.record_tax_roles(
        batch["batch"]["id"],
        [
            {
                "row_number": TAX_FIRST_DATA_ROW + n,
                "donor_id": donor["id"] if donor else None,
                "tax_year": tax_year,
            }
            for n, donor in enumerate(donors)
        ],
    )
