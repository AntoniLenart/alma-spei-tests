"""Contract tests: financial report responses vs contracts/reports.cljc."""

import datetime as dt
from typing import Any

import allure

from alma_spei_tests.assertions import assert_matches_contract
from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.constants import OTHER_CURRENCY, REVIEW_CURRENCY, EvidenceKind, ImportSource
from alma_spei_tests.contracts import BANK_REPORT_RESPONSE, EVIDENCE_RESPONSE
from alma_spei_tests.data.sources import (
    TAX_FIRST_DATA_ROW,
    MasterRow,
    TaxRow,
    TaxSubject,
    master_csv,
    tax_csv,
)
from alma_spei_tests.db import DbQueries
from alma_spei_tests.steps import imports_steps, reports_steps
from alma_spei_tests.testbase import BaseContractTest


@allure.feature("Financial report contract")
class TestReportContract(BaseContractTest):
    def test_bank_report_matches_contract(
        self, api: AlmaSpeiApi, donor: dict[str, Any], report_year: int, tag: str
    ):
        # 1. Commit two payments in two currencies in the report year
        # 2. Read the year's bank report
        # 3. Verification: the body satisfies bank-response
        y = report_year
        reports_steps.commit_payments(
            api,
            tag,
            [(dt.date(y, 4, 1), "12,3456"), (dt.date(y, 4, 2), "0,01")],
            donor,
            [REVIEW_CURRENCY, OTHER_CURRENCY],
        )
        body = reports_steps.year_report(api, y)
        assert_matches_contract(body, BANK_REPORT_RESPONSE, "bank-response")

    def test_tax_evidence_pages_match_contract(
        self, api: AlmaSpeiApi, db: DbQueries, donor: dict[str, Any], tag: str
    ):
        # 1. Stage a 1.5% list of a couple and an anonymous declaration; record the
        #    couple's taxpayer as a donor
        # 2. Read its tax-source and its tax-evidence pages
        # 3. Verification: both bodies satisfy evidence-response
        address = f"ul. Polna 2, 30-002 Kraków {tag}"
        rows = [
            TaxRow(
                "1",
                TaxSubject("Ewa", f"Kontraktowa {tag}", address),
                TaxSubject("Adam", f"Kontraktowy {tag}", address),
            ),
            TaxRow("2", amount="7,05"),
        ]
        batch_id = imports_steps.upload_staged(
            api, f"{tag}.csv", tax_csv(rows), source=ImportSource.TAX
        )["batch"]["id"]
        db.record_tax_roles(batch_id, [{"row_number": TAX_FIRST_DATA_ROW, "donor_id": donor["id"]}])
        for kind in (EvidenceKind.TAX_SOURCE, EvidenceKind.TAX_EVIDENCE):
            body = reports_steps.read_sources(api, batch_id, kind).json()
            assert_matches_contract(body, EVIDENCE_RESPONSE, f"evidence-response ({kind})")

    def test_historical_observations_match_contract(
        self, api: AlmaSpeiApi, db: DbQueries, tag: str
    ):
        # 1. Stage a master CSV and persist one observation with a year and month
        # 2. Read its historical observations
        # 3. Verification: the body satisfies evidence-response
        content = master_csv([MasterRow(name=f"Jan Kontraktowy {tag}")])
        batch_id = imports_steps.upload_staged(
            api, f"{tag}.csv", content, source=ImportSource.MASTER
        )["batch"]["id"]
        db.record_observations(
            batch_id, [{"row_number": 2, "column_index": 9, "observed_month": 12}]
        )
        body = reports_steps.read_sources(api, batch_id, EvidenceKind.HISTORICAL).json()
        assert_matches_contract(body, EVIDENCE_RESPONSE, "evidence-response (historical)")
