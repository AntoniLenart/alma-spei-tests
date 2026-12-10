"""Reusable steps for correspondence groups and household suggestions."""

from collections.abc import Mapping, Sequence
from http import HTTPStatus
from typing import Any

import httpx

from alma_spei_tests.clients import AlmaSpeiApi, expect_status
from alma_spei_tests.clients.correspondence import QueryParams
from alma_spei_tests.http import HeaderOverrides
from alma_spei_tests.steps import step

#: A safety stop for following suggestion cursors (each page examines at most 1000
#: active profiles, so this covers far more than the test database holds).
MAX_SUGGESTION_PAGES = 50


def group_payload(
    header: str,
    primary: Mapping[str, Any],
    members: Sequence[Mapping[str, Any]],
    *,
    version: int | None = None,
) -> dict[str, object]:
    """A create (or, with ``version``, an update) body naming donors as returned by the API."""
    payload: dict[str, object] = {
        "mailing-header": header,
        "primary-donor-id": primary["id"],
        "member-ids": [member["id"] for member in members],
    }
    return payload if version is None else {"version": version, **payload}


@step("Submit a new correspondence group")
def request_create(
    api: AlmaSpeiApi,
    payload: Mapping[str, object],
    *,
    params: QueryParams | None = None,
    headers: HeaderOverrides | None = None,
) -> httpx.Response:
    return api.correspondence.create(payload, params=params, headers=headers)


@step("Group {members} under '{header}'")
def create_group(
    api: AlmaSpeiApi,
    header: str,
    primary: Mapping[str, Any],
    members: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Setup step: the group must be created (201); returns it."""
    response = api.correspondence.create(group_payload(header, primary, members))
    return expect_status(response, HTTPStatus.CREATED, "Create correspondence group").json()[
        "group"
    ]


@step("Update correspondence group {group_id}")
def request_update(
    api: AlmaSpeiApi, group_id: str, payload: Mapping[str, object]
) -> httpx.Response:
    return api.correspondence.update(group_id, payload)


@step("Dissolve correspondence group {group_id} at version {version}")
def request_dissolve(api: AlmaSpeiApi, group_id: str, version: int) -> httpx.Response:
    return api.correspondence.dissolve(group_id, {"version": version})


@step("Read the correspondence group of donor {donor_id}")
def request_donor_group(
    api: AlmaSpeiApi, donor_id: str, *, headers: HeaderOverrides | None = None
) -> httpx.Response:
    return api.correspondence.donor_group(donor_id, headers=headers)


@step("Read the correspondence group of donor {donor_id} (must succeed)")
def donor_group(api: AlmaSpeiApi, donor_id: str) -> dict[str, Any]:
    """The ``{group, members}`` of a donor; ``group`` is None outside any group."""
    response = api.correspondence.donor_group(donor_id)
    return expect_status(response, HTTPStatus.OK, "Read correspondence group").json()


@step("Ask for household suggestions of donor {donor_id} with {params}")
def request_suggestions(
    api: AlmaSpeiApi,
    donor_id: str,
    params: QueryParams | None = None,
    *,
    headers: HeaderOverrides | None = None,
) -> httpx.Response:
    return api.correspondence.suggestions(donor_id, params, headers=headers)


@step("Follow every page of household suggestions of donor {donor_id}")
def all_suggestions(
    api: AlmaSpeiApi, donor_id: str, *, limit: int | None = None
) -> list[list[dict[str, Any]]]:
    """Every page of suggestions, following ``next-cursor`` until it is null.

    Pages may be empty while the cursor goes on (each request examines a bounded
    slice of the catalogue), so the caller gets the pages, not just the donors.
    """
    pages: list[list[dict[str, Any]]] = []
    cursor: str | None = None
    for _ in range(MAX_SUGGESTION_PAGES):
        params: dict[str, str | int] = {} if limit is None else {"limit": limit}
        if cursor is not None:
            params["cursor"] = cursor
        response = api.correspondence.suggestions(donor_id, params)
        body = expect_status(response, HTTPStatus.OK, "Read household suggestions").json()
        pages.append(body["donors"])
        cursor = body["next-cursor"]
        if cursor is None:
            return pages
    raise AssertionError(f"suggestions did not end within {MAX_SUGGESTION_PAGES} pages")
