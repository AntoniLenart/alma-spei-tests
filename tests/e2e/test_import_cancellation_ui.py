"""E2E tests for cancelling an import from the screens (#94).

An import that is not committed offers "Usuń import" in the import history, on
its summary and under a master or tax report. After a confirmation that the
history stays and no donor or payment changes, the attempt is shown as
"Anulowany" with who cancelled it, and offers "Wczytaj ten sam plik ponownie",
which takes the same file as a new attempt. A committed import offers no
cancellation (it has to be undone first).

The browser borrows the administrator's API session (``signed_in_page``).
"""

from typing import Any

import allure
import pytest
from assertpy import assert_that, soft_assertions
from playwright.sync_api import Dialog, Locator, Page, expect

from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.config import Settings
from alma_spei_tests.constants import (
    RETRY_WITH_CURRENCY_BUG,
    CsvSeparator,
    ImportSource,
    ImportState,
)
from alma_spei_tests.data import BankStatement
from alma_spei_tests.data.sources import MasterRow, master_csv
from alma_spei_tests.pages import ExecutionMessages, ExecutionPage, ReviewPage
from alma_spei_tests.steps import execution_steps, imports_steps, ui_steps
from alma_spei_tests.steps.execution_steps import CommittedImport
from alma_spei_tests.testbase import BaseE2ETest

#: The attempt number of a file uploaded again after its first attempt.
SECOND_ATTEMPT = 2


@allure.feature("Import cancellation UI")
class TestCancellationInTheHistory(BaseE2ETest):
    def test_an_import_under_review_is_cancelled_from_the_history(
        self,
        signed_in_page: Page,
        api: AlmaSpeiApi,
        settings: Settings,
        staged_upload: dict[str, Any],
    ):
        # 1. Open the import history
        # 2. Press "Usuń import" on the staged import and accept the confirmation
        # 3. Verification: the confirmation says the history stays and nothing else
        #    changes; the entry is "Anulowany", says who cancelled it, offers the file
        #    again and no more cancellation; the API agrees
        batch = staged_upload["batch"]
        execution = ui_steps.open_history(signed_in_page)
        entry = execution.history_entry(batch["original-filename"])
        questions = answer_next_dialog(signed_in_page, accept=True)
        execution.cancel_button(entry).click()
        expect(execution.state_badge(entry)).to_have_text(ExecutionMessages.STATE_CANCELLED)
        expect(execution.cancellation_note(entry)).to_contain_text(settings.admin_display_name)
        expect(execution.reimport_link(entry)).to_be_visible()
        expect(execution.cancel_button(entry)).to_have_count(0)
        with soft_assertions():
            assert_that(questions).described_as(
                "the cancellation should be confirmed first"
            ).is_equal_to([ExecutionMessages.CANCEL_QUESTION])
            assert_that(state_of(api, batch["id"])).described_as(
                "the import should be cancelled"
            ).is_equal_to(ImportState.CANCELLED)

    def test_dismissing_the_confirmation_keeps_the_import(
        self, signed_in_page: Page, api: AlmaSpeiApi, staged_upload: dict[str, Any]
    ):
        # 1. Open the import history
        # 2. Press "Usuń import" on the staged import and dismiss the confirmation
        # 3. Verification: the entry still awaits review and can still be cancelled; the
        #    API agrees
        batch = staged_upload["batch"]
        execution = ui_steps.open_history(signed_in_page)
        entry = execution.history_entry(batch["original-filename"])
        answer_next_dialog(signed_in_page, accept=False)
        execution.cancel_button(entry).click()
        expect(execution.state_badge(entry)).to_have_text(ExecutionMessages.STATE_REVIEW)
        expect(execution.cancel_button(entry)).to_be_enabled()
        assert_that(state_of(api, batch["id"])).described_as(
            "a dismissed confirmation should cancel nothing"
        ).is_equal_to(ImportState.REVIEW)

    def test_a_committed_import_offers_no_cancellation(
        self, signed_in_page: Page, committed_import: CommittedImport
    ):
        # 1. Open the import history
        # 2. Verification: the committed import is "Zapisany" without "Usuń import"
        batch = committed_import.outcome["batch"]
        execution = ui_steps.open_history(signed_in_page)
        entry = execution.history_entry(batch["original-filename"])
        expect(execution.state_badge(entry)).to_have_text(ExecutionMessages.STATE_COMMITTED)
        expect(execution.cancel_button(entry)).to_have_count(0)

    @pytest.mark.xfail(strict=True, reason=RETRY_WITH_CURRENCY_BUG)
    def test_the_cancelled_file_is_uploaded_again_from_its_history_entry(
        self,
        signed_in_page: Page,
        api: AlmaSpeiApi,
        staged_upload: dict[str, Any],
        bank_statement: BankStatement,
        tag: str,
    ):
        # 1. Cancel a staged import through the API
        # 2. Open the history and follow "Wczytaj ten sam plik ponownie" on its entry
        # 3. Choose the same file and separator, confirm PLN and the retry, and retry
        # 4. Verification: the summary of the file opens for a new batch: attempt 2,
        #    awaiting review
        filename = f"{tag}.csv"
        imports_steps.cancel_import(api, staged_upload["batch"])
        execution = ui_steps.open_history(signed_in_page)
        execution.reimport_link(execution.history_entry(filename)).click()
        expect(execution.heading(ExecutionMessages.REIMPORT_HEADING)).to_be_visible()
        imports = ui_steps.imports_page(signed_in_page)
        ui_steps.choose_import_file(
            imports, filename, bank_statement.to_csv(), CsvSeparator.SEMICOLON
        )
        ui_steps.retry_upload(imports, filename, bank_statement.to_csv())
        review = ui_steps.wait_for_summary(ReviewPage(signed_in_page), filename)
        assert_that(review.batch_id).described_as(
            "the file should come back as a new batch"
        ).is_not_none().is_not_equal_to(staged_upload["batch"]["id"])
        batch = execution_steps.read_outcome(api, str(review.batch_id)).json()["batch"]
        assert_that((batch["attempt-number"], batch["state"])).described_as(
            "the file should come back as a fresh attempt awaiting review"
        ).is_equal_to((SECOND_ATTEMPT, ImportState.REVIEW))

    def test_the_cancelled_file_is_accepted_again_by_the_new_import_form(
        self,
        signed_in_page: Page,
        api: AlmaSpeiApi,
        staged_upload: dict[str, Any],
        bank_statement: BankStatement,
        tag: str,
    ):
        # 1. Cancel a staged import through the API
        # 2. Open "Nowy import", choose the same file and separator, confirm PLN and send it
        # 3. Verification: no duplicate-file refusal - the summary of the file opens for a
        #    new batch: attempt 2, awaiting review
        filename = f"{tag}.csv"
        imports_steps.cancel_import(api, staged_upload["batch"])
        imports = ui_steps.open_imports(signed_in_page)
        ui_steps.choose_import_file(
            imports, filename, bank_statement.to_csv(), CsvSeparator.SEMICOLON
        )
        ui_steps.submit_upload(imports)
        review = ui_steps.wait_for_summary(ReviewPage(signed_in_page), filename)
        assert_that(review.batch_id).described_as(
            "the file should come back as a new batch"
        ).is_not_none().is_not_equal_to(staged_upload["batch"]["id"])
        batch = execution_steps.read_outcome(api, str(review.batch_id)).json()["batch"]
        assert_that((batch["attempt-number"], batch["state"])).described_as(
            "the file should come back as a fresh attempt awaiting review"
        ).is_equal_to((SECOND_ATTEMPT, ImportState.REVIEW))


@allure.feature("Import cancellation UI")
class TestCancellationElsewhere(BaseE2ETest):
    def test_an_import_is_cancelled_from_its_summary(
        self, signed_in_page: Page, api: AlmaSpeiApi, staged_upload: dict[str, Any]
    ):
        # 1. Open the summary of a staged import
        # 2. Press "Usuń import" and accept the confirmation
        # 3. Verification: the history opens with the import cancelled, and it has left
        #    the review queue
        batch = staged_upload["batch"]
        ui_steps.open_review_batch(signed_in_page, batch["id"], batch["original-filename"])
        answer_next_dialog(signed_in_page, accept=True)
        cancel_button(signed_in_page).click()
        execution = ExecutionPage(signed_in_page)
        expect(execution.heading(ExecutionMessages.HISTORY_HEADING)).to_be_visible()
        expect(
            execution.state_badge(execution.history_entry(batch["original-filename"]))
        ).to_have_text(ExecutionMessages.STATE_CANCELLED)
        queued = [b["id"] for b in imports_steps.review_queue(api).json()["batches"]]
        assert_that(queued).described_as(
            "a cancelled import should leave the review queue"
        ).does_not_contain(batch["id"])

    def test_a_master_upload_is_cancelled_under_its_report(
        self, signed_in_page: Page, api: AlmaSpeiApi, tag: str
    ):
        # 1. Choose the master database and a one-row CSV, and send it for a format check
        # 2. Press "Usuń import" under the report and accept the confirmation
        # 3. Verification: the history opens with the master import cancelled
        filename = f"{tag}.csv"
        imports = ui_steps.choose_import_source(
            ui_steps.open_imports(signed_in_page), ImportSource.MASTER
        )
        ui_steps.choose_import_file(
            imports,
            filename,
            master_csv([MasterRow(name=f"Anna Pomyłka {tag}")]),
            CsvSeparator.SEMICOLON,
        )
        ui_steps.submit_source_check(imports)
        answer_next_dialog(signed_in_page, accept=True)
        cancel_button(signed_in_page).click()
        execution = ExecutionPage(signed_in_page)
        expect(execution.heading(ExecutionMessages.HISTORY_HEADING)).to_be_visible()
        expect(execution.state_badge(execution.history_entry(filename))).to_have_text(
            ExecutionMessages.STATE_CANCELLED
        )


# --- file-local helpers ------------------------------------------------------------
def answer_next_dialog(page: Page, *, accept: bool) -> list[str]:
    """Answer the next browser dialog; the returned list collects its message."""
    messages: list[str] = []

    def answer(dialog: Dialog):
        messages.append(dialog.message)
        if accept:
            dialog.accept()
        else:
            dialog.dismiss()

    page.once("dialog", answer)
    return messages


def cancel_button(page: Page) -> Locator:
    """The screen's only "Usuń import" (a summary or a report shows one import)."""
    return page.get_by_role("button", name=ExecutionMessages.CANCEL_IMPORT, exact=True)


def state_of(api: AlmaSpeiApi, batch_id: str) -> str:
    return execution_steps.read_outcome(api, batch_id).json()["batch"]["state"]
