"""Reusable steps for bank imports (task 35)."""

from collections.abc import Mapping
from http import HTTPStatus
from typing import Any

import httpx

from alma_spei_tests.clients import AlmaSpeiApi, expect_status
from alma_spei_tests.constants import CsvSeparator, ImportSource
from alma_spei_tests.data import statement_of_senders
from alma_spei_tests.http import HeaderOverrides
from alma_spei_tests.steps import step


@step("Upload '{filename}' as a {source} import")
def upload(
    api: AlmaSpeiApi,
    filename: str,
    content: bytes,
    *,
    separator: CsvSeparator | None = CsvSeparator.SEMICOLON,
    source: str = ImportSource.BANK,
    fields: dict[str, str] | None = None,
    headers: HeaderOverrides | None = None,
) -> httpx.Response:
    return api.imports.upload(
        filename, content, separator=separator, source=source, fields=fields, headers=headers
    )


@step("Upload '{filename}' and expect it to be staged")
def upload_staged(
    api: AlmaSpeiApi,
    filename: str,
    content: bytes,
    *,
    separator: CsvSeparator | None = CsvSeparator.SEMICOLON,
    source: str = ImportSource.BANK,
) -> dict[str, Any]:
    """Setup step: the upload must answer 201; returns the upload report."""
    response = api.imports.upload(filename, content, separator=separator, source=source)
    return expect_status(response, HTTPStatus.CREATED, f"Upload {source} file").json()


@step("Stage one row per sender for {tag}")
def stage_senders(api: AlmaSpeiApi, tag: str, senders: list[str]) -> str:
    """Stage ``statement_of_senders`` as a CSV import; returns the batch id."""
    statement = statement_of_senders(tag, senders)
    return upload_staged(api, f"{tag}.csv", statement.to_csv())["batch"]["id"]


@step("Retry failed import {batch_id} (version {version}) with '{filename}'")
def retry(
    api: AlmaSpeiApi,
    batch_id: str,
    version: int,
    filename: str,
    content: bytes,
    *,
    source: str = ImportSource.BANK,
) -> httpx.Response:
    return api.imports.retry(batch_id, version, filename, content, source=source)


def cancel_payload(version: int) -> dict[str, object]:
    """The confirmed cancellation of an attempt at its current version (#94)."""
    return {"version": version, "confirmed": True}


@step("Cancel import {batch_id} with {payload}")
def request_cancel(
    api: AlmaSpeiApi, batch_id: str, payload: Mapping[str, object]
) -> httpx.Response:
    return api.imports.cancel(batch_id, payload)


@step("Cancel import {batch[id]}")
def cancel_import(api: AlmaSpeiApi, batch: Mapping[str, Any]) -> dict[str, Any]:
    """Setup step: the attempt must be cancelled (200); returns the cancelled batch."""
    response = api.imports.cancel(batch["id"], cancel_payload(batch["version"]))
    return expect_status(response, HTTPStatus.OK, "Cancel import").json()["batch"]


@step("Read staged rows of import {batch_id} {page}")
def read_rows(api: AlmaSpeiApi, batch_id: str, **page: int | str) -> httpx.Response:
    return api.imports.rows(batch_id, **page)


@step("Read staged rows of import {batch_id} with raw query {params}")
def read_rows_with(
    api: AlmaSpeiApi, batch_id: str, params: list[tuple[str, str]]
) -> httpx.Response:
    return api.imports.rows_with(batch_id, params)


# --- review (task 37) ---------------------------------------------------------
@step("Read the bank review queue {page}")
def review_queue(api: AlmaSpeiApi, **page: int | str) -> httpx.Response:
    return api.imports.review_queue(**page)


@step("Read the bank review queue with raw query {params}")
def review_queue_with(api: AlmaSpeiApi, params: list[tuple[str, str]]) -> httpx.Response:
    return api.imports.review_queue_with(params)


@step("Read import batch {batch_id}")
def read_batch(
    api: AlmaSpeiApi, batch_id: str, params: list[tuple[str, str]] | None = None
) -> httpx.Response:
    return api.imports.batch(batch_id, params)


@step("Compare staged row {worksheet}/{row} of import {batch_id} with donor {donor_id}")
def compare(
    api: AlmaSpeiApi,
    batch_id: str,
    worksheet: int | str,
    row: int | str,
    donor_id: str | None = None,
    *,
    params: list[tuple[str, str]] | None = None,
) -> httpx.Response:
    return api.imports.comparison(batch_id, worksheet, row, donor_id, params=params)
