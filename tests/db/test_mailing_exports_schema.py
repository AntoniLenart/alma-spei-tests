"""Database tests for the mailing export history (migration 202612060003-mailing-exports).

The additive ``mailing_exports`` table records each generated mailing list: who
made it and when, the file format (CSV or XLSX), how many address rows it had,
and a versioned snapshot of the filters used. The snapshot is a JSON object of at
most 4096 bytes in its PostgreSQL text form. The history is append-only for the
app role, and the table refers to no donor or payment. Probes insert as the app
role inside a transaction that is always rolled back.
"""

import json

import allure
import pytest
from assertpy import assert_that, soft_assertions

from alma_spei_tests.constants import Privilege
from alma_spei_tests.db import DbQueries
from alma_spei_tests.steps import db_steps
from alma_spei_tests.testbase import BaseDbTest

MAILING_EXPORTS = "mailing_exports"
#: What an entry records besides its id.
COLUMNS = {
    "created_by",
    "created_at",
    "format",
    "row_count",
    "filter_schema_version",
    "filter_snapshot",
}
#: Every privilege the grants test looks at.
ALL_PRIVILEGES = tuple(Privilege)
#: The history may be read and added to, never changed or removed.
APPEND_ONLY_GRANTS = {
    Privilege.SELECT: True,
    Privilege.INSERT: True,
    Privilege.UPDATE: False,
    Privilege.DELETE: False,
    Privilege.TRUNCATE: False,
}
#: The largest filter snapshot, in bytes of its PostgreSQL text form.
SNAPSHOT_LIMIT_BYTES = 4096
#: A user id that exists nowhere.
UNKNOWN_USER = "00000000-0000-4000-8000-000000000000"
#: SQLSTATE of a NOT NULL violation (it names no constraint).
NOT_NULL_VIOLATION = "23502"

FORMAT_CHECK = "mailing_exports_format_check"
ROW_COUNT_CHECK = "mailing_exports_row_count_check"
SCHEMA_VERSION_CHECK = "mailing_exports_filter_schema_version_check"
SNAPSHOT_CHECK = "mailing_exports_filter_snapshot_check"
AUTHOR_FKEY = "mailing_exports_created_by_fkey"


def snapshot_of_bytes(size: int, *, letter: str = "x") -> str:
    """A one-key filter snapshot whose jsonb text form is ``size`` bytes long.

    PostgreSQL prints a jsonb object as ``{"q": "..."}``, like ``json.dumps``. With a
    two-byte ``letter`` (such as "ą") the size minus the 9-byte frame must be even.
    """
    frame = len(json.dumps({"q": ""}).encode())
    count, rest = divmod(size - frame, len(letter.encode()))
    assert not rest, f"{letter!r} cannot fill {size} bytes exactly"
    return json.dumps({"q": letter * count}, ensure_ascii=False)


@allure.feature("Mailing export history: schema")
class TestMailingExportTable(BaseDbTest):
    def test_the_migration_creates_the_history_table_with_its_columns(self, db: DbQueries):
        # 1. Read whether the history table exists and its columns
        # 2. Verification: it exists with the author, time, format, row count, filter
        #    schema version and filter snapshot
        with soft_assertions():
            assert_that(db_steps.read_tables_present(db, [MAILING_EXPORTS])).described_as(
                "the migration should create the mailing export history"
            ).is_equal_to({MAILING_EXPORTS: True})
            assert_that(db_steps.read_columns(db, MAILING_EXPORTS)).described_as(
                "an entry should record its author, time, format, size and filters"
            ).contains(*COLUMNS)

    def test_an_entry_refers_only_to_its_author(self, db: DbQueries):
        # 1. Read what the history table references and which triggers it fires
        # 2. Verification: only the user who made the export; no donor, no payment and no
        #    trigger that would change them
        with soft_assertions():
            assert_that(db_steps.read_foreign_key_targets(db, MAILING_EXPORTS)).described_as(
                "an entry should name its author and no donor or payment"
            ).is_equal_to({"users"})
            assert_that(db_steps.read_triggers(db, MAILING_EXPORTS)).described_as(
                "recording an export should change nothing else"
            ).is_empty()


@allure.feature("Mailing export history: schema")
class TestMailingExportConstraints(BaseDbTest):
    @pytest.mark.parametrize(
        "changes",
        [
            pytest.param({}, id="csv-empty"),
            pytest.param({"format": "xlsx", "row_count": 250}, id="xlsx"),
            pytest.param(
                {"filter_snapshot": snapshot_of_bytes(SNAPSHOT_LIMIT_BYTES)}, id="snapshot-4096"
            ),
            pytest.param(
                {"filter_snapshot": snapshot_of_bytes(SNAPSHOT_LIMIT_BYTES - 1, letter="ą")},
                id="snapshot-4095-two-byte-letters",
            ),
        ],
    )
    def test_a_valid_entry_is_accepted(self, db: DbQueries, admin_id: str, changes: dict):
        # 1. Record a valid entry: CSV with no rows, XLSX, or a snapshot of 4096 bytes, or
        #    just under with two-byte letters (rolled back)
        # 2. Verification: nothing is rejected, so each negative probe below tests one rule
        assert_that(db_steps.probe_mailing_export(db, admin_id, **changes)).described_as(
            f"an entry with {changes or 'the defaults'} should be accepted"
        ).is_none()

    @pytest.mark.parametrize(
        ("changes", "constraint"),
        [
            pytest.param({"format": "pdf"}, FORMAT_CHECK, id="other-format"),
            pytest.param({"format": "CSV"}, FORMAT_CHECK, id="upper-case-format"),
            pytest.param({"row_count": -1}, ROW_COUNT_CHECK, id="negative-rows"),
            pytest.param({"filter_schema_version": 0}, SCHEMA_VERSION_CHECK, id="version-0"),
            pytest.param({"filter_snapshot": "[]"}, SNAPSHOT_CHECK, id="array-snapshot"),
            pytest.param({"filter_snapshot": '"rok 2026"'}, SNAPSHOT_CHECK, id="text-snapshot"),
            pytest.param({"filter_snapshot": "null"}, SNAPSHOT_CHECK, id="json-null-snapshot"),
            pytest.param(
                {"filter_snapshot": snapshot_of_bytes(SNAPSHOT_LIMIT_BYTES + 1)},
                SNAPSHOT_CHECK,
                id="snapshot-4097",
            ),
            pytest.param(
                {"filter_snapshot": snapshot_of_bytes(SNAPSHOT_LIMIT_BYTES + 1, letter="ą")},
                SNAPSHOT_CHECK,
                id="snapshot-4097-bytes-of-2053-letters",
            ),
            pytest.param({"created_by": UNKNOWN_USER}, AUTHOR_FKEY, id="unknown-author"),
            pytest.param({"filter_snapshot": None}, NOT_NULL_VIOLATION, id="no-snapshot"),
            pytest.param({"format": None}, NOT_NULL_VIOLATION, id="no-format"),
        ],
    )
    def test_an_entry_breaking_one_rule_is_rejected(
        self, db: DbQueries, admin_id: str, changes: dict, constraint: str
    ):
        # 1. Record an entry that breaks one rule (rolled back)
        # 2. Verification: the database rejects it with that rule's constraint
        assert_that(db_steps.probe_mailing_export(db, admin_id, **changes)).described_as(
            f"an entry with {changes} should violate {constraint}"
        ).is_equal_to(constraint)


@allure.feature("Mailing export history: schema")
class TestMailingExportGrants(BaseDbTest):
    def test_the_history_is_append_only(self, db: DbQueries):
        # 1. Read the app role's privileges on the history table
        # 2. Verification: read and insert only; no update, delete or truncate
        assert_that(db_steps.read_privileges(db, MAILING_EXPORTS, ALL_PRIVILEGES)).described_as(
            "the mailing export history should be append-only for the app role"
        ).is_equal_to(APPEND_ONLY_GRANTS)
