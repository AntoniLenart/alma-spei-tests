"""Page object for the financial reports screen ("Zestawienia finansowe" in the sidebar).

Mirrors src/ui/alma_spei/ui/reports/views.cljs. Two sections: "Wpłaty bankowe"
(a filter form, the totals and payments tables and the CSV/XLSX downloads of the
applied filters) and "Dane źródłowe" (a picker of tax and master imports and the
evidence of the chosen one). Changing the filters after showing the report asks to
apply them and disables the downloads.
"""

from playwright.sync_api import Locator

from alma_spei_tests.pages.base_page import BasePage
from alma_spei_tests.pages.login_page import LoginPage


class ReportMessages:
    """The exact Polish strings of the financial reports screen."""

    NAV = "Zestawienia finansowe"
    HEADING = "Zestawienia finansowe"
    BANK_SECTION = "Wpłaty bankowe"
    SOURCE_SECTION = "Dane źródłowe"
    FROM = "Data od"
    TO = "Data do"
    GRAIN = "Grupowanie"
    MONTHLY = "Miesięczne"
    YEARLY = "Roczne"
    MINIMUM = "Minimalna kwota"
    DONOR_STATUS = "Status darczyńcy"
    SHOW_REPORT = "Pokaż zestawienie"
    DOWNLOAD_CSV = "Pobierz CSV"
    DOWNLOAD_XLSX = "Pobierz XLSX"
    TOTALS_TABLE = "Sumy wpłat bankowych"
    PAYMENTS_TABLE = "Wpłaty bankowe"
    NO_PAYMENTS = "Brak wpłat spełniających kryteria."
    APPLY_FILTERS = "Zastosuj zmienione filtry, aby odświeżyć zestawienie i pobrać plik."
    OPEN_DONOR = "Otwórz kartę"
    SOURCE_FILE = "Plik źródłowy"
    SHOW_SOURCES = "Pokaż dane źródłowe"
    TAX_SOURCE_TABLE = "Wykaz 1,5%"
    ANONYMOUS = "Anonimowy"
    WITH_SUBJECTS = "Z danymi"
    GIVEN = "Podano"
    MISSING = "Brak"
    #: A source row of a CSV import (one worksheet).
    SOURCE_ROW = "Arkusz 1, wiersz {row}"


class ReportsPage(BasePage):
    path = "/"

    def open_from_nav(self) -> "ReportsPage":
        """Open the app and switch to the financial reports screen."""
        LoginPage(self.page).open().nav_button(ReportMessages.NAV).click()
        return self

    @property
    def heading(self) -> Locator:
        return self.page.get_by_role("heading", name=ReportMessages.HEADING, exact=True)

    def section_button(self, label: str) -> Locator:
        group = self.page.get_by_role("group", name="Rodzaj zestawienia", exact=True)
        return group.get_by_role("button", name=label, exact=True)

    # --- bank payments --------------------------------------------------------------
    def field(self, label: str) -> Locator:
        """A text or date input by its label."""
        return self.page.get_by_label(label, exact=True)

    def select(self, label: str) -> Locator:
        """A select by its accessible name. Its label element also holds the option texts,
        so a label lookup would not match it exactly."""
        return self.page.get_by_role("combobox", name=label, exact=True)

    @property
    def show_report(self) -> Locator:
        return self.page.get_by_role("button", name=ReportMessages.SHOW_REPORT, exact=True)

    def show_year(self, year: int, *, minimum: str | None = None) -> "ReportsPage":
        """Show the monthly bank report of ``year`` (optionally from a minimum amount)."""
        self.field(ReportMessages.FROM).fill(f"{year:04d}-01-01")
        self.field(ReportMessages.TO).fill(f"{year:04d}-12-31")
        if minimum is not None:
            self.field(ReportMessages.MINIMUM).fill(minimum)
        self.show_report.click()
        return self

    def table_rows(self, caption: str) -> Locator:
        return self.page.get_by_role("table", name=caption, exact=True).locator("tbody tr")

    @property
    def errors(self) -> Locator:
        return self.page.get_by_role("alert").locator("li")

    def status(self, text: str) -> Locator:
        return self.page.get_by_role("status").filter(has_text=text)

    @property
    def download_csv(self) -> Locator:
        return self.page.get_by_role("button", name=ReportMessages.DOWNLOAD_CSV, exact=True)

    @property
    def download_xlsx(self) -> Locator:
        return self.page.get_by_role("button", name=ReportMessages.DOWNLOAD_XLSX, exact=True)

    # --- source data ----------------------------------------------------------------
    def open_sources(self) -> "ReportsPage":
        self.section_button(ReportMessages.SOURCE_SECTION).click()
        return self

    @property
    def source_file(self) -> Locator:
        return self.select(ReportMessages.SOURCE_FILE)

    def source_option(self, filename: str) -> Locator:
        """The picker option of the import uploaded as ``filename``."""
        return self.source_file.locator("option").filter(has_text=f"{filename} · ")

    @property
    def show_sources(self) -> Locator:
        return self.page.get_by_role("button", name=ReportMessages.SHOW_SOURCES, exact=True)
