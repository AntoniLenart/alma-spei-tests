"""Page object for the import upload screen (tasks 36 and 68).

Mirrors src/ui/alma_spei/ui/imports/views.cljs. The screen is reached from the
sidebar ("Nowy import") or the Start screen ("Importuj przelewy") and shows the
import steps and the upload form: the document type (a bank statement by
default, the master database or the 1.5% tax list), the file, the CSV separator
and, for a bank statement only, the source settings confirmed once per file
(currency, optionally the type of new donors). A bank upload hands those
settings to the automatic matching and opens the import summary on the review
screen. A master or tax upload ends at its paged validation report on this
screen. A rejected or failed analysis stays here with its alert (and, for a
failed batch, its summary and a confirmed retry that keeps the document type).
"""

import re

from playwright.sync_api import Locator

from alma_spei_tests.constants import ImportSource
from alma_spei_tests.pages.base_page import BasePage
from alma_spei_tests.pages.login_page import LoginPage

#: The step shown as current in the shared import step indicator.
CURRENT_STEP = "ol.import-steps li[aria-current='step']"


class ImportMessages:
    """Exact Polish strings of the upload screen."""

    NAV = "Nowy import"
    HEADING = "Import danych"
    SYNTHETIC_NOTE = "Wersja testowa. Używaj wyłącznie danych syntetycznych."
    #: The import steps of a bank statement, in order; the current one is marked
    #: ``aria-current="step"``.
    STEPS = ("Plik", "Sprawdzenie danych", "Weryfikacja", "Podsumowanie", "Zatwierdzenie")
    #: The steps of a master or tax upload, which ends at the validation report.
    SOURCE_STEPS = ("Plik", "Sprawdzenie danych")
    SOURCE_LABEL = "Typ dokumentu"
    #: The document types offered, by source.
    SOURCES: dict[str, str] = {
        ImportSource.BANK: "Wyciąg bankowy",
        ImportSource.MASTER: "Baza główna",
        ImportSource.TAX: "Wykaz 1,5%",
    }
    #: The column instructions shown for each document type.
    FORMAT_HELP: dict[str, str] = {
        ImportSource.BANK: (
            "Cztery kolumny bez nagłówka: data, nadawca i adres, opis, kwota. Daty RRRR-MM-DD"
            " lub DD.MM.RRRR. Kwoty bez separatorów tysięcy."
        ),
        ImportSource.MASTER: (
            "Nagłówek w wierszu 1. Kolumny A–F zawierają pełną nazwę, ulicę, kod pocztowy,"
            " miejscowość, województwo i płeć. G–K zawierają lata 2021–2025, a L–X pozostałe"
            " obserwacje. Kolumna Y zawiera sumę. Prześlij kopię z samymi wartościami."
        ),
        ImportSource.TAX: (
            "Nagłówek w wierszu 3, dane od wiersza 4. Kolumny A–I zawierają kolejno numer, imię,"
            " nazwisko i adres podatnika, imię, nazwisko i adres małżonka, cel szczegółowy oraz"
            " przekazaną kwotę. Dane osobowe mogą pozostać puste."
        ),
    }
    UPLOAD_BUTTON = "Prześlij i dopasuj automatycznie"
    #: The submit button of a master or tax upload.
    CHECK_BUTTON = "Prześlij i sprawdź plik"
    RETRY_BUTTON = "Ponów analizę tego samego pliku"
    RETRY_CONFIRMATION = "Potwierdzam ponowną analizę pliku o identycznej zawartości."
    #: After a failed analysis a corrected file is sent as a new import (task 82).
    NEW_IMPORT_BUTTON = "Prześlij jako nowy import"
    RECOVERY_HINT = "Poprawiony plik możesz przesłać jako nowy import, także pod tą samą nazwą."

    # summary <dt> labels (shown for a failed batch)
    ATTEMPT = "Próba"
    STATUS = "Status"

    # batch state labels
    STATE_FAILED = "Analiza zakończona błędem"

    # alerts
    WRONG_FILE_TYPE = "Wybierz plik CSV lub XLSX."
    DUPLICATE = (
        "Ten plik został już przesłany, także jeśli wcześniej miał inną nazwę. "
        "Kolejny import nie został utworzony."
    )
    OPEN_HISTORY = "Otwórz historię importów"
    INVALID_FILE = "Nie można odczytać pliku. Sprawdź układ kolumn, daty i kwoty."
    #: A bank CSV row with more columns than expected (task 85).
    COLUMN_COUNT = (
        "Wiersz {row} pliku CSV ma {actual} kolumn. Oczekiwana liczba kolumn to {expected}."
        " Sprawdź separator."
    )
    #: The server's 413 (a file or cell over its limits).
    TOO_LARGE = "Przekroczono limit pliku lub jego zawartości. Wybierz mniejszy plik."
    #: The browser's own check of an empty file or one over 5 MiB.
    FILE_SIZE = "Plik musi być niepusty i mieć rozmiar do 5 MiB."

    # validation report
    REPORT = "Raport wierszy importu"
    #: The collapsed section that holds the report table.
    REPORT_DETAILS = "Szczegóły odczytu pliku"
    #: The row column of the report: the row number of a CSV, "sheet / row" of an XLSX.
    ROW_COLUMN = "Wiersz"
    XLSX_ROW_COLUMN = "Arkusz / wiersz"
    CHECK_COLUMN = "Weryfikacja formatu"
    #: The data columns of the report, by source (between the row and the check).
    REPORT_COLUMNS: dict[str, tuple[str, ...]] = {
        ImportSource.BANK: ("Data", "Nadawca i adres", "Opis", "Kwota", "Waluta"),
        ImportSource.MASTER: (
            "Pełna nazwa",
            "Ulica",
            "Kod pocztowy",
            "Miejscowość",
            "Województwo",
            "Płeć",
            "Obserwacje źródłowe",
        ),
        ImportSource.TAX: ("Podatnik", "Małżonek", "Cel szczegółowy", "Kwota przekazana"),
    }
    VALID_FORMAT = "Poprawny format"
    ANONYMOUS = "Wpis anonimowy"
    #: An observation without a year is labelled with its column number.
    OBSERVATION_COLUMN = "Kolumna {column}"
    NEXT_ROWS = "Następne wiersze"
    #: The bank-only next step, which a master or tax report never offers.
    MATCH_NEXT_STEP = "Następny krok: dopasuj darczyńców"


class ImportsPage(BasePage):
    path = "/"

    def open_from_nav(self) -> "ImportsPage":
        """Open the app and switch to the upload screen."""
        LoginPage(self.page).open().nav_button(ImportMessages.NAV).click()
        return self

    # --- import steps -----------------------------------------------------------
    @property
    def step_labels(self) -> Locator:
        """The step names, without their numbers."""
        return self.page.get_by_role("list", name="Etapy importu").locator(
            "li > span:not(.step-number)"
        )

    @property
    def current_step(self) -> Locator:
        return self.page.locator(CURRENT_STEP)

    # --- form -----------------------------------------------------------------
    @property
    def heading(self) -> Locator:
        return self.page.get_by_role("heading", name=ImportMessages.HEADING, exact=True)

    @property
    def synthetic_note(self) -> Locator:
        return self.page.get_by_text(ImportMessages.SYNTHETIC_NOTE, exact=True)

    @property
    def source_select(self) -> Locator:
        """The document type: bank statement, master database or 1.5% tax list."""
        return self.page.get_by_role("combobox", name=ImportMessages.SOURCE_LABEL)

    @property
    def chosen_source(self) -> Locator:
        """The label of the selected document type."""
        return self.source_select.locator("option:checked")

    @property
    def format_help(self) -> Locator:
        """The column instructions of the chosen document type."""
        return self.page.locator("details.format-help > p").first

    @property
    def file_input(self) -> Locator:
        return self.page.locator("#import-file")

    @property
    def separator_select(self) -> Locator:
        return self.page.locator("#import-separator")

    @property
    def currency_select(self) -> Locator:
        """The file's currency, chosen from the approved list once for every transfer in it."""
        return self.page.locator("#import-currency")

    @property
    def donor_type_select(self) -> Locator:
        """The optional type of new donors in this file (blank: ask for each)."""
        return self.page.locator("#import-donor-type")

    @property
    def upload_button(self) -> Locator:
        return self.page.get_by_role("button", name=ImportMessages.UPLOAD_BUTTON)

    @property
    def check_button(self) -> Locator:
        """Submit of a master or tax upload."""
        return self.page.get_by_role("button", name=ImportMessages.CHECK_BUTTON)

    @property
    def new_import_button(self) -> Locator:
        return self.page.get_by_role("button", name=ImportMessages.NEW_IMPORT_BUTTON)

    @property
    def recovery_hint(self) -> Locator:
        return self.page.get_by_text(ImportMessages.RECOVERY_HINT, exact=True)

    @property
    def retry_button(self) -> Locator:
        return self.page.get_by_role("button", name=ImportMessages.RETRY_BUTTON)

    @property
    def retry_confirmation(self) -> Locator:
        return self.page.get_by_role("checkbox", name=ImportMessages.RETRY_CONFIRMATION)

    @property
    def alert(self) -> Locator:
        return self.page.locator("section.import-screen").get_by_role("alert")

    @property
    def alert_message(self) -> Locator:
        """The alert's text without its links (task 40 adds a history link to some)."""
        return self.alert.locator("p")

    @property
    def history_link(self) -> Locator:
        return self.alert.get_by_role("link", name=ImportMessages.OPEN_HISTORY)

    def choose_file(self, filename: str, content: bytes):
        self.file_input.set_input_files(
            {"name": filename, "mimeType": "application/octet-stream", "buffer": content}
        )

    def choose_separator(self, separator: str):
        self.separator_select.select_option(separator)

    def choose_source(self, source: str):
        self.source_select.select_option(label=ImportMessages.SOURCES[source])

    # --- validation report ---------------------------------------------------------
    @property
    def report(self) -> Locator:
        """The scrollable region around the report table.

        A master or tax report sits in a section with the same accessible name, so the
        innermost region (the last in document order) is the one with the table.
        """
        return self.page.get_by_role("region", name=ImportMessages.REPORT).last

    @property
    def report_details(self) -> Locator:
        """The collapsed "Szczegóły odczytu pliku" section (a bank statement only)."""
        return self.page.locator("details").filter(
            has=self.page.locator("summary", has_text=ImportMessages.REPORT_DETAILS)
        )

    @property
    def report_headers(self) -> Locator:
        return self.report.locator("thead th")

    @property
    def report_rows(self) -> Locator:
        """The data rows of the current page (not the empty-page placeholder)."""
        return self.report.locator("tbody tr").filter(has=self.page.locator("th[scope='row']"))

    def report_row(self, row: int, worksheet: int | None = None) -> Locator:
        """The report row of a physical row: ``4`` in a CSV, ``1 / 4`` in an XLSX sheet."""
        label = str(row) if worksheet is None else f"{worksheet} / {row}"
        return self.report_rows.filter(
            has=self.page.locator("th[scope='row']", has_text=_exactly(label))
        )

    def report_cell(self, row: Locator, column: str, source: str) -> Locator:
        """The cell of a data column (as named in ``REPORT_COLUMNS``) in a report row."""
        return row.locator("td").nth(ImportMessages.REPORT_COLUMNS[source].index(column))

    def report_check(self, row: Locator) -> Locator:
        """The format check cell: "Poprawny format" or the list of Polish errors."""
        return row.locator("td").last

    @property
    def next_rows_button(self) -> Locator:
        return self.page.get_by_role("button", name=ImportMessages.NEXT_ROWS)

    @property
    def match_next_step(self) -> Locator:
        return self.page.get_by_role("heading", name=ImportMessages.MATCH_NEXT_STEP)

    # --- summary of a failed batch ----------------------------------------------
    def summary_value(self, label: str) -> Locator:
        return (
            self.page.locator("dl.import-summary > div")
            .filter(has=self.page.locator("dt", has_text=_exactly(label)))
            .locator("dd")
        )


def _exactly(text: str) -> re.Pattern[str]:
    """A whole-text match for ``has_text`` (which otherwise matches substrings)."""
    return re.compile(rf"^\s*{re.escape(text)}\s*$")
