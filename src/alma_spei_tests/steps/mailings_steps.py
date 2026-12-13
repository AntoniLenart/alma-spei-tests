"""Reusable steps for mailing lists: the preview, the download and the export history.

The preview covers every active donor, so mailing tests select by a bank year
nobody else uses (``reports_steps.unused_year``): that year's list holds exactly
the donors the test paid in it.
"""

from collections.abc import Mapping, Sequence
from http import HTTPStatus
from typing import Any

import httpx

from alma_spei_tests.clients import AlmaSpeiApi, expect_status
from alma_spei_tests.clients.reports import QueryParams
from alma_spei_tests.constants import ExportFormat, RecipientKind
from alma_spei_tests.http import HeaderOverrides
from alma_spei_tests.steps import step

Envelope = tuple[str, str, str, str, str]


# --- the preview ----------------------------------------------------------------------
@step("Preview the mailing list for {params}")
def request_preview(
    api: AlmaSpeiApi, params: QueryParams, *, headers: HeaderOverrides | None = None
) -> httpx.Response:
    return api.mailings.preview(params, headers=headers)


@step("Preview the mailing list for {params} (must succeed)")
def preview(api: AlmaSpeiApi, params: QueryParams) -> dict[str, Any]:
    """Setup step: the preview must answer 200; returns its body."""
    return expect_status(api.mailings.preview(params), HTTPStatus.OK, "Preview mailing list").json()


def envelopes(preview_body: Mapping[str, Any]) -> list[Envelope]:
    """The previewed rows as ``(kind, recipient, street, postal code, city)``."""
    return [
        (row["kind"], row["recipient"], row["street"], row["postal-code"], row["city"])
        for row in preview_body["rows"]
    ]


def donor_envelope(donor: Mapping[str, Any]) -> Envelope:
    """The envelope a donor with a complete address gets on its own."""
    return (
        RecipientKind.DONOR,
        donor["name"],
        donor["street"],
        donor["postal-code"],
        donor["city"],
    )


def group_envelope(header: str, primary: Mapping[str, Any]) -> Envelope:
    """A correspondence group's envelope: its header at the primary member's address."""
    return (RecipientKind.GROUP, header, primary["street"], primary["postal-code"], primary["city"])


def in_list_order(rows: Sequence[Envelope]) -> list[Envelope]:
    """The list's order: by recipient, then postal code, city, street and kind."""
    return sorted(rows, key=lambda row: (row[1], row[3], row[4], row[2], row[0]))


# --- the download -----------------------------------------------------------------------
def export_payload(
    filters: Mapping[str, int], token: str, file_format: str = ExportFormat.CSV
) -> dict[str, object]:
    return {"format": str(file_format), "filters": dict(filters), "preview-token": token}


@step("Download the mailing list as {payload[format]}")
def request_export(
    api: AlmaSpeiApi,
    payload: Mapping[str, object],
    *,
    params: QueryParams | None = None,
    headers: HeaderOverrides | None = None,
) -> httpx.Response:
    return api.mailings.export(payload, params=params, headers=headers)


@step("Preview and download the mailing list for {filters} as {file_format}")
def download(
    api: AlmaSpeiApi, filters: Mapping[str, int], file_format: str = ExportFormat.CSV
) -> httpx.Response:
    """Setup step: preview the filters, download with that preview's token (200)."""
    token = preview(api, dict(filters))["preview-token"]
    response = api.mailings.export(export_payload(filters, token, file_format))
    return expect_status(response, HTTPStatus.OK, "Download mailing list")


# --- the history ----------------------------------------------------------------------
@step("Read the mailing export history {params}")
def request_history(api: AlmaSpeiApi, params: QueryParams | None = None) -> httpx.Response:
    return api.mailings.history(params)


@step("Read the mailing export history (must succeed)")
def history(api: AlmaSpeiApi, **page: int) -> dict[str, Any]:
    return expect_status(api.mailings.history(page), HTTPStatus.OK, "Read export history").json()
