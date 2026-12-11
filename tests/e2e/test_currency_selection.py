"""E2E tests for choosing a currency from the list (#93).

The currency cannot be typed any more in any of its three places: the upload
form ("Waluta przelewów"), the source settings of an import summary and the
payment question of an exception. Each is a native list of the approved
currencies. The upload and the settings start on "— wybierz walutę —", so the
file's currency is always chosen on purpose; the payment question starts on the
file's currency.

The browser borrows the administrator's API session (``signed_in_page``).
"""

from typing import Any

import allure
from assertpy import assert_that
from playwright.sync_api import Locator, Page, expect

from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.constants import CURRENCIES, OTHER_CURRENCY, CsvSeparator
from alma_spei_tests.data import BankStatement, new_donor_profile
from alma_spei_tests.pages import ReviewPage
from alma_spei_tests.steps import execution_steps, review_steps, ui_steps
from alma_spei_tests.testbase import BaseE2ETest

#: The first option of a currency list that has no default.
CHOOSE_CURRENCY = "— wybierz walutę —"
#: The options of every currency list, in order.
CURRENCY_OPTIONS = [CHOOSE_CURRENCY, *CURRENCIES]
#: The newest history entries searched for an upload.
HISTORY_PAGE = 50


@allure.feature("Currency list UI")
class TestCurrencyLists(BaseE2ETest):
    def test_the_upload_form_offers_the_approved_currencies_without_a_default(
        self, signed_in_page: Page, bank_statement: BankStatement, tag: str
    ):
        # 1. Open the upload screen and choose a bank CSV
        # 2. Verification: "Waluta przelewów" is a list, not a text box, offering the
        #    approved currencies and set to "— wybierz walutę —"
        imports = ui_steps.open_imports(signed_in_page)
        ui_steps.choose_import_file(
            imports, f"{tag}.csv", bank_statement.to_csv(), CsvSeparator.SEMICOLON
        )
        expect_currency_list(imports.currency_select, "")

    def test_the_file_is_matched_in_the_currency_chosen_on_upload(
        self, signed_in_page: Page, api: AlmaSpeiApi, bank_statement: BankStatement, tag: str
    ):
        # 1. Open the upload screen, choose a bank CSV and the ';' separator
        # 2. Choose EUR and send the file
        # 3. Verification: the summary opens; the import is matched in EUR
        filename = f"{tag}.csv"
        imports = ui_steps.open_imports(signed_in_page)
        ui_steps.choose_import_file(
            imports, filename, bank_statement.to_csv(), CsvSeparator.SEMICOLON
        )
        ui_steps.submit_upload(imports, OTHER_CURRENCY)
        ui_steps.wait_for_summary(ReviewPage(signed_in_page), filename)
        batch_id = uploaded_batch_id(api, filename)
        policy = review_steps.read_reconciliation(api, batch_id).json().get("policy") or {}
        assert_that(policy.get("currency")).described_as(
            "the file should be matched in the currency chosen on upload"
        ).is_equal_to(OTHER_CURRENCY)

    def test_the_summary_settings_offer_the_same_list_without_a_default(
        self, signed_in_page: Page, staged_upload: dict[str, Any]
    ):
        # 1. Open the summary of an import uploaded without settings
        # 2. Verification: its "Waluta przelewów" is the same list, set to
        #    "— wybierz walutę —"
        batch = staged_upload["batch"]
        review = ui_steps.open_review_batch(signed_in_page, batch["id"], batch["original-filename"])
        expect_currency_list(review.settings_currency_select, "")

    def test_the_payment_question_offers_the_list_and_starts_on_the_file_currency(
        self,
        signed_in_page: Page,
        staged_upload: dict[str, Any],
        bank_statement: BankStatement,
        tag: str,
    ):
        # 1. Open a staged import and run the matching in EUR
        # 2. Explain row 1 and prepare a new donor for it
        # 3. Verification: the payment question's currency is the same list, set to EUR
        batch = staged_upload["batch"]
        review = ui_steps.open_review_batch(signed_in_page, batch["id"], batch["original-filename"])
        ui_steps.run_matching(review, OTHER_CURRENCY)
        ui_steps.explain_exception(review, 1, bank_statement.rows[0].sender)
        ui_steps.propose_new_donor(review, new_donor_profile(tag=tag))
        expect_currency_list(review.currency_select, OTHER_CURRENCY)


# --- file-local helpers ------------------------------------------------------------
def expect_currency_list(select: Locator, value: str):
    expect(select).to_have_js_property("tagName", "SELECT")
    expect(select.locator("option")).to_have_text(CURRENCY_OPTIONS)
    expect(select).to_have_value(value)


def uploaded_batch_id(api: AlmaSpeiApi, filename: str) -> str:
    history = execution_steps.read_history(api, limit=HISTORY_PAGE).json()
    return next(b["id"] for b in history["batches"] if b["original-filename"] == filename)
