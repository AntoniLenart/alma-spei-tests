"""API tests for correspondence groups (PBI-9: the service and its HTTP routes).

Donors who live together can be grouped for one shared mailing: the group has a
mailing header, a primary recipient among its members and an optimistic version.
``POST /api/correspondence-groups`` creates a group of at least two active donors,
``PUT /api/correspondence-groups/:id`` replaces its header, primary recipient and
members, and ``POST /api/correspondence-groups/:id/dissolve`` ends it; the last two
need the current version. ``GET /api/donors/:id/correspondence-group`` returns a
donor's active group with its members. A donor is an active member of one group
at most. A group never joins or moves payments; each member keeps its own.

Archiving a member removes it; the group dissolves when fewer than two members
remain or its primary recipient is archived. A merge keeps one membership in the
same group, hands the source's membership (and primary role) to an ungrouped
target, and is refused for profiles of two different groups.

Every change is recorded in each affected member's history as a "correspondence"
event. Every request needs the CSRF header, reads included.
"""

from http import HTTPStatus
from typing import Any

import allure
import pytest
from assertpy import assert_that, soft_assertions

from alma_spei_tests.assertions import (
    assert_error,
    assert_error_includes,
    assert_security_headers,
)
from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.constants import (
    MERGE_FIELDS,
    ApiErrorPayload,
    AuditAction,
    FieldErrorCode,
    GroupMessages,
    Header,
    MergeChoice,
)
from alma_spei_tests.data import DonorFactory, new_donor_profile, new_household
from alma_spei_tests.db import DbQueries
from alma_spei_tests.http import HeaderOverrides
from alma_spei_tests.steps import correspondence_steps, db_steps, donors_steps
from alma_spei_tests.steps.correspondence_steps import group_payload
from alma_spei_tests.steps.execution_steps import CommittedImport
from alma_spei_tests.testbase import BaseApiTest

#: A group's version when it is created.
FIRST_VERSION = 1
#: The history field of a group change.
GROUP_FIELD = "correspondence-group"
#: An id of no donor and no group.
UNKNOWN_ID = "00000000-0000-4000-8000-000000000000"
#: The payments ``committed_import`` gives the ``donor`` fixture.
DONOR_PAYMENTS = 2
#: The refusal of a primary recipient who is not a member of the group.
PRIMARY_OUTSIDE_ERROR = {
    "field": ["primary-donor-id"],
    "code": FieldErrorCode.INVALID,
    "message": GroupMessages.PRIMARY,
}

Donor = dict[str, Any]


@pytest.fixture
def household(donor_factory: DonorFactory, tag: str) -> list[Donor]:
    """Three active donors of this test living at the same address."""
    return [donor_factory(profile) for profile in new_household(tag, 3)]


@pytest.fixture
def neighbours(donor_factory: DonorFactory, tag: str) -> list[Donor]:
    """Two more active donors living together at another address."""
    return [donor_factory(profile) for profile in new_household(f"{tag}-obok", 2)]


def header_of(tag: str) -> str:
    return f"Państwo {tag}"


@allure.feature("Correspondence groups")
class TestGroupLifecycle(BaseApiTest):
    def test_a_group_is_created_with_its_header_primary_recipient_and_members(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Group two donors of a household, the first as the primary recipient
        # 2. Verification: 201 with an active group at its first version, carrying the
        #    header, the primary recipient and both members
        first, second, _ = household
        response = correspondence_steps.request_create(
            api, group_payload(header_of(tag), first, [first, second])
        )
        assert_that(response.status_code).described_as(
            f"the group should be created (body: {response.text[:300]})"
        ).is_equal_to(HTTPStatus.CREATED)
        group = response.json()["group"]
        with soft_assertions():
            assert_that(
                (group["mailing-header"], group["primary-donor-id"], group["is-active"])
            ).described_as("the group should keep its header and primary recipient").is_equal_to(
                (header_of(tag), first["id"], True)
            )
            assert_that(sorted(group["member-ids"])).described_as(
                "the group should hold both members"
            ).is_equal_to(ids(first, second))
            assert_that(group["version"]).described_as(
                "a new group should be at its first version"
            ).is_equal_to(FIRST_VERSION)

    def test_each_member_sees_the_group_and_its_members(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Group two donors of a household
        # 2. Read the group of each member and of the third, ungrouped donor
        # 3. Verification: both members see the same group with both profiles; the third
        #    donor has no group and no members
        first, second, third = household
        group = correspondence_steps.create_group(api, header_of(tag), first, [first, second])
        with soft_assertions():
            for member in (first, second):
                seen = correspondence_steps.donor_group(api, member["id"])
                assert_that(
                    (seen["group"]["id"], sorted(m["id"] for m in seen["members"]))
                ).described_as(
                    f"{member['name']} should see the group and both members"
                ).is_equal_to((group["id"], ids(first, second)))
            assert_that(correspondence_steps.donor_group(api, third["id"])).described_as(
                "a donor outside any group should have no group"
            ).is_equal_to({"group": None, "members": []})

    def test_an_update_changes_the_header_primary_recipient_and_members(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Group two donors of a household
        # 2. Update it: add the third donor, make the second primary, change the header
        # 3. Verification: 200 at the next version with the new header, primary recipient
        #    and all three members
        first, second, third = household
        group = correspondence_steps.create_group(api, header_of(tag), first, [first, second])
        payload = group_payload(f"Rodzina {tag}", second, household, version=group["version"])
        response = correspondence_steps.request_update(api, group["id"], payload)
        assert_that(response.status_code).described_as(
            f"the update should be accepted (body: {response.text[:300]})"
        ).is_equal_to(HTTPStatus.OK)
        updated = response.json()["group"]
        with soft_assertions():
            assert_that(
                (updated["mailing-header"], updated["primary-donor-id"], updated["version"])
            ).described_as(
                "the group should take the new header and primary recipient"
            ).is_equal_to((f"Rodzina {tag}", second["id"], group["version"] + 1))
            assert_that(sorted(updated["member-ids"])).described_as(
                "the group should hold all three members"
            ).is_equal_to(ids(first, second, third))

    def test_an_update_that_changes_nothing_keeps_the_version(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Group two donors of a household
        # 2. Send an update with the same header, primary recipient and members
        # 3. Verification: 200 and the version is unchanged
        first, second, _ = household
        group = correspondence_steps.create_group(api, header_of(tag), first, [first, second])
        payload = group_payload(header_of(tag), first, [second, first], version=group["version"])
        response = correspondence_steps.request_update(api, group["id"], payload)
        with soft_assertions():
            assert_that(response.status_code).described_as(
                "an unchanged update should be accepted"
            ).is_equal_to(HTTPStatus.OK)
            assert_that(response.json()["group"]["version"]).described_as(
                "nothing changed, so the version should stay"
            ).is_equal_to(group["version"])

    def test_a_member_left_out_of_an_update_leaves_the_group(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Group the whole household
        # 2. Update it without the third donor
        # 3. Verification: the third donor has no group any more; the others keep it
        first, second, third = household
        group = correspondence_steps.create_group(api, header_of(tag), first, household)
        payload = group_payload(header_of(tag), first, [first, second], version=group["version"])
        response = correspondence_steps.request_update(api, group["id"], payload)
        with soft_assertions():
            assert_that(response.status_code).described_as("the update").is_equal_to(HTTPStatus.OK)
            assert_that(correspondence_steps.donor_group(api, third["id"])["group"]).described_as(
                "the donor left out should no longer be in the group"
            ).is_none()
            assert_that(
                correspondence_steps.donor_group(api, first["id"])["group"]["id"]
            ).described_as("the remaining members should keep the group").is_equal_to(group["id"])

    def test_a_dissolved_group_frees_its_members(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Group two donors of a household
        # 2. Dissolve the group
        # 3. Group the same two donors again
        # 4. Verification: the dissolved group is inactive with no members; the donors had
        #    no group in between and can form a new one
        first, second, _ = household
        group = correspondence_steps.create_group(api, header_of(tag), first, [first, second])
        response = correspondence_steps.request_dissolve(api, group["id"], group["version"])
        between = correspondence_steps.donor_group(api, first["id"])
        again = correspondence_steps.request_create(
            api, group_payload(header_of(tag), second, [first, second])
        )
        with soft_assertions():
            assert_that(response.status_code).described_as("the dissolution").is_equal_to(
                HTTPStatus.OK
            )
            dissolved = response.json()["group"]
            assert_that((dissolved["is-active"], dissolved["member-ids"])).described_as(
                "a dissolved group should be inactive and empty"
            ).is_equal_to((False, []))
            assert_that(between).described_as(
                "a member of a dissolved group should have no group"
            ).is_equal_to({"group": None, "members": []})
            assert_that(again.status_code).described_as(
                "the freed donors should be able to form a new group"
            ).is_equal_to(HTTPStatus.CREATED)

    def test_a_dissolved_group_cannot_be_changed_or_dissolved_again(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Group two donors of a household and dissolve the group
        # 2. Update it, then dissolve it again, at its latest version
        # 3. Verification: both answer 404 group not found
        first, second, _ = household
        group = correspondence_steps.create_group(api, header_of(tag), first, [first, second])
        dissolved = correspondence_steps.request_dissolve(api, group["id"], group["version"])
        version = dissolved.json()["group"]["version"]
        payload = group_payload(header_of(tag), first, [first, second], version=version)
        with soft_assertions():
            assert_error(
                correspondence_steps.request_update(api, group["id"], payload),
                HTTPStatus.NOT_FOUND,
                ApiErrorPayload.GROUP_NOT_FOUND,
            )
            assert_error(
                correspondence_steps.request_dissolve(api, group["id"], version),
                HTTPStatus.NOT_FOUND,
                ApiErrorPayload.GROUP_NOT_FOUND,
            )

    def test_staff_without_account_rights_can_manage_groups(
        self, staff_api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. As a staff member (password changed, no account management), group two donors
        # 2. Read the group of one member
        # 3. Verification: the group is created and readable
        first, second, _ = household
        response = correspondence_steps.request_create(
            staff_api, group_payload(header_of(tag), first, [first, second])
        )
        with soft_assertions():
            assert_that(response.status_code).described_as(
                f"staff should be able to create a group (body: {response.text[:200]})"
            ).is_equal_to(HTTPStatus.CREATED)
            assert_that(
                correspondence_steps.request_donor_group(staff_api, first["id"]).status_code
            ).described_as("staff should be able to read a group").is_equal_to(HTTPStatus.OK)


@allure.feature("Correspondence groups")
class TestGroupValidation(BaseApiTest):
    @pytest.mark.parametrize(
        ("case", "message"),
        [
            pytest.param("one-member", GroupMessages.MEMBERS, id="one-member"),
            pytest.param("same-member-twice", GroupMessages.MEMBERS, id="same-member-twice"),
            pytest.param("same-member-other-case", GroupMessages.MEMBERS, id="same-member-case"),
            pytest.param("blank-header", GroupMessages.MAILING_HEADER, id="blank-header"),
            pytest.param("long-header", GroupMessages.MAILING_HEADER, id="header-501"),
            pytest.param("primary-outside", GroupMessages.PRIMARY, id="primary-outside-group"),
            pytest.param("unknown-field", GroupMessages.UNKNOWN_FIELD, id="unknown-field"),
        ],
    )
    def test_an_invalid_group_is_refused_with_its_reason(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str, case: str, message: str
    ):
        # 1. Submit a group that breaks one rule
        # 2. Verification: 400 with the group validation payload naming the reason in
        #    Polish; no group is created
        first, second, third = household
        payload = invalid_group(case, tag, first, second, third)
        response = correspondence_steps.request_create(api, payload)
        with soft_assertions():
            assert_error_includes(
                response, HTTPStatus.BAD_REQUEST, ApiErrorPayload.GROUP_VALIDATION
            )
            assert_that(error_messages(response.json())).described_as(
                f"the refusal of {case} should explain it"
            ).contains(message)
            assert_that(correspondence_steps.donor_group(api, first["id"])["group"]).described_as(
                "a refused group should not exist"
            ).is_none()

    def test_a_primary_recipient_outside_the_group_is_refused_on_its_own_field(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Group two donors with the third, who is not a member, as primary recipient
        # 2. Verification: 400 group validation with a single error, on the primary
        #    recipient field and with its message (not the generic form error); no
        #    group is created
        first, second, third = household
        payload = invalid_group("primary-outside", tag, first, second, third)
        response = correspondence_steps.request_create(api, payload)
        with soft_assertions():
            assert_error_includes(
                response, HTTPStatus.BAD_REQUEST, ApiErrorPayload.GROUP_VALIDATION
            )
            assert_that(response.json().get("errors")).described_as(
                "the refusal should name the primary recipient field"
            ).is_equal_to([PRIMARY_OUTSIDE_ERROR])
            assert_that(correspondence_steps.donor_group(api, first["id"])["group"]).described_as(
                "a refused group should not exist"
            ).is_none()

    def test_an_update_to_a_primary_recipient_outside_the_group_is_refused(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Group two donors of a household
        # 2. Update it with the third donor, who is not a member, as primary recipient
        # 3. Verification: 400 group validation on the primary recipient field; the
        #    group keeps its primary recipient and version
        first, second, third = household
        group = correspondence_steps.create_group(api, header_of(tag), first, [first, second])
        payload = group_payload(header_of(tag), third, [first, second], version=group["version"])
        response = correspondence_steps.request_update(api, group["id"], payload)
        kept = correspondence_steps.donor_group(api, first["id"])["group"]
        with soft_assertions():
            assert_error_includes(
                response, HTTPStatus.BAD_REQUEST, ApiErrorPayload.GROUP_VALIDATION
            )
            assert_that(response.json().get("errors")).described_as(
                "the refusal should name the primary recipient field"
            ).is_equal_to([PRIMARY_OUTSIDE_ERROR])
            assert_that((kept["primary-donor-id"], kept["version"])).described_as(
                "a refused update should leave the group as it was"
            ).is_equal_to((first["id"], group["version"]))

    def test_a_header_of_500_characters_is_accepted(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Group two donors under a header of exactly 500 characters
        # 2. Verification: 201 and the header is kept whole
        first, second, _ = household
        header = header_of(tag).ljust(GroupMessages.MAILING_HEADER_LIMIT, "x")
        response = correspondence_steps.request_create(
            api, group_payload(header, first, [first, second])
        )
        with soft_assertions():
            assert_that(response.status_code).described_as("a 500-character header").is_equal_to(
                HTTPStatus.CREATED
            )
            assert_that(response.json()["group"]["mailing-header"]).described_as(
                "the header should be kept whole"
            ).is_equal_to(header)

    def test_an_update_needs_the_version(self, api: AlmaSpeiApi, household: list[Donor], tag: str):
        # 1. Group two donors, then update the group without a version
        # 2. Verification: 400 asking to refresh the group
        first, second, _ = household
        group = correspondence_steps.create_group(api, header_of(tag), first, [first, second])
        response = correspondence_steps.request_update(
            api, group["id"], group_payload(header_of(tag), second, [first, second])
        )
        with soft_assertions():
            assert_error_includes(
                response, HTTPStatus.BAD_REQUEST, ApiErrorPayload.GROUP_VALIDATION
            )
            assert_that(error_messages(response.json())).described_as(
                "a missing version should ask for fresh data"
            ).contains(GroupMessages.VERSION)

    def test_a_mutation_with_query_parameters_is_refused(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Submit a valid group with a query parameter
        # 2. Verification: 400 invalid group parameters; no group is created
        first, second, _ = household
        response = correspondence_steps.request_create(
            api, group_payload(header_of(tag), first, [first, second]), params={"limit": 1}
        )
        with soft_assertions():
            assert_error(response, HTTPStatus.BAD_REQUEST, ApiErrorPayload.GROUP_PARAMETERS)
            assert_that(correspondence_steps.donor_group(api, first["id"])["group"]).described_as(
                "a refused group should not exist"
            ).is_none()


@allure.feature("Correspondence groups")
class TestGroupConflicts(BaseApiTest):
    def test_an_archived_donor_cannot_join_a_group(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Archive one donor of a household
        # 2. Group it with another donor
        # 3. Verification: 409 the donor does not exist or is archived
        first, second, _ = household
        donors_steps.request_archive(api, second["id"], second["version"])
        response = correspondence_steps.request_create(
            api, group_payload(header_of(tag), first, [first, second])
        )
        assert_error(response, HTTPStatus.CONFLICT, ApiErrorPayload.GROUP_INACTIVE_MEMBER)

    def test_an_unknown_donor_cannot_join_a_group(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Group a donor with an id that belongs to no donor
        # 2. Verification: 409 the donor does not exist or is archived
        first = household[0]
        payload = group_payload(header_of(tag), first, [first, {"id": UNKNOWN_ID}])
        response = correspondence_steps.request_create(api, payload)
        assert_error(response, HTTPStatus.CONFLICT, ApiErrorPayload.GROUP_INACTIVE_MEMBER)

    def test_a_donor_belongs_to_one_group_at_most(
        self, api: AlmaSpeiApi, household: list[Donor], neighbours: list[Donor], tag: str
    ):
        # 1. Group two donors of a household
        # 2. Group one of them with a neighbour, then add it to the neighbours' group
        # 3. Verification: both are refused with 409 membership conflict
        first, second, _ = household
        correspondence_steps.create_group(api, header_of(tag), first, [first, second])
        neighbour, other = neighbours
        theirs = correspondence_steps.create_group(api, f"Sąsiedzi {tag}", neighbour, neighbours)
        joined = group_payload(
            f"Sąsiedzi {tag}", neighbour, [neighbour, other, second], version=theirs["version"]
        )
        with soft_assertions():
            assert_error(
                correspondence_steps.request_create(
                    api, group_payload(header_of(tag), second, [second, neighbour])
                ),
                HTTPStatus.CONFLICT,
                ApiErrorPayload.MEMBERSHIP_CONFLICT,
            )
            assert_error(
                correspondence_steps.request_update(api, theirs["id"], joined),
                HTTPStatus.CONFLICT,
                ApiErrorPayload.MEMBERSHIP_CONFLICT,
            )

    def test_an_outdated_version_is_refused(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Group two donors and update the header once
        # 2. Update and dissolve the group at its first version
        # 3. Verification: both are refused with 409 stale group; the group keeps the
        #    first update
        first, second, _ = household
        group = correspondence_steps.create_group(api, header_of(tag), first, [first, second])
        renamed = group_payload(f"Nowy {tag}", first, [first, second], version=group["version"])
        correspondence_steps.request_update(api, group["id"], renamed)
        stale = group_payload(f"Stary {tag}", second, [first, second], version=group["version"])
        with soft_assertions():
            assert_error(
                correspondence_steps.request_update(api, group["id"], stale),
                HTTPStatus.CONFLICT,
                ApiErrorPayload.STALE_GROUP,
            )
            assert_error(
                correspondence_steps.request_dissolve(api, group["id"], group["version"]),
                HTTPStatus.CONFLICT,
                ApiErrorPayload.STALE_GROUP,
            )
            current = correspondence_steps.donor_group(api, first["id"])["group"]
            assert_that(current["mailing-header"]).described_as(
                "the refused writes should change nothing"
            ).is_equal_to(f"Nowy {tag}")

    @pytest.mark.parametrize("group_id", [UNKNOWN_ID, "nie-ma-takiej-grupy"])
    def test_an_unknown_group_is_not_found(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str, group_id: str
    ):
        # 1. Update and dissolve a group that does not exist (an unknown or malformed id)
        # 2. Verification: both answer 404 group not found
        first, second, _ = household
        payload = group_payload(header_of(tag), first, [first, second], version=FIRST_VERSION)
        with soft_assertions():
            assert_error(
                correspondence_steps.request_update(api, group_id, payload),
                HTTPStatus.NOT_FOUND,
                ApiErrorPayload.GROUP_NOT_FOUND,
            )
            assert_error(
                correspondence_steps.request_dissolve(api, group_id, FIRST_VERSION),
                HTTPStatus.NOT_FOUND,
                ApiErrorPayload.GROUP_NOT_FOUND,
            )

    def test_the_group_of_an_unknown_donor_is_not_found(self, api: AlmaSpeiApi):
        # 1. Read the group of a donor that does not exist
        # 2. Verification: 404 donor not found
        response = correspondence_steps.request_donor_group(api, UNKNOWN_ID)
        assert_error(response, HTTPStatus.NOT_FOUND, ApiErrorPayload.DONOR_NOT_FOUND)


@allure.feature("Correspondence groups")
class TestArchiveAndMerge(BaseApiTest):
    def test_archiving_a_member_removes_it_from_a_group_of_three(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Group the whole household with the first donor as primary recipient
        # 2. Archive the third donor
        # 3. Verification: the group goes on with the first two at its next version
        first, second, third = household
        group = correspondence_steps.create_group(api, header_of(tag), first, household)
        donors_steps.request_archive(api, third["id"], third["version"])
        current = correspondence_steps.donor_group(api, first["id"])["group"]
        with soft_assertions():
            assert_that(sorted(current["member-ids"])).described_as(
                "the archived donor should leave the group"
            ).is_equal_to(ids(first, second))
            assert_that(current["version"]).described_as(
                "the change should bump the group's version"
            ).is_equal_to(group["version"] + 1)

    def test_archiving_one_of_two_members_dissolves_the_group(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Group two donors, the first as primary recipient
        # 2. Archive the second
        # 3. Verification: the first donor has no group any more
        first, second, _ = household
        correspondence_steps.create_group(api, header_of(tag), first, [first, second])
        donors_steps.request_archive(api, second["id"], second["version"])
        assert_that(correspondence_steps.donor_group(api, first["id"])).described_as(
            "a group left with one member should dissolve"
        ).is_equal_to({"group": None, "members": []})

    def test_archiving_the_primary_recipient_dissolves_the_group(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Group the whole household with the first donor as primary recipient
        # 2. Archive the first donor
        # 3. Verification: the two others have no group any more
        first, second, third = household
        correspondence_steps.create_group(api, header_of(tag), first, household)
        donors_steps.request_archive(api, first["id"], first["version"])
        with soft_assertions():
            for member in (second, third):
                assert_that(
                    correspondence_steps.donor_group(api, member["id"])["group"]
                ).described_as(
                    f"{member['name']} should lose the group of an archived primary recipient"
                ).is_none()

    def test_a_merged_primary_recipient_hands_its_place_to_an_ungrouped_target(
        self, api: AlmaSpeiApi, household: list[Donor], donor_factory: DonorFactory, tag: str
    ):
        # 1. Group two donors, the first as primary recipient
        # 2. Merge the first donor into a new, ungrouped duplicate profile
        # 3. Verification: the duplicate joins the group as its primary recipient, next to
        #    the second donor; the merged profile is out
        first, second, _ = household
        duplicate = donor_factory(new_donor_profile(tag=f"{tag}-dup"))
        group = correspondence_steps.create_group(api, header_of(tag), first, [first, second])
        donors_steps.merge_donors(api, first, duplicate, choose(first, duplicate))
        current = correspondence_steps.donor_group(api, duplicate["id"])["group"]
        with soft_assertions():
            assert_that(current["id"]).described_as(
                "the target should take over the source's membership"
            ).is_equal_to(group["id"])
            assert_that((current["primary-donor-id"], sorted(current["member-ids"]))).described_as(
                "the target should become the primary recipient"
            ).is_equal_to((duplicate["id"], ids(duplicate, second)))

    def test_merging_two_members_of_one_group_keeps_a_single_membership(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Group the whole household, the first donor as primary recipient
        # 2. Merge the second donor into the third
        # 3. Verification: the group keeps the first and the third donor, once each
        first, second, third = household
        correspondence_steps.create_group(api, header_of(tag), first, household)
        donors_steps.merge_donors(api, second, third, choose(second, third))
        current = correspondence_steps.donor_group(api, first["id"])["group"]
        assert_that(current["member-ids"]).described_as(
            "the merged profiles should keep one membership, without duplicates"
        ).is_length(2).contains_only(first["id"], third["id"])

    def test_profiles_of_two_different_groups_cannot_be_merged(
        self, api: AlmaSpeiApi, household: list[Donor], neighbours: list[Donor], tag: str
    ):
        # 1. Group two donors of a household and the two neighbours
        # 2. Merge the second donor into a neighbour
        # 3. Verification: 409 group merge conflict; both profiles stay active in their
        #    own groups
        first, second, _ = household
        neighbour, other = neighbours
        ours = correspondence_steps.create_group(api, header_of(tag), first, [first, second])
        theirs = correspondence_steps.create_group(api, f"Sąsiedzi {tag}", other, neighbours)
        response = donors_steps.request_merge(
            api,
            second["id"],
            donors_steps.merge_payload(second, neighbour, choose(second, neighbour)),
        )
        with soft_assertions():
            assert_error(response, HTTPStatus.CONFLICT, ApiErrorPayload.GROUP_MERGE_CONFLICT)
            for member, group in ((second, ours), (neighbour, theirs)):
                seen = correspondence_steps.donor_group(api, member["id"])
                assert_that(seen["group"]["id"]).described_as(
                    f"{member['name']} should stay in its own group"
                ).is_equal_to(group["id"])

    def test_a_group_leaves_each_members_payments_where_they_are(
        self,
        api: AlmaSpeiApi,
        committed_import: CommittedImport,
        donor: Donor,
        donor_factory: DonorFactory,
        tag: str,
    ):
        # 1. Read the payments of a donor with two imported payments
        # 2. Group the donor with a new donor without payments
        # 3. Verification: the donor keeps exactly its payments; the other member has none
        before = donors_steps.get_donor(api, donor["id"]).json()
        partner = donor_factory(new_donor_profile(tag=f"{tag}-partner"))
        correspondence_steps.create_group(api, header_of(tag), donor, [donor, partner])
        after = donors_steps.get_donor(api, donor["id"]).json()
        partner_card = donors_steps.get_donor(api, partner["id"]).json()
        with soft_assertions():
            assert_that((after["donations-total"], after["donations"])).described_as(
                "the donor should keep its own payments, unchanged"
            ).is_equal_to((DONOR_PAYMENTS, before["donations"]))
            assert_that(partner_card["donations-total"]).described_as(
                "grouping should give the other member no payments"
            ).is_zero()


@allure.feature("Correspondence groups")
class TestGroupHistory(BaseApiTest):
    def test_each_group_change_moves_the_catalogue_revision(
        self, api: AlmaSpeiApi, db: DbQueries, household: list[Donor], tag: str
    ):
        # 1. Read the catalogue revision, create a group, read it again
        # 2. Update the group, read the revision; dissolve it, read the revision
        # 3. Verification: every change moves the revision forward (open import previews
        #    built on the old catalogue become stale)
        first, second, third = household
        revisions = [db_steps.read_catalog_revision(db)]
        group = correspondence_steps.create_group(api, header_of(tag), first, [first, second])
        revisions.append(db_steps.read_catalog_revision(db))
        payload = group_payload(header_of(tag), first, household, version=group["version"])
        updated = correspondence_steps.request_update(api, group["id"], payload).json()["group"]
        revisions.append(db_steps.read_catalog_revision(db))
        correspondence_steps.request_dissolve(api, group["id"], updated["version"])
        revisions.append(db_steps.read_catalog_revision(db))
        assert_that(revisions).described_as(
            "create, update and dissolve should each move the catalogue revision"
        ).is_equal_to(sorted(set(revisions))).is_length(4)

    def test_creating_a_group_is_recorded_in_each_members_history(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Group two donors of a household
        # 2. Read both members' histories
        # 3. Verification: each starts with a "correspondence" event whose group field
        #    goes from none to the group with its header, primary recipient and members
        first, second, _ = household
        group = correspondence_steps.create_group(api, header_of(tag), first, [first, second])
        expected = {
            "id": group["id"],
            "mailing-header": header_of(tag),
            "primary-donor-id": first["id"],
            "members": sorted(
                ({"id": m["id"], "name": m["name"]} for m in (first, second)), key=by_id
            ),
        }
        with soft_assertions():
            for member in (first, second):
                event = latest_event(api, member["id"])
                assert_that(event["action"]).described_as(
                    f"{member['name']}'s history should record the grouping"
                ).is_equal_to(AuditAction.CORRESPONDENCE)
                before, after = change_of(event, GROUP_FIELD)
                assert_that(before).described_as("there was no group before").is_none()
                assert_that({**after, "members": sorted(after["members"], key=by_id)}).described_as(
                    "the history should show the new group"
                ).is_equal_to(expected)

    def test_dissolving_a_group_is_recorded_in_each_members_history(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Group two donors of a household and dissolve the group
        # 2. Read both members' histories
        # 3. Verification: each starts with a "correspondence" event whose group field
        #    goes from the group to none
        first, second, _ = household
        group = correspondence_steps.create_group(api, header_of(tag), first, [first, second])
        correspondence_steps.request_dissolve(api, group["id"], group["version"])
        with soft_assertions():
            for member in (first, second):
                event = latest_event(api, member["id"])
                before, after = change_of(event, GROUP_FIELD)
                assert_that((event["action"], before["id"], after)).described_as(
                    f"{member['name']}'s history should record the dissolution"
                ).is_equal_to((AuditAction.CORRESPONDENCE, group["id"], None))


@allure.feature("Correspondence groups")
class TestGroupRequestRules(BaseApiTest):
    def test_a_group_read_without_the_csrf_header_is_refused(
        self, api: AlmaSpeiApi, household: list[Donor]
    ):
        # 1. Read a donor's group and its household suggestions without X-CSRF-Token
        # 2. Verification: both answer 403 csrf
        donor_id = household[0]["id"]
        no_token: HeaderOverrides = {Header.CSRF_TOKEN: None}
        with soft_assertions():
            assert_error(
                correspondence_steps.request_donor_group(api, donor_id, headers=no_token),
                HTTPStatus.FORBIDDEN,
                ApiErrorPayload.CSRF,
            )
            assert_error(
                correspondence_steps.request_suggestions(api, donor_id, headers=no_token),
                HTTPStatus.FORBIDDEN,
                ApiErrorPayload.CSRF,
            )

    def test_group_responses_are_never_cached(
        self, api: AlmaSpeiApi, household: list[Donor], tag: str
    ):
        # 1. Create a group, read it and ask for household suggestions
        # 2. Verification: every response is no-store with the hardening headers
        first, second, _ = household
        created = correspondence_steps.request_create(
            api, group_payload(header_of(tag), first, [first, second])
        )
        read = correspondence_steps.request_donor_group(api, first["id"])
        suggested = correspondence_steps.request_suggestions(api, first["id"])
        with soft_assertions():
            for response in (created, read, suggested):
                assert_security_headers(response)


# --- file-local helpers ----------------------------------------------------------
def ids(*donors: Donor) -> list[str]:
    """The donors' ids in the order the API lists group members (by id)."""
    return sorted(donor["id"] for donor in donors)


def by_id(item: dict[str, Any]) -> str:
    return item["id"]


def invalid_group(case: str, tag: str, first: Donor, second: Donor, third: Donor) -> dict:
    """A create body that breaks exactly the rule named by ``case``."""
    valid = group_payload(header_of(tag), first, [first, second])
    broken: dict[str, dict[str, object]] = {
        "one-member": {"member-ids": [first["id"]]},
        "same-member-twice": {"member-ids": [first["id"], first["id"]]},
        "same-member-other-case": {"member-ids": [first["id"], first["id"].upper()]},
        "blank-header": {"mailing-header": "   "},
        "long-header": {"mailing-header": "x" * (GroupMessages.MAILING_HEADER_LIMIT + 1)},
        "primary-outside": {"primary-donor-id": third["id"]},
        "unknown-field": {"note": tag},
    }
    return valid | broken[case]


def error_messages(body: dict[str, Any]) -> list[str]:
    return [error["message"] for error in body.get("errors", [])]


def choose(source: Donor, target: Donor) -> dict[str, str]:
    """Keep the target's value of every field in which the two profiles differ."""
    return {f: MergeChoice.TARGET for f in MERGE_FIELDS if source.get(f) != target.get(f)}


def latest_event(api: AlmaSpeiApi, donor_id: str) -> dict[str, Any]:
    return donors_steps.get_history(api, donor_id).json()["events"][0]


def change_of(event: dict[str, Any], field: str) -> tuple[Any, Any]:
    """The (before, after) values of one field in an audit event."""
    return next((c["before"], c["after"]) for c in event["changes"] if c["field"] == field)
