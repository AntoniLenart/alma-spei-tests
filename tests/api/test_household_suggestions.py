"""API tests for household suggestions (PBI-9: ``GET /api/donors/:id/household-suggestions``).

The suggestions list other active donors at the same address as the donor, to
help staff build a correspondence group by hand. Addresses match when street,
postal code and city are all present and equal after normalisation: Unicode
NFC, case, runs of whitespace and the street prefixes "ul."/"ulica". (The
normaliser also accepts a postal code without its dash, but a donor entered by
hand must write it as NN-NNN, so the API cannot create one.) An incomplete
address gets no suggestions. A suggestion never groups anyone by itself.

Pages are cursor-based: ``limit`` (1-100, default 25) caps the matches of a page,
and ``next-cursor`` must be followed until it is null, even past empty pages,
because each request examines a bounded slice of the catalogue. Each test's
household lives on a street named after its tag, so only its own donors match.
"""

import unicodedata
from http import HTTPStatus
from typing import Any

import allure
import pytest
from assertpy import assert_that, soft_assertions

from alma_spei_tests.assertions import assert_error, assert_error_includes
from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.constants import ApiErrorPayload, GroupMessages
from alma_spei_tests.data import (
    DonorFactory,
    household_address,
    new_donor_profile,
    new_household,
)
from alma_spei_tests.steps import correspondence_steps, donors_steps
from alma_spei_tests.testbase import BaseApiTest

Donor = dict[str, Any]


@pytest.fixture
def source(donor_factory: DonorFactory, tag: str) -> Donor:
    """The donor whose housemates are looked for."""
    return donor_factory(new_household(tag, 1)[0])


def housemate(donor_factory: DonorFactory, tag: str, name: str, **address: str | None) -> Donor:
    """Another donor at the source's address, with ``address`` fields written differently."""
    profile = new_donor_profile(tag=f"{tag}-{name}").with_changes(
        **(household_address(tag) | address)
    )
    return donor_factory(profile)


@allure.feature("Household suggestions")
class TestHouseholdSuggestions(BaseApiTest):
    def test_donors_at_the_same_normalised_address_are_suggested(
        self, api: AlmaSpeiApi, source: Donor, donor_factory: DonorFactory, tag: str
    ):
        # 1. Create housemates whose address is written differently: "ulica" for "ul.",
        #    capitals and extra spaces, a city with a decomposed "ó"
        # 2. Create a donor on another street of the same city
        # 3. Follow every page of the source's suggestions
        # 4. Verification: exactly the housemates are suggested; not the source itself,
        #    not the donor on the other street
        street = household_address(tag)["street"]
        written_out = housemate(
            donor_factory, tag, "ulica", street=street.replace("ul.", "ulica", 1)
        )
        shouted = housemate(
            donor_factory, tag, "duze", street=f"  {street.upper()} ", city=" KRAKÓW  "
        )
        decomposed = housemate(
            donor_factory, tag, "nfd", city=unicodedata.normalize("NFD", "Kraków")
        )
        housemate(donor_factory, tag, "obok", street=f"ul. Inna {tag} 1")
        found = suggested_ids(api, source["id"])
        assert_that(found).described_as(
            "every housemate, however the address is written, and nobody else"
        ).is_equal_to(sorted([written_out["id"], shouted["id"], decomposed["id"]]))

    def test_an_archived_housemate_is_not_suggested(
        self, api: AlmaSpeiApi, source: Donor, donor_factory: DonorFactory, tag: str
    ):
        # 1. Create two housemates and archive one of them
        # 2. Follow every page of the source's suggestions
        # 3. Verification: only the active housemate is suggested
        active = housemate(donor_factory, tag, "aktywny")
        archived = housemate(donor_factory, tag, "archiwum")
        donors_steps.request_archive(api, archived["id"], archived["version"])
        assert_that(suggested_ids(api, source["id"])).described_as(
            "an archived housemate should not be suggested"
        ).is_equal_to([active["id"]])

    #: A donor entered by hand always has a city, so only these two can be missing.
    @pytest.mark.parametrize("missing", ["street", "postal_code"])
    def test_an_incomplete_address_gets_and_gives_no_suggestions(
        self, api: AlmaSpeiApi, source: Donor, donor_factory: DonorFactory, tag: str, missing: str
    ):
        # 1. Create a housemate without its street or postal code, and a complete
        #    housemate
        # 2. Ask for the incomplete housemate's suggestions, and follow the source's
        # 3. Verification: the incomplete one gets an empty, final page and is not
        #    suggested to the source; the complete one is
        incomplete = housemate(donor_factory, tag, "brak", **{missing: None})
        complete = housemate(donor_factory, tag, "pelny")
        response = correspondence_steps.request_suggestions(api, incomplete["id"])
        with soft_assertions():
            assert_that(response.json()).described_as(
                f"a donor without its {missing} should get no suggestions"
            ).is_equal_to({"donors": [], "next-cursor": None})
            assert_that(suggested_ids(api, source["id"])).described_as(
                f"a donor without its {missing} should not be suggested"
            ).is_equal_to([complete["id"]])

    def test_a_suggestion_groups_nobody(
        self, api: AlmaSpeiApi, source: Donor, donor_factory: DonorFactory, tag: str
    ):
        # 1. Create a housemate and follow the source's suggestions
        # 2. Read both donors' correspondence groups
        # 3. Verification: the housemate is suggested, and neither donor is in a group
        mate = housemate(donor_factory, tag, "sugestia")
        found = suggested_ids(api, source["id"])
        with soft_assertions():
            assert_that(found).described_as("the housemate should be suggested").is_equal_to(
                [mate["id"]]
            )
            for donor in (source, mate):
                assert_that(correspondence_steps.donor_group(api, donor["id"])).described_as(
                    "a suggestion should not create a group"
                ).is_equal_to({"group": None, "members": []})

    def test_suggestions_page_through_a_cursor(
        self, api: AlmaSpeiApi, source: Donor, donor_factory: DonorFactory, tag: str
    ):
        # 1. Create three housemates
        # 2. Follow the source's suggestions one at a time (limit 1)
        # 3. Verification: no page holds more than one donor; together the pages hold
        #    each housemate exactly once
        mates = [housemate(donor_factory, tag, f"strona{n}") for n in range(3)]
        pages = correspondence_steps.all_suggestions(api, source["id"], limit=1)
        found = [donor["id"] for page in pages for donor in page]
        with soft_assertions():
            assert_that(max(len(page) for page in pages)).described_as(
                "a page should respect the limit"
            ).is_equal_to(1)
            assert_that(sorted(found)).described_as(
                "the pages should list each housemate once"
            ).is_equal_to(sorted(mate["id"] for mate in mates))

    @pytest.mark.parametrize("limit", [1, GroupMessages.MAX_LIMIT])
    def test_the_limits_of_the_range_are_accepted(
        self, api: AlmaSpeiApi, source: Donor, limit: int
    ):
        # 1. Ask for suggestions with the smallest and the largest limit
        # 2. Verification: 200
        response = correspondence_steps.request_suggestions(api, source["id"], {"limit": limit})
        assert_that(response.status_code).described_as(
            f"limit {limit} should be accepted (body: {response.text[:200]})"
        ).is_equal_to(HTTPStatus.OK)

    @pytest.mark.parametrize(
        ("params", "message"),
        [
            pytest.param({"limit": 0}, GroupMessages.LIMIT, id="limit-0"),
            pytest.param(
                {"limit": GroupMessages.MAX_LIMIT + 1}, GroupMessages.LIMIT, id="limit-101"
            ),
            pytest.param({"limit": "dużo"}, GroupMessages.LIMIT, id="limit-text"),
            pytest.param({"limit": -1}, GroupMessages.LIMIT, id="limit-negative"),
            pytest.param({"cursor": "nie-uuid"}, GroupMessages.CURSOR, id="cursor"),
            pytest.param({"sort": "name"}, GroupMessages.UNKNOWN_FIELD, id="unknown-parameter"),
        ],
    )
    def test_invalid_paging_parameters_are_refused(
        self, api: AlmaSpeiApi, source: Donor, params: dict, message: str
    ):
        # 1. Ask for suggestions with an invalid limit, cursor or parameter
        # 2. Verification: 400 group validation, naming the problem in Polish
        response = correspondence_steps.request_suggestions(api, source["id"], params)
        with soft_assertions():
            assert_error_includes(
                response, HTTPStatus.BAD_REQUEST, ApiErrorPayload.GROUP_VALIDATION
            )
            assert_that([e["message"] for e in response.json().get("errors", [])]).described_as(
                f"the refusal of {params} should explain it"
            ).contains(message)

    def test_an_archived_donor_gets_no_suggestions(
        self, api: AlmaSpeiApi, source: Donor, donor_factory: DonorFactory, tag: str
    ):
        # 1. Create a housemate, then archive the source
        # 2. Ask for the archived source's suggestions
        # 3. Verification: 409 the profile is archived
        housemate(donor_factory, tag, "zostaje")
        donors_steps.request_archive(api, source["id"], source["version"])
        response = correspondence_steps.request_suggestions(api, source["id"])
        assert_error(response, HTTPStatus.CONFLICT, ApiErrorPayload.INACTIVE_SUGGESTION_SOURCE)


def suggested_ids(api: AlmaSpeiApi, donor_id: str) -> list[str]:
    """The ids of every suggestion for the donor, over all pages, sorted."""
    pages = correspondence_steps.all_suggestions(api, donor_id)
    return sorted(donor["id"] for page in pages for donor in page)
