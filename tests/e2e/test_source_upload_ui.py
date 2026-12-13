"""E2E tests for choosing the document type on the upload screen (task 68).

The upload screen offers a bank statement (the default), the master donor
database and the 1.5% tax list. Each type shows its own column instructions.
Only a bank statement asks for the currency and goes on to the automatic
matching; a master or tax upload ends at a paged validation report on the same
screen, with columns of its own. That report is its last step, so it is shown open,
not collapsed like the bank statement's "Szczegóły odczytu pliku". A retry of a
failed analysis keeps the document type (the server refuses a retry as another type).

The browser borrows the administrator's API session (``signed_in_page``). Every
file embeds the test's tag, since the backend refuses byte-identical content.
"""

import re

import allure
import pytest
from playwright.sync_api import Page, expect

from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.constants import (
    IMPORT_FILE_LIMIT_BYTES,
    IMPORT_PAGE_DEFAULT_LIMIT,
    CsvSeparator,
    ImportSource,
)
from alma_spei_tests.data.sources import (
    TAX_FIRST_DATA_ROW,
    MasterRow,
    TaxRow,
    TaxSubject,
    master_csv,
    tax_csv,
)
from alma_spei_tests.pages import ImportMessages, ImportsPage
from alma_spei_tests.steps import imports_steps, ui_steps
from alma_spei_tests.testbase import BaseE2ETest

#: The master header is row 1, so data starts at row 2.
MASTER_FIRST_DATA_ROW = 2
#: One row more than a report page, to exercise paging.
PAGED_ROWS = IMPORT_PAGE_DEFAULT_LIMIT + 1
#: The master observation of 2021 and the unnamed "1,5" column (L = column 12).
FIRST_YEAR_OBSERVATION = "2021: 10"
COLUMN_L_OBSERVATION = ImportMessages.OBSERVATION_COLUMN.format(column=12) + ": 15,50"
#: A tax amount as written in the file and as the report shows it.
TAX_AMOUNT = "12,50"
#: A tax list whose header row is not the 1.5% layout.
WRONG_TAX_HEADER = tuple(f"Kolumna {n}" for n in range(1, 10))
#: Any address of an import summary on the review screen.
REVIEW_URL = re.compile(r"#review/")
#: The longest cell the parsers accept (characters); one more is a 413.
CELL_LIMIT = 4096
#: The attempt number of a first retry.
SECOND_ATTEMPT = 2

SOURCE_TYPES = [ImportSource.MASTER, ImportSource.TAX]


@allure.feature("Import upload UI: document types")
class TestDocumentType(BaseE2ETest):
    def test_the_screen_offers_three_document_types_with_the_bank_statement_first(
        self, signed_in_page: Page
    ):
        # 1. Open the upload screen
        # 2. Verification: the three document types in order, the bank statement chosen with
        #    its instructions, its currency field and its five import steps
        imports = ui_steps.open_imports(signed_in_page)
        expect(imports.source_select.locator("option")).to_have_text(
            list(ImportMessages.SOURCES.values())
        )
        expect(imports.chosen_source).to_have_text(ImportMessages.SOURCES[ImportSource.BANK])
        expect(imports.format_help).to_have_text(ImportMessages.FORMAT_HELP[ImportSource.BANK])
        expect(imports.currency_select).to_be_visible()
        expect(imports.step_labels).to_have_text(list(ImportMessages.STEPS))

    @pytest.mark.parametrize("source", SOURCE_TYPES)
    def test_a_master_or_tax_upload_has_its_own_instructions_and_no_currency(
        self, signed_in_page: Page, source: str
    ):
        # 1. Open the upload screen
        # 2. Choose the master database or the 1.5% tax list
        # 3. Verification: the type's own column instructions, no currency or donor type
        #    settings, a "check the file" button and only the two steps up to the report
        imports = ui_steps.choose_import_source(ui_steps.open_imports(signed_in_page), source)
        expect(imports.format_help).to_have_text(ImportMessages.FORMAT_HELP[source])
        expect(imports.currency_select).to_have_count(0)
        expect(imports.donor_type_select).to_have_count(0)
        expect(imports.check_button).to_be_visible()
        expect(imports.step_labels).to_have_text(list(ImportMessages.SOURCE_STEPS))


@allure.feature("Import upload UI: document types")
class TestValidationReport(BaseE2ETest):
    def test_a_master_upload_ends_at_its_validation_report(self, signed_in_page: Page, tag: str):
        # 1. Choose the master database and a CSV with a valid row and a row without a name
        # 2. Send it for a format check
        # 3. Verification: the report has the master columns; the valid row shows the profile
        #    and its source observations (years and other columns) and passes the check; the
        #    nameless row lists a Polish error; there is no bank matching step
        name = f"Anna Raport {tag}"
        imports = open_with_file(
            signed_in_page,
            ImportSource.MASTER,
            f"{tag}.csv",
            master_csv([MasterRow(name=name), MasterRow(name="")]),
        )
        ui_steps.submit_source_check(imports)
        expect(imports.report_headers).to_have_text(report_headers(ImportSource.MASTER))
        valid = imports.report_row(MASTER_FIRST_DATA_ROW)
        invalid = imports.report_row(MASTER_FIRST_DATA_ROW + 1)
        expect(imports.report_cell(valid, "Pełna nazwa", ImportSource.MASTER)).to_have_text(name)
        expect(imports.report_cell(valid, "Miejscowość", ImportSource.MASTER)).to_have_text(
            MasterRow.city
        )
        observations = imports.report_cell(valid, "Obserwacje źródłowe", ImportSource.MASTER)
        expect(observations).to_contain_text(FIRST_YEAR_OBSERVATION)
        expect(observations).to_contain_text(COLUMN_L_OBSERVATION)
        expect(imports.report_check(valid)).to_have_text(ImportMessages.VALID_FORMAT)
        expect(imports.report_check(invalid).locator("li")).not_to_have_count(0)
        expect(imports.match_next_step).to_have_count(0)
        expect(signed_in_page).not_to_have_url(REVIEW_URL)

    def test_a_tax_upload_keeps_taxpayer_and_spouse_apart_and_labels_anonymous_entries(
        self, signed_in_page: Page, tag: str
    ):
        # 1. Choose the 1.5% tax list and a CSV with a couple and an anonymous entry
        # 2. Send it for a format check
        # 3. Verification: the tax columns; the taxpayer and the spouse in their own columns
        #    with their addresses; the purpose and the amount with a decimal comma; the
        #    anonymous entry labelled as such
        taxpayer = TaxSubject("Anna", f"Podatniczka {tag}", "ul. Lipowa 1, 30-001 Kraków")
        spouse = TaxSubject("Jan", f"Małżonek {tag}", "ul. Lipowa 1, 30-001 Kraków")
        purpose = f"Na leczenie {tag}"
        imports = open_with_file(
            signed_in_page,
            ImportSource.TAX,
            f"{tag}.csv",
            tax_csv([TaxRow("1", taxpayer, spouse, purpose, TAX_AMOUNT), TaxRow("2")]),
        )
        ui_steps.submit_source_check(imports)
        expect(imports.report_headers).to_have_text(report_headers(ImportSource.TAX))
        couple = imports.report_row(TAX_FIRST_DATA_ROW)
        anonymous = imports.report_row(TAX_FIRST_DATA_ROW + 1)
        expect(imports.report_cell(couple, "Podatnik", ImportSource.TAX)).to_have_text(
            subject_text(taxpayer)
        )
        expect(imports.report_cell(couple, "Małżonek", ImportSource.TAX)).to_have_text(
            subject_text(spouse)
        )
        expect(imports.report_cell(couple, "Cel szczegółowy", ImportSource.TAX)).to_have_text(
            purpose
        )
        expect(imports.report_cell(couple, "Kwota przekazana", ImportSource.TAX)).to_have_text(
            TAX_AMOUNT
        )
        expect(imports.report_cell(anonymous, "Podatnik", ImportSource.TAX)).to_have_text(
            ImportMessages.ANONYMOUS
        )
        expect(imports.report_check(couple)).to_have_text(ImportMessages.VALID_FORMAT)

    @pytest.mark.parametrize("source", SOURCE_TYPES)
    def test_the_report_is_shown_without_expanding_anything(
        self, signed_in_page: Page, tag: str, source: str
    ):
        # 1. Choose the master database or the 1.5% tax list and a one-row CSV
        # 2. Send it for a format check, without clicking anything else
        # 3. Verification: the report row is visible straight away, and there is no
        #    collapsed "Szczegóły odczytu pliku" section to open; one region only is
        #    named "Raport wierszy importu", so a screen reader does not announce it twice
        imports = open_with_file(signed_in_page, source, f"{tag}.csv", one_row_file(source, tag))
        ui_steps.submit_source_check(imports)
        expect(imports.report).to_have_count(1)
        expect(imports.report_rows).to_have_count(1)
        expect(imports.report_rows).to_be_visible()
        expect(imports.report_details).to_have_count(0)

    def test_the_report_pages_through_more_rows_than_fit(self, signed_in_page: Page, tag: str):
        # 1. Choose the 1.5% tax list and a CSV one row longer than a report page
        # 2. Send it for a format check
        # 3. Check the first page, then show the next rows
        # 4. Verification: a full first page, then only the last row
        rows = [
            TaxRow(str(n), TaxSubject("Jan", f"Strona {tag} {n}")) for n in range(1, PAGED_ROWS + 1)
        ]
        imports = open_with_file(signed_in_page, ImportSource.TAX, f"{tag}.csv", tax_csv(rows))
        ui_steps.submit_source_check(imports)
        expect(imports.report_rows).to_have_count(IMPORT_PAGE_DEFAULT_LIMIT)
        imports.next_rows_button.click()
        expect(imports.report_rows).to_have_count(1)
        expect(imports.report_row(TAX_FIRST_DATA_ROW + PAGED_ROWS - 1)).to_be_visible()


@allure.feature("Import upload UI: document types")
class TestSourceErrors(BaseE2ETest):
    def test_content_sent_before_as_another_type_is_refused_as_a_duplicate(
        self, signed_in_page: Page, api: AlmaSpeiApi, tag: str
    ):
        # 1. Stage a 1.5% tax file through the API
        # 2. Choose the master database and the same content under another name
        # 3. Verification: the duplicate alert with a link to the import history
        content = tax_csv([TaxRow("1", TaxSubject("Jan", f"Duplikat {tag}"))])
        imports_steps.upload_staged(api, f"{tag}-tax.csv", content, source=ImportSource.TAX)
        imports = open_with_file(signed_in_page, ImportSource.MASTER, f"{tag}-master.csv", content)
        imports.check_button.click()
        expect(imports.alert_message).to_have_text(ImportMessages.DUPLICATE)
        expect(imports.history_link).to_be_visible()

    @pytest.mark.parametrize("source", SOURCE_TYPES)
    def test_a_file_over_5_mib_is_refused_before_sending(
        self, signed_in_page: Page, tag: str, source: str
    ):
        # 1. Choose the master database or the 1.5% tax list and a file over 5 MiB
        # 2. Verification: the Polish size alert, and the file cannot be sent
        content = tag.encode() + b"x" * IMPORT_FILE_LIMIT_BYTES
        imports = open_with_file(signed_in_page, source, f"{tag}.csv", content)
        expect(imports.alert_message).to_have_text(ImportMessages.FILE_SIZE)
        expect(imports.check_button).to_be_disabled()

    @pytest.mark.parametrize("source", SOURCE_TYPES)
    def test_content_over_the_server_limits_is_refused_in_polish(
        self, signed_in_page: Page, tag: str, source: str
    ):
        # 1. Choose the master database or the 1.5% tax list and a CSV with a cell over the
        #    server's cell limit
        # 2. Send it
        # 3. Verification: the server's Polish limit alert (413) and no report
        oversized = tag + "x" * CELL_LIMIT
        content = (
            master_csv([MasterRow(name=f"Jan {tag}", street=oversized)])
            if source == ImportSource.MASTER
            else tax_csv([TaxRow("1", TaxSubject("Jan", f"Limit {tag}", oversized))])
        )
        imports = open_with_file(signed_in_page, source, f"{tag}.csv", content)
        imports.check_button.click()
        expect(imports.alert_message).to_have_text(ImportMessages.TOO_LARGE)
        expect(imports.report).to_have_count(0)

    def test_a_failed_tax_analysis_is_retried_as_a_tax_list(self, signed_in_page: Page, tag: str):
        # 1. Choose the 1.5% tax list and a CSV whose header is not the tax layout
        # 2. Send it and wait for the failed analysis
        # 3. Confirm and retry the same file
        # 4. Verification: the type stays the tax list and the retry is a second attempt
        filename = f"{tag}.csv"
        content = tax_csv(
            [TaxRow("1", TaxSubject("Jan", f"Ponowienie {tag}"))], header=WRONG_TAX_HEADER
        )
        imports = open_with_file(signed_in_page, ImportSource.TAX, filename, content)
        imports.check_button.click()
        ui_steps.wait_for_import_state(imports, ImportMessages.STATE_FAILED)
        expect(imports.alert_message).to_have_text(ImportMessages.INVALID_FILE)
        expect(imports.chosen_source).to_have_text(ImportMessages.SOURCES[ImportSource.TAX])
        ui_steps.retry_source_check(imports, filename, content)
        expect(imports.summary_value(ImportMessages.ATTEMPT)).to_have_text(str(SECOND_ATTEMPT))
        expect(imports.chosen_source).to_have_text(ImportMessages.SOURCES[ImportSource.TAX])


def open_with_file(page: Page, source: str, filename: str, content: bytes) -> ImportsPage:
    """Open the upload screen, choose the document type and a ';'-separated CSV."""
    imports = ui_steps.choose_import_source(ui_steps.open_imports(page), source)
    return ui_steps.choose_import_file(imports, filename, content, CsvSeparator.SEMICOLON)


def one_row_file(source: str, tag: str) -> bytes:
    """A valid one-row CSV of the master database or of the 1.5% tax list."""
    if source == ImportSource.MASTER:
        return master_csv([MasterRow(name=f"Anna Widok {tag}")])
    return tax_csv([TaxRow("1", TaxSubject("Jan", f"Widok {tag}"))])


def report_headers(source: str) -> list[str]:
    return [
        ImportMessages.ROW_COLUMN,
        *ImportMessages.REPORT_COLUMNS[source],
        ImportMessages.CHECK_COLUMN,
    ]


def subject_text(subject: TaxSubject) -> str:
    """How the report shows a taxpayer or a spouse: "first surname, address"."""
    return f"{subject.first_name} {subject.surname}, {subject.address}"
