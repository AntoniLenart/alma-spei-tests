"""Reusable steps for the financial reports: the bank report, source evidence and the
bank report download.

Report tests commit payments dated in a year nobody else uses (``unused_year``), so
the totals of that year are exactly this test's payments.
"""

import csv
import datetime as dt
import io
import random
from collections.abc import Mapping, Sequence
from http import HTTPStatus
from typing import Any

import httpx

from alma_spei_tests.clients import AlmaSpeiApi, expect_status
from alma_spei_tests.clients.reports import QueryParams
from alma_spei_tests.constants import REVIEW_CURRENCY, ExportFormat, ReportGrain
from alma_spei_tests.data import BankRow, BankStatement, Financial, existing_donor
from alma_spei_tests.http import HeaderOverrides
from alma_spei_tests.steps import execution_steps, imports_steps, review_steps, step
from alma_spei_tests.steps.execution_steps import CommittedImport

#: Years the report tests choose from: long before any other test's payment dates.
TEST_YEARS = range(1000, 1900)
#: How many random years to try before giving up.
YEAR_ATTEMPTS = 20


# --- the bank report ----------------------------------------------------------------
def bank_params(
    start: dt.date, end: dt.date, grain: str = ReportGrain.MONTH, **extra: str | int
) -> dict[str, str | int]:
    """The bank report query for ``start``..``end`` (inclusive), plus optional filters."""
    return {"from": start.isoformat(), "to": end.isoformat(), "grain": str(grain), **extra}


def year_params(
    year: int, grain: str = ReportGrain.MONTH, **extra: str | int
) -> dict[str, str | int]:
    """The bank report query for the whole of ``year``."""
    return bank_params(dt.date(year, 1, 1), dt.date(year, 12, 31), grain, **extra)


@step("Read the bank report {params}")
def read_bank_report(
    api: AlmaSpeiApi, params: QueryParams, *, headers: HeaderOverrides | None = None
) -> httpx.Response:
    return api.reports.bank(params, headers=headers)


@step("Read the bank report of {year} by {grain} {extra}")
def year_report(
    api: AlmaSpeiApi, year: int, grain: str = ReportGrain.MONTH, **extra: str | int
) -> dict[str, Any]:
    """Setup step: the report of the whole year must answer 200."""
    response = api.reports.bank(year_params(year, grain, **extra))
    return expect_status(response, HTTPStatus.OK, "Read the bank report").json()


@step("Find a year without bank payments")
def unused_year(api: AlmaSpeiApi) -> int:
    """A random early year whose bank report is empty (so this test owns it)."""
    for year in random.sample(TEST_YEARS, YEAR_ATTEMPTS):
        response = api.reports.bank(year_params(year, ReportGrain.YEAR))
        report = expect_status(response, HTTPStatus.OK, "Probe a year").json()
        if report["total-payments"] == 0:
            return year
    raise AssertionError(f"no year without payments in {YEAR_ATTEMPTS} tries")


# --- payments to report ---------------------------------------------------------------
def payments_statement(tag: str, payments: Sequence[tuple[dt.date, str]]) -> BankStatement:
    """One statement line per ``(date, amount)``, each description carrying the tag."""
    return BankStatement(
        [
            BankRow(day, f"Darczyńca Raportowy {tag}", f"Wpłata {tag} #{n}", amount)
            for n, (day, amount) in enumerate(payments, start=1)
        ]
    )


@step("Commit the payments of {tag} for donor {donor[name]}")
def commit_payments(
    api: AlmaSpeiApi,
    tag: str,
    payments: Sequence[tuple[dt.date, str]],
    donor: Mapping[str, Any],
    currencies: Sequence[str] | None = None,
) -> CommittedImport:
    """Setup step: upload, link every line to ``donor`` as a new payment (in
    ``currencies[i]``, PLN by default) and commit the import."""
    statement = payments_statement(tag, payments)
    batch_id = imports_steps.upload_staged(api, f"{tag}.csv", statement.to_csv())["batch"]["id"]
    current = _current_donor(api, donor)
    decisions = [
        existing_donor(current, Financial(currency=currency))
        for currency in (currencies or [REVIEW_CURRENCY] * len(payments))
    ]
    review_steps.decide_rows(api, batch_id, decisions)
    return execution_steps.commit_import(api, batch_id)


@step("Commit the payments of {tag}, one donor per line")
def commit_donor_payments(
    api: AlmaSpeiApi, tag: str, payments: Sequence[tuple[Mapping[str, Any], dt.date, str]]
) -> CommittedImport:
    """Setup step: one statement line per ``(donor, date, amount)``, each linked to its
    donor as a new PLN payment, and commit the import."""
    statement = payments_statement(tag, [(day, amount) for _, day, amount in payments])
    batch_id = imports_steps.upload_staged(api, f"{tag}.csv", statement.to_csv())["batch"]["id"]
    current = {donor["id"]: _current_donor(api, donor) for donor, _, _ in payments}
    decisions = [
        existing_donor(current[donor["id"]], Financial(currency=REVIEW_CURRENCY))
        for donor, _, _ in payments
    ]
    review_steps.decide_rows(api, batch_id, decisions)
    return execution_steps.commit_import(api, batch_id)


def _current_donor(api: AlmaSpeiApi, donor: Mapping[str, Any]) -> dict[str, Any]:
    return expect_status(api.donors.get(donor["id"]), HTTPStatus.OK, "Read donor").json()["donor"]


# --- source evidence ------------------------------------------------------------------
@step("Read the {kind} evidence of import {batch_id} {extra}")
def read_sources(
    api: AlmaSpeiApi,
    batch_id: str,
    kind: str,
    *,
    headers: HeaderOverrides | None = None,
    **extra: str | int,
) -> httpx.Response:
    return api.reports.sources(batch_id, {"kind": kind, **extra}, headers=headers)


@step("Read the source evidence of import {batch_id} with raw query {params}")
def read_sources_with(api: AlmaSpeiApi, batch_id: str, params: QueryParams) -> httpx.Response:
    return api.reports.sources(batch_id, params)


# --- the download -----------------------------------------------------------------------
def export_payload(
    start: dt.date,
    end: dt.date,
    *,
    grain: str = ReportGrain.MONTH,
    file_format: str = ExportFormat.CSV,
    **filters: str,
) -> dict[str, object]:
    """A download request: the format and the bank filters with a date-range period."""
    return {
        "format": str(file_format),
        "filters": {
            "period": {"kind": "date-range", "from": start.isoformat(), "to": end.isoformat()},
            "grain": str(grain),
            **filters,
        },
    }


def year_export(year: int, **options: str) -> dict[str, object]:
    return export_payload(dt.date(year, 1, 1), dt.date(year, 12, 31), **options)


@step("Download the bank report as {payload[format]}")
def request_export(
    api: AlmaSpeiApi,
    payload: Mapping[str, object],
    *,
    params: QueryParams | None = None,
    headers: HeaderOverrides | None = None,
) -> httpx.Response:
    return api.reports.export(payload, params=params, headers=headers)


def csv_rows(content: bytes) -> list[list[str]]:
    """The downloaded CSV, decoded as UTF-8, row by row."""
    return list(csv.reader(io.StringIO(content.decode("utf-8"), newline="")))
