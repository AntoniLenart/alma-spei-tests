"""Database tests for correspondence groups (migrations 202612060001 and 202612060002).

``correspondence_groups`` holds a group's mailing header, primary recipient,
optimistic version and active flag; ``correspondence_group_members`` links
donors to groups, and a donor may be an active member of one group only (a
partial unique index). Neither table refers to payments. The app role may read,
add and change both tables, never delete. The donor history accepts the
"correspondence" action and the "correspondence_group" field. Probes insert as
the app role inside a transaction that is always rolled back.
"""

import allure
import pytest
from assertpy import assert_that, soft_assertions

from alma_spei_tests.constants import Privilege
from alma_spei_tests.db import DbQueries
from alma_spei_tests.steps import db_steps
from alma_spei_tests.testbase import BaseDbTest

GROUPS = "correspondence_groups"
MEMBERS = "correspondence_group_members"
COLUMNS = {
    GROUPS: {"mailing_header", "primary_donor_id", "version", "is_active", "created_by"},
    MEMBERS: {"group_id", "donor_id", "is_active"},
}
REFERENCES = {GROUPS: {"donors", "users"}, MEMBERS: {GROUPS, "donors"}}
#: Every privilege the grants test looks at.
ALL_PRIVILEGES = tuple(Privilege)
#: Groups and memberships change in place (a removed member is marked inactive).
GRANTS = {
    Privilege.SELECT: True,
    Privilege.INSERT: True,
    Privilege.UPDATE: True,
    Privilege.DELETE: False,
    Privilege.TRUNCATE: False,
}
#: A donor id that exists nowhere.
UNKNOWN_DONOR = "00000000-0000-4000-8000-000000000000"
ONE_ACTIVE_GROUP = "correspondence_group_members_active_donor"


@allure.feature("Correspondence groups: schema")
class TestCorrespondenceTables(BaseDbTest):
    @pytest.mark.parametrize("table", [GROUPS, MEMBERS])
    def test_the_migrations_create_the_group_tables(self, db: DbQueries, table: str):
        # 1. Read the table's columns and what it references
        # 2. Verification: the expected columns; groups reference donors and users,
        #    memberships their group and donor; nothing references payments
        with soft_assertions():
            assert_that(db_steps.read_columns(db, table)).described_as(
                f"{table} should have its columns"
            ).contains(*COLUMNS[table])
            assert_that(db_steps.read_foreign_key_targets(db, table)).described_as(
                f"{table} should not reference payments"
            ).is_equal_to(REFERENCES[table])

    @pytest.mark.parametrize("table", [GROUPS, MEMBERS])
    def test_the_app_role_may_change_but_never_delete(self, db: DbQueries, table: str):
        # 1. Read the app role's privileges on the table
        # 2. Verification: select, insert and update; no delete or truncate
        assert_that(db_steps.read_privileges(db, table, ALL_PRIVILEGES)).described_as(
            f"{table} grants of the app role"
        ).is_equal_to(GRANTS)

    def test_the_donor_history_accepts_group_changes(self, db: DbQueries, admin_id: str):
        # 1. Record a "correspondence" history event changing "correspondence_group"
        #    (rolled back)
        # 2. Verification: the history constraints accept it
        assert_that(
            db_steps.probe_donor_audit(db, admin_id, "correspondence", "correspondence_group")
        ).described_as("the history should accept a group change").is_none()


@allure.feature("Correspondence groups: schema")
class TestCorrespondenceConstraints(BaseDbTest):
    @pytest.mark.parametrize(
        "second_membership",
        [
            pytest.param(None, id="two-members"),
            pytest.param("other-group-inactive", id="inactive-elsewhere"),
        ],
    )
    def test_a_valid_group_is_accepted(
        self, db: DbQueries, admin_id: str, second_membership: str | None
    ):
        # 1. Record a group of two donors, optionally with the first one's inactive
        #    membership of another group (rolled back)
        # 2. Verification: nothing is rejected, so each negative probe tests one rule
        assert_that(
            db_steps.probe_correspondence_group(db, admin_id, second_membership=second_membership)
        ).described_as("a valid group should be accepted").is_none()

    @pytest.mark.parametrize(
        ("group", "second_membership", "constraint"),
        [
            pytest.param(
                {"mailing_header": "   "},
                None,
                "correspondence_groups_mailing_header_check",
                id="blank-header",
            ),
            pytest.param(
                {"version": 0}, None, "correspondence_groups_version_check", id="version-0"
            ),
            pytest.param(
                {"primary_donor_id": UNKNOWN_DONOR},
                None,
                "correspondence_groups_primary_donor_id_fkey",
                id="unknown-primary",
            ),
            pytest.param({}, "other-group", ONE_ACTIVE_GROUP, id="active-in-two-groups"),
            pytest.param(
                {}, "same-group", "correspondence_group_members_pkey", id="twice-in-one-group"
            ),
        ],
    )
    def test_a_group_breaking_one_rule_is_rejected(
        self,
        db: DbQueries,
        admin_id: str,
        group: dict,
        second_membership: str | None,
        constraint: str,
    ):
        # 1. Record a group that breaks one rule (rolled back)
        # 2. Verification: the database rejects it with that rule's constraint
        assert_that(
            db_steps.probe_correspondence_group(
                db, admin_id, group, second_membership=second_membership
            )
        ).described_as(f"the probe should violate {constraint}").is_equal_to(constraint)
