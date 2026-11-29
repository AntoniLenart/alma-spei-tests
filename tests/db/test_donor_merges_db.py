"""Database tests for the donor merge history (task 69, migration 202611290001-donor-merges).

A merge archives the source donor, updates the target and moves every payment
of the source to the target in one transaction. The migration records each
merge (both donors and their "merge" audit events) and the payments it moved,
and lets the app role change only the owner and version of a payment. Probes
insert as the app role inside a transaction that is always rolled back.
"""

import allure
import pytest
from assertpy import assert_that, soft_assertions

from alma_spei_tests.constants import Privilege
from alma_spei_tests.db import DbQueries
from alma_spei_tests.steps import db_steps
from alma_spei_tests.testbase import BaseDbTest

#: Every privilege the grants tests look at.
ALL_PRIVILEGES = tuple(Privilege)
#: The merge history is append-only for the app role.
APPEND_ONLY_GRANTS = {
    Privilege.SELECT: True,
    Privilege.INSERT: True,
    Privilege.UPDATE: False,
    Privilege.DELETE: False,
    Privilege.TRUNCATE: False,
}
MERGES = "donor_merges"
MERGED_PAYMENTS = "donor_merge_payments"
#: What each history table records, and what its foreign keys point at.
COLUMNS = {
    MERGES: {"source_donor_id", "target_donor_id", "source_event_id", "target_event_id"},
    MERGED_PAYMENTS: {"source_donor_id", "donation_id"},
}
REFERENCES = {
    MERGES: {"donors", "donor_audit_events"},
    MERGED_PAYMENTS: {MERGES, "donations"},
}
#: A merge moves a payment to the target: only its owner and version may change.
DONATION_MOVABLE = ("donor_id", "version")
DONATION_FIXED = ("amount", "currency", "received_on", "created_at", "created_by")
#: The constraints a merge record can break.
SELF_MERGE = "donor_merges_check"
SECOND_MERGE_OF_A_SOURCE = "donor_merges_pkey"


@allure.feature("Donor merges: schema")
class TestDonorMergeSchema(BaseDbTest):
    @pytest.mark.parametrize("table", [MERGES, MERGED_PAYMENTS])
    def test_the_history_tables_record_the_merge_and_point_at_their_records(
        self, db: DbQueries, table: str
    ):
        # 1. Read the table's columns and foreign key targets
        # 2. Verification: the expected columns, and keys to the donors, the audit events,
        #    the merges and the payments
        with soft_assertions():
            assert_that(db_steps.read_columns(db, table)).described_as(
                f"{table} should record its merge columns"
            ).is_equal_to(COLUMNS[table])
            assert_that(db_steps.read_foreign_key_targets(db, table)).described_as(
                f"{table} should reference the records of the merge"
            ).is_equal_to(REFERENCES[table])

    def test_a_valid_merge_record_is_accepted(self, db: DbQueries, admin_id: str):
        # 1. Record a merge of two new donors with one moved payment (rolled back)
        # 2. Verification: nothing is rejected, so each negative probe tests one rule
        assert_that(db_steps.probe_donor_merge(db, admin_id)).described_as(
            "a merge of two donors with a moved payment should satisfy every constraint"
        ).is_none()

    def test_a_donor_cannot_be_merged_into_itself(self, db: DbQueries, admin_id: str):
        # 1. Record a merge whose source and target are the same donor (rolled back)
        # 2. Verification: the database rejects it
        assert_that(db_steps.probe_donor_merge(db, admin_id, same_donor=True)).described_as(
            "a donor merged into itself should be rejected"
        ).is_equal_to(SELF_MERGE)

    def test_a_source_donor_is_merged_at_most_once(self, db: DbQueries, admin_id: str):
        # 1. Record a merge, then record the same source merged into a third donor
        #    (rolled back)
        # 2. Verification: the second merge of the source is rejected
        assert_that(db_steps.probe_donor_merge(db, admin_id, merged_twice=True)).described_as(
            "an already merged source donor should not be merged again"
        ).is_equal_to(SECOND_MERGE_OF_A_SOURCE)


@allure.feature("Donor merges: schema")
class TestDonorMergeGrants(BaseDbTest):
    @pytest.mark.parametrize("table", [MERGES, MERGED_PAYMENTS])
    def test_the_merge_history_is_append_only(self, db: DbQueries, table: str):
        # 1. Read the app role's privileges on the history table
        # 2. Verification: read and insert only
        assert_that(db_steps.read_privileges(db, table, ALL_PRIVILEGES)).described_as(
            f"{table} should be append-only for the app role"
        ).is_equal_to(APPEND_ONLY_GRANTS)

    def test_a_merge_may_move_a_payment_but_not_change_it(self, db: DbQueries):
        # 1. Read the app role's UPDATE privilege on the columns of donations
        # 2. Verification: the owner and the version may change; the amount, currency,
        #    date and authorship never
        with soft_assertions():
            assert_that(
                db_steps.read_column_privileges(db, "donations", DONATION_MOVABLE, Privilege.UPDATE)
            ).described_as("a merge should be able to move a payment to the target").is_equal_to(
                dict.fromkeys(DONATION_MOVABLE, True)
            )
            assert_that(
                db_steps.read_column_privileges(db, "donations", DONATION_FIXED, Privilege.UPDATE)
            ).described_as("a payment's amount, currency and date should never change").is_equal_to(
                dict.fromkeys(DONATION_FIXED, False)
            )
