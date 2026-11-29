"""API tests for merging duplicate donors and archiving a profile (tasks 69-70, PBI-8).

``POST /api/donors/:id/merge`` merges the source profile ``:id`` into a target:
the staff member picks the source's or the target's value for every field in
which the two differ, and the merge archives the source, updates the target and
moves every payment of the source to it, unchanged, in one transaction. Both
profiles stay in the catalogue with their history. ``POST /api/donors/:id/archive``
takes a profile out of the active list and leaves its payments with it. Both
need the profiles' current versions and refuse archived profiles.

The source donor gets two payments from a committed import (``committed_import``).
"""

import uuid
from http import HTTPStatus
from typing import Any

import allure
import pytest
from assertpy import assert_that, soft_assertions

from alma_spei_tests.assertions import assert_error, assert_status
from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.config import Settings
from alma_spei_tests.constants import (
    MERGE_FIELDS,
    ApiErrorPayload,
    AuditAction,
    DonorStatusFilter,
    MergeChoice,
    UndoConflict,
)
from alma_spei_tests.data import DonorFactory, new_donor_profile
from alma_spei_tests.steps import donors_steps, execution_steps
from alma_spei_tests.steps.execution_steps import CommittedImport
from alma_spei_tests.testbase import BaseApiTest

#: The payments the source donor received from ``committed_import``.
SOURCE_PAYMENTS = 2
#: A profile's version before and after one change.
FIRST_VERSION = 1
#: The profile flag a merge or an archive turns off.
IS_ACTIVE = "is-active"


@pytest.fixture
def target(donor_factory: DonorFactory, tag: str) -> dict[str, Any]:
    """Another active donor of this test, without payments: the profile that stays."""
    return donor_factory(new_donor_profile(tag=f"{tag}-cel"))


@allure.feature("Donor merge and archive")
class TestDonorMerge(BaseApiTest):
    def test_a_merge_moves_every_payment_unchanged_and_archives_the_source(
        self,
        api: AlmaSpeiApi,
        committed_import: CommittedImport,
        donor: dict[str, Any],
        target: dict[str, Any],
    ):
        # 1. Read the source donor's two imported payments
        # 2. Merge the source into the target, keeping the target's values
        # 3. Verification: 200 with both payments moved; the source is archived and keeps
        #    no payments; the target is active and holds exactly the source's payments, with
        #    the same ids, amounts, currencies and dates
        before = donors_steps.get_donor(api, donor["id"]).json()["donations"]
        merged = donors_steps.merge_donors(
            api, donor, target, choose(donor, target, MergeChoice.TARGET)
        )
        source_card = donors_steps.get_donor(api, donor["id"]).json()
        target_card = donors_steps.get_donor(api, target["id"]).json()
        with soft_assertions():
            assert_that(merged["moved-donations"]).described_as(
                "the merge should move both payments of the source"
            ).is_equal_to(SOURCE_PAYMENTS)
            assert_that(
                (source_card["donor"][IS_ACTIVE], source_card["donations-total"])
            ).described_as("the source should be archived and keep no payments").is_equal_to(
                (False, 0)
            )
            assert_that(target_card["donor"][IS_ACTIVE]).described_as(
                "the target should stay active"
            ).is_true()
            assert_that(sorted(target_card["donations"], key=by_id)).described_as(
                "the target should hold the source's payments, unchanged"
            ).is_equal_to(sorted(before, key=by_id))

    def test_the_target_keeps_the_chosen_value_of_each_differing_field(
        self, api: AlmaSpeiApi, donor: dict[str, Any], target: dict[str, Any]
    ):
        # 1. Merge the source into the target, taking the source's name and the target's
        #    other values
        # 2. Verification: the target has the source's name and its own other fields, at
        #    the next version; the source is archived at its next version
        differing = differing_fields(donor, target)
        choices = choose(donor, target, MergeChoice.TARGET) | {"name": MergeChoice.SOURCE}
        merged = donors_steps.merge_donors(api, donor, target, choices)
        expected = {f: target[f] for f in differing} | {"name": donor["name"]}
        with soft_assertions():
            assert_that({f: merged["target"][f] for f in differing}).described_as(
                "the target should keep the chosen value of every differing field"
            ).is_equal_to(expected)
            assert_that(merged["target"]["version"]).described_as(
                "the merge should change the target's version"
            ).is_equal_to(target["version"] + 1)
            assert_that((merged["source"][IS_ACTIVE], merged["source"]["version"])).described_as(
                "the source should be archived at its next version"
            ).is_equal_to((False, donor["version"] + 1))

    def test_the_merge_is_recorded_in_both_histories(
        self,
        api: AlmaSpeiApi,
        settings: Settings,
        donor: dict[str, Any],
        target: dict[str, Any],
    ):
        # 1. Merge the source into the target, taking the source's name
        # 2. Read both change histories
        # 3. Verification: each has a "merge" entry by the administrator; the source's
        #    records that it became inactive, the target's records the name it took
        choices = choose(donor, target, MergeChoice.TARGET) | {"name": MergeChoice.SOURCE}
        donors_steps.merge_donors(api, donor, target, choices)
        source_event = latest_event(api, donor["id"])
        target_event = latest_event(api, target["id"])
        with soft_assertions():
            for event in (source_event, target_event):
                assert_that((event["action"], event["actor-name"])).described_as(
                    "a merge should be recorded with who made it"
                ).is_equal_to((AuditAction.MERGE, settings.admin_display_name))
            assert_that(change_of(source_event, IS_ACTIVE)).described_as(
                "the source's history should record that it was archived"
            ).is_equal_to((True, False))
            assert_that(change_of(target_event, "name")).described_as(
                "the target's history should record the name it took over"
            ).is_equal_to((target["name"], donor["name"]))

    def test_every_differing_field_needs_a_choice(
        self, api: AlmaSpeiApi, donor: dict[str, Any], target: dict[str, Any]
    ):
        # 1. Merge without a choice for the name, then with an extra choice for a field
        #    both profiles share
        # 2. Verification: both are refused with the Polish field-choice message and
        #    neither profile changes
        choices = choose(donor, target, MergeChoice.TARGET)
        missing = {f: c for f, c in choices.items() if f != "name"}
        same = next(f for f in MERGE_FIELDS if f not in choices)
        extra = choices | {same: MergeChoice.SOURCE}
        for wrong in (missing, extra):
            response = donors_steps.request_merge(
                api, donor["id"], donors_steps.merge_payload(donor, target, wrong)
            )
            assert_error(response, HTTPStatus.BAD_REQUEST, ApiErrorPayload.MERGE_FIELD_CHOICES)
        assert_unchanged(api, donor, target)

    def test_a_donor_cannot_be_merged_into_itself(self, api: AlmaSpeiApi, donor: dict[str, Any]):
        # 1. Merge a donor into itself
        # 2. Verification: refused, and the donor stays active
        response = donors_steps.request_merge(
            api, donor["id"], donors_steps.merge_payload(donor, donor, {})
        )
        assert_error(response, HTTPStatus.BAD_REQUEST, ApiErrorPayload.SAME_DONOR)
        assert_unchanged(api, donor)

    @pytest.mark.parametrize("stale", ["source-version", "target-version"])
    def test_an_outdated_version_of_either_profile_is_refused(
        self, api: AlmaSpeiApi, donor: dict[str, Any], target: dict[str, Any], stale: str
    ):
        # 1. Merge with an outdated version of the source or of the target
        # 2. Verification: 409 stale profile, and neither profile changes
        payload = donors_steps.merge_payload(
            donor, target, choose(donor, target, MergeChoice.TARGET)
        )
        payload[stale] = FIRST_VERSION + 1
        response = donors_steps.request_merge(api, donor["id"], payload)
        assert_error(response, HTTPStatus.CONFLICT, ApiErrorPayload.STALE_MERGED_DONOR)
        assert_unchanged(api, donor, target)

    def test_an_archived_profile_cannot_take_part_in_a_merge(
        self, api: AlmaSpeiApi, donor: dict[str, Any], target: dict[str, Any]
    ):
        # 1. Archive the target
        # 2. Merge the source into it
        # 3. Verification: 409 archived profile, and the source stays active
        archived = donors_steps.request_archive(api, target["id"], target["version"]).json()
        response = donors_steps.request_merge(
            api,
            donor["id"],
            donors_steps.merge_payload(
                donor, archived["donor"], choose(donor, target, MergeChoice.TARGET)
            ),
        )
        assert_error(response, HTTPStatus.CONFLICT, ApiErrorPayload.ARCHIVED_DONOR)
        assert_unchanged(api, donor)

    @pytest.mark.parametrize("source_id", [str(uuid.uuid4()), "not-a-uuid"])
    def test_an_unknown_source_is_not_found(
        self, api: AlmaSpeiApi, target: dict[str, Any], source_id: str
    ):
        # 1. Merge a donor that does not exist (or a malformed id) into the target
        # 2. Verification: 404 with the Polish donor message
        payload = donors_steps.merge_payload(
            {"version": FIRST_VERSION}, target, {"name": MergeChoice.TARGET}
        )
        response = donors_steps.request_merge(api, source_id, payload)
        assert_error(response, HTTPStatus.NOT_FOUND, ApiErrorPayload.DONOR_NOT_FOUND)

    def test_merging_payments_of_the_latest_import_blocks_its_undo(
        self,
        api: AlmaSpeiApi,
        committed_import: CommittedImport,
        donor: dict[str, Any],
        target: dict[str, Any],
    ):
        # 1. Merge the donor whose payments came from the latest import into the target
        # 2. Read the import's undo eligibility
        # 3. Verification: the undo is blocked: the archived donor changed and each moved
        #    payment changed since the import
        donors_steps.merge_donors(api, donor, target, choose(donor, target, MergeChoice.TARGET))
        eligibility = execution_steps.read_undo_eligibility(api, committed_import.batch_id).json()
        blockers = [b["code"] for b in eligibility.get("blockers", [])]
        with soft_assertions():
            assert_that(blockers).described_as(
                "the merged donor should block undoing its import"
            ).contains(UndoConflict.CHANGED_DONOR)
            assert_that(blockers.count(UndoConflict.CHANGED_PAYMENT)).described_as(
                "every moved payment should block undoing its import"
            ).is_equal_to(SOURCE_PAYMENTS)


@allure.feature("Donor merge and archive")
class TestDonorArchive(BaseApiTest):
    def test_archive_hides_the_profile_and_keeps_its_payments(
        self,
        api: AlmaSpeiApi,
        committed_import: CommittedImport,
        donor: dict[str, Any],
        tag: str,
    ):
        # 1. Archive the donor with two imported payments
        # 2. List active and archived donors, and open its card
        # 3. Verification: 200 with the profile inactive; it leaves the default list and
        #    appears among the archived ones; its card still shows both payments
        response = donors_steps.request_archive(api, donor["id"], donor["version"])
        card = donors_steps.get_donor(api, donor["id"]).json()
        with soft_assertions():
            assert_status(response, HTTPStatus.OK, "archiving a donor")
            assert_that(response.json()["donor"][IS_ACTIVE]).described_as(
                "the archived profile should be inactive"
            ).is_false()
            assert_that(donors_steps.list_tagged(api, tag)).described_as(
                "the archived profile should leave the default list of active donors"
            ).is_empty()
            assert_that(
                [
                    d["id"]
                    for d in donors_steps.list_tagged(api, tag, status=DonorStatusFilter.ARCHIVED)
                ]
            ).described_as("the profile should be listed among the archived ones").contains(
                donor["id"]
            )
            assert_that(card["donations-total"]).described_as(
                "the archived profile should keep its payments"
            ).is_equal_to(SOURCE_PAYMENTS)

    def test_archive_is_recorded_in_the_history(
        self, api: AlmaSpeiApi, settings: Settings, donor: dict[str, Any]
    ):
        # 1. Archive the donor
        # 2. Read its change history
        # 3. Verification: an "archive" entry by the administrator recording that the
        #    profile became inactive
        donors_steps.request_archive(api, donor["id"], donor["version"])
        event = latest_event(api, donor["id"])
        with soft_assertions():
            assert_that((event["action"], event["actor-name"])).described_as(
                "the archive should be recorded with who made it"
            ).is_equal_to((AuditAction.ARCHIVE, settings.admin_display_name))
            assert_that(change_of(event, IS_ACTIVE)).described_as(
                "the history should record that the profile became inactive"
            ).is_equal_to((True, False))

    def test_archive_needs_the_current_version(self, api: AlmaSpeiApi, donor: dict[str, Any]):
        # 1. Archive the donor naming an outdated version
        # 2. Verification: 409 stale profile, and the donor stays active
        response = donors_steps.request_archive(api, donor["id"], donor["version"] + 1)
        assert_error(response, HTTPStatus.CONFLICT, ApiErrorPayload.STALE_MERGED_DONOR)
        assert_unchanged(api, donor)

    def test_an_archived_profile_cannot_be_archived_again(
        self, api: AlmaSpeiApi, donor: dict[str, Any]
    ):
        # 1. Archive the donor, then archive it again at its new version
        # 2. Verification: the second archive is refused as an archived profile
        archived = donors_steps.request_archive(api, donor["id"], donor["version"]).json()
        response = donors_steps.request_archive(api, donor["id"], archived["donor"]["version"])
        assert_error(response, HTTPStatus.CONFLICT, ApiErrorPayload.ARCHIVED_DONOR)


# --- file-local helpers ------------------------------------------------------------
def differing_fields(source: dict[str, Any], target: dict[str, Any]) -> list[str]:
    """The profile fields in which the two donors differ (each needs a choice)."""
    return [f for f in MERGE_FIELDS if source.get(f) != target.get(f)]


def choose(source: dict[str, Any], target: dict[str, Any], choice: str) -> dict[str, str]:
    """The same choice for every differing field."""
    return dict.fromkeys(differing_fields(source, target), choice)


def by_id(item: dict[str, Any]) -> str:
    return item["id"]


def latest_event(api: AlmaSpeiApi, donor_id: str) -> dict[str, Any]:
    return donors_steps.get_history(api, donor_id).json()["events"][0]


def change_of(event: dict[str, Any], field: str) -> tuple[Any, Any] | None:
    """The (before, after) values of one field in an audit event, if it changed."""
    return next(((c["before"], c["after"]) for c in event["changes"] if c["field"] == field), None)


def assert_unchanged(api: AlmaSpeiApi, *donors: dict[str, Any]):
    """Each donor still has the version and the active flag it had before."""
    with soft_assertions():
        for donor in donors:
            current = donors_steps.get_donor(api, donor["id"]).json()["donor"]
            assert_that((current["version"], current[IS_ACTIVE])).described_as(
                f"donor {donor['name']} should be unchanged"
            ).is_equal_to((donor["version"], donor[IS_ACTIVE]))
