"""Contract tests: mailing-list responses vs contracts/mailings.cljc."""

import datetime as dt

import allure

from alma_spei_tests.assertions import assert_matches_contract
from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.constants import ExportFormat
from alma_spei_tests.contracts import MAILING_HISTORY_RESPONSE, MAILING_PREVIEW_RESPONSE
from alma_spei_tests.data import DonorFactory, new_donor_profile
from alma_spei_tests.steps import correspondence_steps, mailings_steps, reports_steps
from alma_spei_tests.testbase import BaseContractTest


@allure.feature("Mailing list contract")
class TestMailingContract(BaseContractTest):
    def test_preview_matches_contract(
        self, api: AlmaSpeiApi, donor_factory: DonorFactory, report_year: int, tag: str
    ):
        # 1. Pay a single donor and a grouped donor in the report year
        # 2. Preview that bank year
        # 3. Verification: the body, with a donor and a group envelope, satisfies
        #    preview-response
        single, primary, member = (
            donor_factory(new_donor_profile(tag=f"{tag}-{n}")) for n in range(3)
        )
        correspondence_steps.create_group(
            api, f"Rodzina Kontraktowa {tag}", primary, [primary, member]
        )
        reports_steps.commit_donor_payments(
            api,
            tag,
            [
                (single, dt.date(report_year, 6, 1), "5,00"),
                (member, dt.date(report_year, 6, 2), "5,00"),
            ],
        )
        body = mailings_steps.preview(api, {"bank-year": report_year})
        assert_matches_contract(body, MAILING_PREVIEW_RESPONSE, "preview-response")

    def test_history_matches_contract(
        self, api: AlmaSpeiApi, donor_factory: DonorFactory, report_year: int, tag: str
    ):
        # 1. Pay a donor in the report year and download that year's list
        # 2. Read the export history
        # 3. Verification: the body satisfies history-response
        donor = donor_factory(new_donor_profile(tag=tag))
        reports_steps.commit_donor_payments(api, tag, [(donor, dt.date(report_year, 6, 1), "5,00")])
        mailings_steps.download(api, {"bank-year": report_year}, ExportFormat.CSV)
        body = mailings_steps.history(api, limit=5)
        assert_matches_contract(body, MAILING_HISTORY_RESPONSE, "history-response")
