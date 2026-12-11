"""API tests for cancelling an import and uploading its file again (#94).

``POST /api/imports/:id/cancel`` takes ``{version, confirmed: true}``. It cancels
the latest attempt of a file while that attempt is under review, approved,
failed or undone; a committed import must be undone first. The attempt stays in
the history as "cancelled", with who cancelled it and when, and leaves the
review queue. Donors and payments never change. Afterwards the same bytes can be
uploaded again: the new attempt is linked to the cancelled one (next attempt
number, ``retry-of``), may use another document type, and is reviewed afresh
with nothing carried over.
"""

import uuid
from http import HTTPStatus
from typing import Any

import allure
import pytest
from assertpy import assert_that, soft_assertions

from alma_spei_tests.assertions import assert_error, assert_error_includes, assert_status
from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.config import Settings
from alma_spei_tests.constants import (
    STAGED_BATCH_VERSION,
    ImportErrorPayload,
    ImportEvent,
    ImportSource,
    ImportState,
)
from alma_spei_tests.data import BankStatement, blank_only_csv
from alma_spei_tests.data.sources import MasterRow, master_csv
from alma_spei_tests.db import DbQueries
from alma_spei_tests.steps import db_steps, execution_steps, imports_steps, review_steps
from alma_spei_tests.steps.execution_steps import CommittedImport
from alma_spei_tests.steps.imports_steps import cancel_payload
from alma_spei_tests.testbase import BaseApiTest

#: The newest history entries read back after a cancellation.
HISTORY_PAGE = 50


@allure.feature("Import cancellation")
class TestCancellation(BaseApiTest):
    def test_an_import_under_review_is_cancelled_and_recorded(
        self, api: AlmaSpeiApi, settings: Settings, staged_upload: dict[str, Any]
    ):
        # 1. Cancel a staged bank import at its current version
        # 2. Read the import history and the review queue
        # 3. Verification: 200 cancelled at the next version; the history keeps the
        #    attempt as cancelled, naming who cancelled it and when; the review queue
        #    no longer lists it
        batch = staged_upload["batch"]
        response = imports_steps.request_cancel(api, batch["id"], cancel_payload(batch["version"]))
        history = execution_steps.read_history(api, limit=HISTORY_PAGE).json()
        listed: dict[str, Any] = next((b for b in history["batches"] if b["id"] == batch["id"]), {})
        cancelled = [c for c in history.get("cancellations", []) if c["batch-id"] == batch["id"]]
        queue = imports_steps.review_queue(api, limit=HISTORY_PAGE).json()["batches"]
        with soft_assertions():
            assert_status(response, HTTPStatus.OK, "cancelling an import under review")
            assert_that(
                (
                    response.json().get("batch", {}).get("state"),
                    response.json().get("batch", {}).get("version"),
                )
            ).described_as("the attempt should be cancelled at the next version").is_equal_to(
                (ImportState.CANCELLED, batch["version"] + 1)
            )
            assert_that(listed.get("state")).described_as(
                "the history should keep the attempt as cancelled"
            ).is_equal_to(ImportState.CANCELLED)
            assert_that(
                [(c["actor-name"], bool(c["occurred-at"])) for c in cancelled]
            ).described_as("the history should say who cancelled the attempt and when").is_equal_to(
                [(settings.admin_display_name, True)]
            )
            assert_that([b["id"] for b in queue]).described_as(
                "a cancelled import should leave the review queue"
            ).does_not_contain(batch["id"])

    def test_a_master_import_can_be_cancelled(self, api: AlmaSpeiApi, tag: str):
        # 1. Upload a master CSV, which stops at its validation report
        # 2. Cancel it
        # 3. Verification: the attempt is cancelled
        row = MasterRow(name=f"Anna Anulowana {tag}")
        body = imports_steps.upload_staged(
            api, f"{tag}.csv", master_csv([row]), source=ImportSource.MASTER
        )
        cancelled = imports_steps.cancel_import(api, body["batch"])
        assert_that(cancelled["state"]).described_as(
            "a master import should be cancellable"
        ).is_equal_to(ImportState.CANCELLED)

    def test_a_failed_import_can_be_cancelled(self, api: AlmaSpeiApi, tag: str):
        # 1. Upload a CSV without rows, which fails its analysis
        # 2. Cancel the failed attempt
        # 3. Verification: the attempt is cancelled and keeps no failure code
        failed = imports_steps.upload(api, f"{tag}.csv", blank_only_csv(tag)).json()["batch"]
        cancelled = imports_steps.cancel_import(api, failed)
        assert_that((cancelled["state"], cancelled["failure-code"])).described_as(
            "a failed import should be cancellable"
        ).is_equal_to((ImportState.CANCELLED, None))

    def test_an_undone_import_can_be_cancelled(
        self, api: AlmaSpeiApi, committed_import: CommittedImport
    ):
        # 1. Undo a committed import
        # 2. Cancel the undone attempt
        # 3. Verification: the attempt is cancelled
        undone = execution_steps.undo_import(api, committed_import)["batch"]
        cancelled = imports_steps.cancel_import(api, undone)
        assert_that(cancelled["state"]).described_as(
            "an undone import should be cancellable"
        ).is_equal_to(ImportState.CANCELLED)

    def test_cancelling_changes_no_donor_or_payment(
        self, api: AlmaSpeiApi, db: DbQueries, decided_upload: dict[str, Any]
    ):
        # 1. Link both rows of a staged import to a donor (decisions only)
        # 2. Cancel the import
        # 3. Verification: the donor and payment tables are unchanged
        before = db_steps.read_canonical_counts(db)
        imports_steps.cancel_import(api, decided_upload["batch"])
        assert_that(db_steps.read_canonical_counts(db)).described_as(
            "a cancellation should not touch donors or payments"
        ).is_equal_to(before)

    def test_the_cancellation_is_recorded_with_its_author(
        self, api: AlmaSpeiApi, db: DbQueries, admin_id: str, staged_upload: dict[str, Any]
    ):
        # 1. Cancel a staged import
        # 2. Read the import's events from the database
        # 3. Verification: the last event is the cancellation by the administrator, from
        #    review to cancelled
        imports_steps.cancel_import(api, staged_upload["batch"])
        events = db_steps.read_import_transitions(db, staged_upload["batch"]["id"])
        assert_that(events[-1]).described_as(
            "the cancellation should be recorded with who did it"
        ).is_equal_to((ImportEvent.CANCELLED, admin_id, ImportState.REVIEW, ImportState.CANCELLED))


@allure.feature("Import cancellation")
class TestUploadAfterCancellation(BaseApiTest):
    def test_the_cancelled_file_can_be_uploaded_again_as_a_new_attempt(
        self,
        api: AlmaSpeiApi,
        decided_upload: dict[str, Any],
        bank_statement: BankStatement,
        tag: str,
    ):
        # 1. Link both rows of a staged import to a donor, then cancel the import
        # 2. Upload the same bytes again
        # 3. Verification: 201; attempt 2 under review, linked to the cancelled attempt,
        #    with no decision carried over
        cancelled = imports_steps.cancel_import(api, decided_upload["batch"])
        response = imports_steps.upload(api, f"{tag}.csv", bank_statement.to_csv())
        batch = response.json().get("batch", {})
        decision = review_steps.read_decision(api, batch.get("id", ""), 1).json().get("decision")
        with soft_assertions():
            assert_status(response, HTTPStatus.CREATED, "uploading a cancelled file again")
            assert_that(
                (batch.get("attempt-number"), batch.get("retry-of"), batch.get("state"))
            ).described_as(
                "the upload should be a fresh attempt after the cancelled one"
            ).is_equal_to((2, cancelled["id"], ImportState.REVIEW))
            assert_that(batch.get("version")).described_as(
                "the new attempt should start as a freshly staged batch"
            ).is_equal_to(STAGED_BATCH_VERSION)
            assert_that(decision).described_as(
                "no decision of the cancelled attempt should reach the new one"
            ).is_none()

    def test_a_file_sent_as_the_wrong_document_type_can_come_back_as_the_right_one(
        self, api: AlmaSpeiApi, tag: str
    ):
        # 1. Upload a master CSV as a 1.5% tax list, which fails its analysis
        # 2. Cancel the failed attempt
        # 3. Upload the same bytes as a master database
        # 4. Verification: the first upload failed; the second is a staged master attempt
        #    linked to the cancelled one
        content = master_csv([MasterRow(name=f"Jan Pomylony {tag}")])
        failed = imports_steps.upload(api, f"{tag}.csv", content, source=ImportSource.TAX)
        cancelled = imports_steps.cancel_import(api, failed.json()["batch"])
        response = imports_steps.upload(api, f"{tag}.csv", content, source=ImportSource.MASTER)
        batch = response.json().get("batch", {})
        with soft_assertions():
            assert_status(response, HTTPStatus.CREATED, "uploading the file as its real type")
            assert_that(
                (batch.get("source-type"), batch.get("attempt-number"), batch.get("retry-of"))
            ).described_as("the file should come back as a master attempt").is_equal_to(
                (ImportSource.MASTER, 2, cancelled["id"])
            )

    def test_the_file_of_an_import_under_review_still_cannot_be_uploaded_again(
        self,
        api: AlmaSpeiApi,
        staged_upload: dict[str, Any],
        bank_statement: BankStatement,
        tag: str,
    ):
        # 1. Stage a bank import and leave it under review
        # 2. Upload the same bytes again
        # 3. Verification: 409 duplicate-file - only a cancelled attempt frees the file
        response = imports_steps.upload(api, f"{tag}.csv", bank_statement.to_csv())
        assert_error_includes(response, HTTPStatus.CONFLICT, ImportErrorPayload.DUPLICATE_FILE)


@allure.feature("Import cancellation")
class TestCancellationRefusals(BaseApiTest):
    def test_a_committed_import_cannot_be_cancelled(
        self, api: AlmaSpeiApi, committed_import: CommittedImport
    ):
        # 1. Commit an import (fixture)
        # 2. Try to cancel it
        # 3. Verification: 409 with the Polish refusal; the import stays committed
        batch = committed_import.outcome["batch"]
        response = imports_steps.request_cancel(api, batch["id"], cancel_payload(batch["version"]))
        after = execution_steps.read_outcome(api, batch["id"]).json()["batch"]
        with soft_assertions():
            assert_error(response, HTTPStatus.CONFLICT, ImportErrorPayload.INELIGIBLE_CANCELLATION)
            assert_that(after["state"]).described_as(
                "a refused cancellation should leave the import committed"
            ).is_equal_to(ImportState.COMMITTED)

    def test_a_cancelled_import_cannot_be_cancelled_again(
        self, api: AlmaSpeiApi, staged_upload: dict[str, Any]
    ):
        # 1. Cancel a staged import
        # 2. Cancel it again at its new version
        # 3. Verification: 409 with the Polish refusal
        cancelled = imports_steps.cancel_import(api, staged_upload["batch"])
        response = imports_steps.request_cancel(
            api, cancelled["id"], cancel_payload(cancelled["version"])
        )
        assert_error(response, HTTPStatus.CONFLICT, ImportErrorPayload.INELIGIBLE_CANCELLATION)

    def test_an_earlier_attempt_cannot_be_cancelled(
        self,
        api: AlmaSpeiApi,
        committed_import: CommittedImport,
        bank_statement: BankStatement,
        tag: str,
    ):
        # 1. Undo a committed import and upload its file again as attempt 2
        # 2. Try to cancel the undone attempt 1
        # 3. Verification: 409 with the Polish refusal - only the latest attempt counts
        undone = execution_steps.undo_import(api, committed_import)["batch"]
        imports_steps.retry(
            api, undone["id"], undone["version"], f"{tag}.csv", bank_statement.to_csv()
        )
        response = imports_steps.request_cancel(
            api, undone["id"], cancel_payload(undone["version"])
        )
        assert_error(response, HTTPStatus.CONFLICT, ImportErrorPayload.INELIGIBLE_CANCELLATION)

    def test_an_outdated_version_is_refused(self, api: AlmaSpeiApi, staged_upload: dict[str, Any]):
        # 1. Cancel a staged import naming a version it does not have
        # 2. Verification: 409 stale-import; the import stays under review
        batch = staged_upload["batch"]
        response = imports_steps.request_cancel(
            api, batch["id"], cancel_payload(batch["version"] + 1)
        )
        after = imports_steps.read_batch(api, batch["id"]).json()["batch"]
        with soft_assertions():
            assert_error(response, HTTPStatus.CONFLICT, ImportErrorPayload.STALE_IMPORT)
            assert_that(after["state"]).described_as(
                "a refused cancellation should leave the import under review"
            ).is_equal_to(ImportState.REVIEW)

    @pytest.mark.parametrize("batch_id", [str(uuid.uuid4()), "nie-ma-takiego-importu"])
    def test_an_unknown_import_is_not_found(self, api: AlmaSpeiApi, batch_id: str):
        # 1. Cancel an import that does not exist
        # 2. Verification: 404 not-found
        response = imports_steps.request_cancel(api, batch_id, cancel_payload(1))
        assert_error(response, HTTPStatus.NOT_FOUND, ImportErrorPayload.NOT_FOUND)

    @pytest.mark.parametrize(
        "change",
        [
            pytest.param({"confirmed": False}, id="not-confirmed"),
            pytest.param({"confirmed": None}, id="no-confirmation"),
            pytest.param({"version": None}, id="no-version"),
            pytest.param({"reason": "pomyłka"}, id="unknown-field"),
        ],
    )
    def test_a_cancellation_without_its_confirmation_is_refused(
        self, api: AlmaSpeiApi, staged_upload: dict[str, Any], change: dict[str, Any]
    ):
        # 1. Cancel a staged import with the confirmation or version missing, false or
        #    padded with an unknown field
        # 2. Verification: 400 import validation; the import stays under review
        batch = staged_upload["batch"]
        payload = {**cancel_payload(batch["version"]), **change}
        payload = {key: value for key, value in payload.items() if value is not None}
        response = imports_steps.request_cancel(api, batch["id"], payload)
        after = imports_steps.read_batch(api, batch["id"]).json()["batch"]
        with soft_assertions():
            assert_error_includes(response, HTTPStatus.BAD_REQUEST, ImportErrorPayload.VALIDATION)
            assert_that(after["state"]).described_as(
                "a refused cancellation should leave the import under review"
            ).is_equal_to(ImportState.REVIEW)
