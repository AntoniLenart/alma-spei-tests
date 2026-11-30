"""API tests for a transfer repeated within one bank file (task 83).

When a statement lists the same transfer twice, staff link the repeat to the
row they keep: the repeat is saved as a "same-file" duplicate of the kept row,
with evidence. The kept row must be a complete new payment for the same donor,
date, amount and currency; only the kept row becomes a payment.
"""

from http import HTTPStatus
from typing import Any

import allure
import pytest
from assertpy import assert_that, soft_assertions

from alma_spei_tests.assertions import assert_error_includes
from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.constants import Disposition, ErrorCode
from alma_spei_tests.data import (
    BankRow,
    BankStatement,
    existing_donor,
    new_bank_statement,
    same_file_duplicate,
)
from alma_spei_tests.steps import donors_steps, execution_steps, imports_steps, review_steps
from alma_spei_tests.testbase import BaseApiTest

#: The kept row and its repeat.
KEPT_ROW = 1
REPEAT_ROW = 2
#: The amount of the repeat in the mismatch case (the kept row has another one).
OTHER_AMOUNT = "1,01"


@pytest.fixture
def repeated_line(tag: str) -> BankRow:
    return new_bank_statement(tag, rows=1).rows[0]


@allure.feature("Same-file duplicates")
class TestSameFileDuplicates(BaseApiTest):
    def test_a_repeat_is_linked_to_the_kept_row_and_only_the_kept_row_is_paid(
        self, api: AlmaSpeiApi, donor: dict[str, Any], repeated_line: BankRow, tag: str
    ):
        # 1. Stage a statement that lists the same transfer twice
        # 2. Save the first row as a new payment for the donor, then the second as its
        #    same-file duplicate
        # 3. Commit the import
        # 4. Verification: the repeat is saved complete as a same-file duplicate of row 1;
        #    the donor gets exactly one payment
        batch_id = stage(api, tag, [repeated_line, repeated_line])
        review_steps.decide(api, batch_id, KEPT_ROW, existing_donor(donor))
        kept_version = review_steps.read_versions(api, batch_id, KEPT_ROW).decision_version
        saved = review_steps.decide(
            api, batch_id, REPEAT_ROW, same_file_duplicate(donor, KEPT_ROW, kept_version)
        )["decision"]
        execution_steps.commit_import(api, batch_id)
        card = donors_steps.get_donor(api, donor["id"]).json()
        with soft_assertions():
            assert_that((saved["complete"], saved["financial"]["disposition"])).described_as(
                "the repeat should be a complete same-file decision"
            ).is_equal_to((True, Disposition.SAME_FILE))
            assert_that(saved["financial"]["duplicate-of"]).described_as(
                "the repeat should point at the kept row and its version"
            ).is_equal_to({"worksheet": 1, "row": KEPT_ROW, "version": kept_version})
            assert_that(card["donations-total"]).described_as(
                "only the kept row should become a payment"
            ).is_equal_to(1)

    def test_the_repeat_must_match_the_kept_row(
        self, api: AlmaSpeiApi, donor: dict[str, Any], repeated_line: BankRow, tag: str
    ):
        # 1. Stage two transfers of the donor that differ only in the amount
        # 2. Save the first as a new payment, then link the second to it as a duplicate
        # 3. Verification: refused, since the rows are not the same transfer
        other = BankRow(
            repeated_line.date, repeated_line.sender, repeated_line.description, OTHER_AMOUNT
        )
        batch_id = stage(api, tag, [repeated_line, other])
        review_steps.decide(api, batch_id, KEPT_ROW, existing_donor(donor))
        kept_version = review_steps.read_versions(api, batch_id, KEPT_ROW).decision_version
        response = review_steps.save_decision(
            api, batch_id, REPEAT_ROW, same_file_duplicate(donor, KEPT_ROW, kept_version)
        )
        assert_error_includes(
            response, HTTPStatus.CONFLICT, {"code": ErrorCode.STALE_ROW_DUPLICATE}
        )

    def test_the_kept_row_must_be_decided_first(
        self, api: AlmaSpeiApi, donor: dict[str, Any], repeated_line: BankRow, tag: str
    ):
        # 1. Stage a statement that lists the same transfer twice
        # 2. Link the second row as a duplicate of the first, which has no decision yet
        # 3. Verification: refused, since there is no kept payment to point at
        batch_id = stage(api, tag, [repeated_line, repeated_line])
        response = review_steps.save_decision(
            api, batch_id, REPEAT_ROW, same_file_duplicate(donor, KEPT_ROW, 1)
        )
        assert_error_includes(
            response, HTTPStatus.CONFLICT, {"code": ErrorCode.STALE_ROW_DUPLICATE}
        )


def stage(api: AlmaSpeiApi, tag: str, rows: list[BankRow]) -> str:
    """Stage a statement of ``rows``; returns the batch id."""
    content = BankStatement(rows).to_csv()
    return imports_steps.upload_staged(api, f"{tag}.csv", content)["batch"]["id"]
