"""API tests for the currency list (#93).

New bank imports and payment decisions accept the approved currencies only:
PLN, EUR, USD, GBP and CHF. The upload may name the file's currency (``currency``,
bank statements only), and an unlisted one is refused with a Polish message
before the import is reserved, so the same file can be sent again. The matching
policy and a decision's payment answer refuse an unlisted currency as invalid
import data. An upload without a currency still works for older API clients.
"""

from http import HTTPStatus
from typing import Any

import allure
import httpx
import pytest
from assertpy import assert_that, soft_assertions

from alma_spei_tests.assertions import assert_error, assert_error_includes, assert_status
from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.constants import (
    CURRENCIES,
    RETRY_WITH_CURRENCY_BUG,
    REVIEW_CURRENCY,
    ImportErrorPayload,
    ImportSource,
    ImportState,
)
from alma_spei_tests.data import BankStatement, Financial, existing_donor, new_bank_statement
from alma_spei_tests.data.sources import MasterRow, master_csv
from alma_spei_tests.steps import imports_steps, review_steps
from alma_spei_tests.testbase import BaseApiTest

#: Currencies outside the list, each a different way of getting it wrong.
UNLISTED_CURRENCIES = [
    pytest.param("XYZ", id="unknown-code"),
    pytest.param("PNL", id="typo"),
    pytest.param("pln", id="lower-case"),
    pytest.param("zł", id="symbol"),
    pytest.param("", id="empty"),
]


@allure.feature("Currency list")
class TestUploadCurrency(BaseApiTest):
    @pytest.mark.parametrize("currency", CURRENCIES)
    def test_a_listed_currency_is_accepted_with_the_file(
        self, api: AlmaSpeiApi, tag: str, currency: str
    ):
        # 1. Upload a bank statement naming one of the approved currencies
        # 2. Verification: 201, the file is staged for review
        statement = new_bank_statement(f"{tag}-{currency}")
        response = upload_in(api, f"{tag}.csv", statement.to_csv(), currency)
        assert_status(response, HTTPStatus.CREATED, f"uploading a statement in {currency}")

    @pytest.mark.parametrize("currency", UNLISTED_CURRENCIES)
    def test_an_unlisted_currency_is_refused_before_the_import_is_reserved(
        self, api: AlmaSpeiApi, tag: str, currency: str
    ):
        # 1. Upload a bank statement naming a currency outside the list
        # 2. Upload the same bytes again without a currency
        # 3. Verification: the first upload is refused (400) with the Polish message and
        #    reserves nothing, so the second one is staged (201)
        content = new_bank_statement(tag).to_csv()
        refused = upload_in(api, f"{tag}.csv", content, currency)
        again = imports_steps.upload(api, f"{tag}.csv", content)
        with soft_assertions():
            assert_error(refused, HTTPStatus.BAD_REQUEST, ImportErrorPayload.INVALID_CURRENCY)
            assert_status(again, HTTPStatus.CREATED, "sending the file again after the refusal")

    @pytest.mark.parametrize("source", [ImportSource.MASTER, ImportSource.TAX])
    def test_a_currency_is_refused_for_a_document_without_payments(
        self, api: AlmaSpeiApi, tag: str, source: str
    ):
        # 1. Upload a master CSV as a master database or a 1.5% list, naming a currency
        # 2. Verification: 400 with the currency message - only a bank statement has one
        content = master_csv([MasterRow(name=f"Jan Bezwalutowy {tag}")])
        response = upload_in(api, f"{tag}.csv", content, REVIEW_CURRENCY, source=source)
        assert_error(response, HTTPStatus.BAD_REQUEST, ImportErrorPayload.INVALID_CURRENCY)

    @pytest.mark.xfail(strict=True, reason=RETRY_WITH_CURRENCY_BUG)
    def test_a_retry_may_name_the_currency(
        self,
        api: AlmaSpeiApi,
        staged_upload: dict[str, Any],
        bank_statement: BankStatement,
        tag: str,
    ):
        # 1. Stage a bank CSV and cancel it
        # 2. Retry the cancelled attempt with the same bytes, naming the file's currency
        #    as the upload screen does
        # 3. Verification: 201 and the retry is attempt 2 under review
        cancelled = imports_steps.cancel_import(api, staged_upload["batch"])
        retry_fields = {
            "retry-batch-id": cancelled["id"],
            "version": str(cancelled["version"]),
            "confirmed": "true",
            "currency": REVIEW_CURRENCY,
        }
        response = imports_steps.upload(
            api, f"{tag}.csv", bank_statement.to_csv(), fields=retry_fields
        )
        batch = response.json().get("batch", {}) if response.is_success else {}
        with soft_assertions():
            assert_status(response, HTTPStatus.CREATED, "retrying a CSV that names its currency")
            assert_that((batch.get("attempt-number"), batch.get("state"))).described_as(
                "the retry should be attempt 2 under review"
            ).is_equal_to((2, ImportState.REVIEW))


@allure.feature("Currency list")
class TestMatchingCurrency(BaseApiTest):
    @pytest.mark.parametrize("currency", [c for c in CURRENCIES if c != REVIEW_CURRENCY])
    def test_the_matching_runs_in_any_listed_currency(
        self, api: AlmaSpeiApi, staged_batch_id: str, currency: str
    ):
        # 1. Run the matching of a staged import in another approved currency
        # 2. Verification: 200
        response = review_steps.reconcile(api, staged_batch_id, review_steps.policy(currency))
        assert_status(response, HTTPStatus.OK, f"matching in {currency}")

    @pytest.mark.parametrize("currency", UNLISTED_CURRENCIES)
    def test_the_matching_refuses_an_unlisted_currency(
        self, api: AlmaSpeiApi, staged_batch_id: str, currency: str
    ):
        # 1. Run the matching of a staged import in a currency outside the list
        # 2. Verification: 400 import validation
        response = review_steps.reconcile(api, staged_batch_id, review_steps.policy(currency))
        assert_error_includes(response, HTTPStatus.BAD_REQUEST, ImportErrorPayload.VALIDATION)


@allure.feature("Currency list")
class TestDecisionCurrency(BaseApiTest):
    @pytest.mark.parametrize("currency", CURRENCIES)
    def test_a_payment_in_a_listed_currency_is_accepted(
        self, api: AlmaSpeiApi, staged_batch_id: str, donor: dict[str, Any], currency: str
    ):
        # 1. Link row 1 to a donor as a new payment in an approved currency
        # 2. Verification: 200 and the decision keeps the currency
        response = review_steps.save_decision(
            api, staged_batch_id, 1, existing_donor(donor, Financial(currency=currency))
        )
        financial = (response.json().get("decision") or {}).get("financial") or {}
        with soft_assertions():
            assert_status(response, HTTPStatus.OK, f"a payment in {currency}")
            assert_that(financial.get("currency")).described_as(
                "the decision should keep the currency"
            ).is_equal_to(currency)

    @pytest.mark.parametrize("currency", UNLISTED_CURRENCIES)
    def test_a_payment_in_an_unlisted_currency_is_refused(
        self, api: AlmaSpeiApi, staged_batch_id: str, donor: dict[str, Any], currency: str
    ):
        # 1. Link row 1 to a donor as a new payment in a currency outside the list
        # 2. Verification: 400 import validation, and row 1 stays undecided
        response = review_steps.save_decision(
            api, staged_batch_id, 1, existing_donor(donor, Financial(currency=currency))
        )
        decision = review_steps.read_decision(api, staged_batch_id, 1).json()["decision"]
        with soft_assertions():
            assert_error_includes(response, HTTPStatus.BAD_REQUEST, ImportErrorPayload.VALIDATION)
            assert_that(decision).described_as("a refused decision should not be saved").is_none()


# --- file-local helpers ------------------------------------------------------------
def upload_in(
    api: AlmaSpeiApi,
    filename: str,
    content: bytes,
    currency: str,
    *,
    source: str = ImportSource.BANK,
) -> httpx.Response:
    """Upload ``content`` naming the file's ``currency``."""
    return imports_steps.upload(
        api, filename, content, source=source, fields={"currency": currency}
    )
