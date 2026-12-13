"""Page object for the mailing-list screen ("Listy wysyłkowe" in the sidebar).

Mirrors src/ui/alma_spei/ui/mailings/views.cljs. Optional bank and tax year
fields, "Pokaż podgląd" for the envelope counts and a paged recipient table, the
CSV and XLSX downloads of the applied preview, and the export history. Changing
the filters after a preview asks for a new one and disables the downloads.
"""

from playwright.sync_api import Locator

from alma_spei_tests.pages.base_page import BasePage
from alma_spei_tests.pages.login_page import LoginPage


class MailingMessages:
    """The exact Polish strings of the mailing-list screen."""

    NAV = "Listy wysyłkowe"
    HEADING = "Listy wysyłkowe"
    BANK_YEAR = "Rok wpłaty bankowej"
    TAX_YEAR = "Rok podatkowy 1,5%"
    PREVIEW = "Pokaż podgląd"
    DOWNLOAD_CSV = "Pobierz CSV"
    DOWNLOAD_XLSX = "Pobierz XLSX"
    SUMMARY = "Podsumowanie listy"
    ENVELOPES = "Koperty"
    SKIPPED_PROFILES = "Pominięte profile bez pełnego adresu"
    SKIPPED_GROUPS = "Pominięte grupy bez pełnego adresu"
    RECIPIENTS = "Odbiorcy wysyłki"
    SINGLE_RECIPIENT = "Pojedynczy odbiorca"
    GROUP_RECIPIENT = "Grupa korespondencyjna"
    FILTERS_CHANGED = "Kryteria się zmieniły. Wczytaj podgląd ponownie."
    DOWNLOAD_STARTED = "Rozpoczęto pobieranie pliku."
    HISTORY_HEADING = "Historia eksportów"
    REFRESH_HISTORY = "Odśwież historię"
    HISTORY_TABLE = "Wygenerowane listy"
    #: The criteria column of a history entry filtered by a bank year.
    BANK_YEAR_CRITERIA = "Rok wpłaty {year}"


class MailingsPage(BasePage):
    path = "/"

    def open_from_nav(self) -> "MailingsPage":
        """Open the app and switch to the mailing-list screen."""
        LoginPage(self.page).open().nav_button(MailingMessages.NAV).click()
        return self

    # --- filters ----------------------------------------------------------------
    @property
    def heading(self) -> Locator:
        return self.page.get_by_role("heading", name=MailingMessages.HEADING, exact=True)

    @property
    def bank_year(self) -> Locator:
        return self.page.get_by_label(MailingMessages.BANK_YEAR, exact=True)

    @property
    def tax_year(self) -> Locator:
        return self.page.get_by_label(MailingMessages.TAX_YEAR, exact=True)

    @property
    def preview_button(self) -> Locator:
        return self.page.get_by_role("button", name=MailingMessages.PREVIEW, exact=True)

    def preview(self, *, bank_year: int | str | None = None) -> "MailingsPage":
        if bank_year is not None:
            self.bank_year.fill(str(bank_year))
        self.preview_button.click()
        return self

    # --- the preview ------------------------------------------------------------
    def summary_value(self, term: str) -> Locator:
        """The count next to ``term`` in the list summary."""
        summary = self.page.get_by_label(MailingMessages.SUMMARY, exact=True)
        return (
            summary.locator("div").filter(has=self.page.get_by_text(term, exact=True)).locator("dd")
        )

    @property
    def recipient_rows(self) -> Locator:
        table = self.page.get_by_role("table", name=MailingMessages.RECIPIENTS, exact=True)
        return table.locator("tbody tr")

    @property
    def errors(self) -> Locator:
        return self.page.get_by_role("alert").locator("li")

    @property
    def filters_changed(self) -> Locator:
        return self.page.get_by_text(MailingMessages.FILTERS_CHANGED, exact=True)

    @property
    def download_csv(self) -> Locator:
        return self.page.get_by_role("button", name=MailingMessages.DOWNLOAD_CSV, exact=True)

    @property
    def download_xlsx(self) -> Locator:
        return self.page.get_by_role("button", name=MailingMessages.DOWNLOAD_XLSX, exact=True)

    @property
    def download_started(self) -> Locator:
        return self.page.get_by_text(MailingMessages.DOWNLOAD_STARTED, exact=True)

    # --- the history ------------------------------------------------------------
    @property
    def history_heading(self) -> Locator:
        return self.page.get_by_role("heading", name=MailingMessages.HISTORY_HEADING, exact=True)

    @property
    def history_rows(self) -> Locator:
        table = self.page.get_by_role("table", name=MailingMessages.HISTORY_TABLE, exact=True)
        return table.locator("tbody tr")
