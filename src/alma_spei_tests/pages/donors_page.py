"""Page objects for the donor list and the donor card.

Mirrors src/ui/alma_spei/ui/donors/views.cljs (list) and detail_views.cljs
(card). Both render inside the auth panel once the "Darczyńcy" screen is
selected; the card replaces the list when a donor is opened. An active card
offers the merge and archive dialogs (task 71): a modal that searches another
active profile, compares the differing fields and confirms the merge, or
explains and confirms the archive. The card also shows the donor's
correspondence group and opens a native <dialog> to create or edit it
(correspondence_views.cljs).
"""

import re

from playwright.sync_api import Locator

from alma_spei_tests.pages.base_page import BasePage


class DonorMessages:
    """Exact Polish strings of the donor screens."""

    LIST_HEADING = "Darczyńcy"
    SEARCH_BUTTON = "Szukaj"
    CLEAR_FILTERS = "Wyczyść filtry"
    TABLE_REGION = "Tabela darczyńców"
    EMPTY = "Brak darczyńców spełniających wybrane warunki."
    OPEN_CARD_PREFIX = "Otwórz kartę: "
    ACTIVE = "Aktywny"
    ARCHIVED = "Archiwalny"
    #: entity-type -> table label (labels.cljs ``entity-types``)
    ENTITY_LABELS = {"individual": "Osoba", "business": "Firma", "organization": "Organizacja"}

    #: Profile field labels on the card (labels.cljs ``fields``).
    CITY_FIELD = "Miejscowość"
    PROVINCE_FIELD = "Województwo"
    #: The first option of the province list: no province (#92).
    NO_PROVINCE = "— nie podano —"
    #: How the card shows an empty profile field.
    EMPTY_VALUE = "—"

    BACK_TO_LIST = "Wróć do listy"
    EDIT = "Edytuj dane"
    SAVE = "Zapisz zmiany"
    CANCEL_EDIT = "Anuluj edycję"
    SAVED = "Zapisano zmiany."
    NO_PAYMENTS = "Brak wpłat dla tego darczyńcy."
    PAYMENTS_TABLE = "Wpłaty — tylko do odczytu"
    HISTORY_HEADING = "Historia zmian profilu"
    #: audit action -> history heading (labels.cljs ``actions``)
    ACTION_LABELS = {"create": "Utworzenie profilu", "update": "Edycja profilu"}

    # merge and archive (task 71)
    ARCHIVE = "Archiwizuj profil"
    MERGE = "Połącz z innym profilem"
    MERGE_SEARCH = "Nazwa aktywnego profilu"
    MERGE_SUMMARY = "Podsumowanie połączenia"
    KEPT_PROFILE = "Zostanie zachowany profil: "
    ARCHIVED_PROFILE = "Zostanie zarchiwizowany profil: "
    PAYMENTS_MOVE = "Cała historia wpłat zostanie przeniesiona do zachowanego profilu."
    SOURCE_PAYMENTS = "Wpłaty widoczne na karcie źródłowej: {count}."
    ARCHIVE_EXPLANATION = (
        "Profil zniknie z domyślnej listy aktywnych darczyńców. Wpłaty i historia zmian"
        " pozostaną przy tym profilu."
    )
    CANCEL = "Anuluj"
    CONFIRM_MERGE = "Potwierdź połączenie"
    CONFIRM_ARCHIVE = "Potwierdź archiwizację"
    MERGED = "Profile zostały połączone."
    ARCHIVED_NOTICE = "Profil został zarchiwizowany."
    STALE_PROFILE = "Dane profilu się zmieniły. Wczytaj aktualną kartę i porównaj profile ponownie."
    RELOAD_CARD = "Wczytaj aktualną kartę"

    @staticmethod
    def results_summary(first: int, last: int, total: int) -> str:
        return f"Wyniki: {first}–{last} z {total}"


class GroupUiMessages:
    """Exact Polish strings of the correspondence group section and dialog."""

    SECTION = "Grupa korespondencyjna"
    NO_GROUP = "Ten darczyńca nie należy do grupy korespondencyjnej."
    HEADER_LABEL = "Nagłówek: "
    PRIMARY_MARK = "— główny adresat"
    CREATE = "Utwórz grupę"
    EDIT = "Edytuj grupę"
    CREATE_HEADING = "Utwórz grupę korespondencyjną"
    EDIT_HEADING = "Edytuj grupę korespondencyjną"
    PAYMENTS_STAY_APART = (
        "Grupa dotyczy tylko wspólnej korespondencji. "
        "Historia wpłat każdego darczyńcy pozostaje osobna."
    )
    HEADER_FIELD = "Nagłówek przesyłki"
    PRIMARY_FIELD = "Główny adresat"
    SUGGESTIONS = "Podpowiedzi spod tego samego adresu"
    SEARCH = "Wyszukaj aktywnego darczyńcę"
    SEARCH_FIELD = "Nazwa, nazwisko lub adres"
    SEARCH_BUTTON = "Szukaj"
    SAVE = "Zapisz grupę"
    DISSOLVE = "Rozwiąż grupę"
    CANCEL = "Anuluj"
    SAVED = "Zapisano zmiany grupy korespondencyjnej."
    DISSOLVE_QUESTION = "W grupie pozostanie mniej niż dwóch członków. Rozwiązać grupę?"


class DonorListPage(BasePage):
    @property
    def heading(self) -> Locator:
        return self.page.get_by_role("heading", name=DonorMessages.LIST_HEADING, exact=True)

    @property
    def search_input(self) -> Locator:
        return self.page.locator("#donor-search")

    @property
    def entity_type_select(self) -> Locator:
        return self.page.locator("#donor-type")

    @property
    def status_select(self) -> Locator:
        return self.page.locator("#donor-status")

    @property
    def table(self) -> Locator:
        return self.page.get_by_role("region", name=DonorMessages.TABLE_REGION)

    @property
    def rows(self) -> Locator:
        return self.table.locator("tr.donor-row")

    @property
    def empty_message(self) -> Locator:
        return self.table.get_by_text(DonorMessages.EMPTY, exact=True)

    @property
    def results_summary(self) -> Locator:
        return self.page.locator('nav.donor-pagination [role="status"]')

    def row(self, name: str) -> Locator:
        return self.rows.filter(has=self.open_card_button(name))

    def open_card_button(self, name: str) -> Locator:
        return self.page.get_by_role(
            "button", name=f"{DonorMessages.OPEN_CARD_PREFIX}{name}", exact=True
        )

    def row_cells(self, name: str) -> list[str]:
        return [text.strip() for text in self.row(name).locator("td").all_inner_texts()]

    def search(self, text: str):
        self.search_input.fill(text)
        self.page.get_by_role("button", name=DonorMessages.SEARCH_BUTTON).click()

    def filter_by_type(self, entity_type: str):
        self.entity_type_select.select_option(entity_type)

    def filter_by_status(self, status: str):
        self.status_select.select_option(status)

    def open_card(self, name: str):
        self.open_card_button(name).click()


class DonorCardPage(BasePage):
    @property
    def heading(self) -> Locator:
        return self.page.locator("#donor-detail-heading")

    @property
    def edit_button(self) -> Locator:
        return self.page.get_by_role("button", name=DonorMessages.EDIT)

    @property
    def save_button(self) -> Locator:
        return self.page.get_by_role("button", name=DonorMessages.SAVE)

    @property
    def back_button(self) -> Locator:
        return self.page.get_by_role("button", name=DonorMessages.BACK_TO_LIST)

    @property
    def saved_notice(self) -> Locator:
        return self.page.get_by_text(DonorMessages.SAVED, exact=True)

    @property
    def no_payments(self) -> Locator:
        return self.page.get_by_text(DonorMessages.NO_PAYMENTS, exact=True)

    @property
    def history_section(self) -> Locator:
        return self.page.locator("section").filter(
            has=self.page.get_by_role("heading", name=DonorMessages.HISTORY_HEADING)
        )

    @property
    def history_entries(self) -> Locator:
        return self.history_section.locator("article h4")

    def edit_field(self, field: str) -> Locator:
        """The edit-form input for a kebab-case field, e.g. ``"name"``."""
        return self.page.locator(f"#donor-edit-{field}")

    def field_error(self, field: str) -> Locator:
        return self.page.locator(f"#donor-edit-{field}-error")

    def profile_value(self, label: str) -> Locator:
        """The <dd> shown for a profile field label (labels.cljs ``fields``)."""
        return (
            self.page.locator("dl.donor-profile > div")
            .filter(has=self.page.locator("dt", has_text=label))
            .locator("dd")
        )

    # --- merge and archive (task 71) ---------------------------------------------
    @property
    def archive_button(self) -> Locator:
        return self.page.get_by_role("button", name=DonorMessages.ARCHIVE, exact=True)

    @property
    def merge_button(self) -> Locator:
        return self.page.get_by_role("button", name=DonorMessages.MERGE, exact=True)

    @property
    def dialog(self) -> Locator:
        return self.page.get_by_role("dialog")

    @property
    def merge_search(self) -> Locator:
        return self.dialog.get_by_label(DonorMessages.MERGE_SEARCH)

    def merge_candidate(self, name: str) -> Locator:
        """A search result: "name, city, street"."""
        return self.dialog.get_by_role("button", name=re.compile(rf"^{re.escape(name)}(,|$)"))

    @property
    def merge_summary(self) -> Locator:
        return self.dialog.get_by_role("region", name=DonorMessages.MERGE_SUMMARY)

    def merge_choice(self, field: str) -> Locator:
        """The source-or-target choice of one differing field (kebab-case name)."""
        return self.dialog.locator(f"#merge-choice-{field}")

    @property
    def merge_choices(self) -> Locator:
        return self.dialog.locator("select[id^='merge-choice-']")

    @property
    def cancel_button(self) -> Locator:
        return self.dialog.get_by_role("button", name=DonorMessages.CANCEL, exact=True)

    @property
    def confirm_merge_button(self) -> Locator:
        return self.dialog.get_by_role("button", name=DonorMessages.CONFIRM_MERGE)

    @property
    def confirm_archive_button(self) -> Locator:
        return self.dialog.get_by_role("button", name=DonorMessages.CONFIRM_ARCHIVE)

    @property
    def dialog_alert(self) -> Locator:
        return self.dialog.get_by_role("alert")

    @property
    def reload_card_button(self) -> Locator:
        return self.dialog.get_by_role("button", name=DonorMessages.RELOAD_CARD)

    def notice(self, text: str) -> Locator:
        return self.page.get_by_role("status").filter(has_text=text)

    @property
    def payment_rows(self) -> Locator:
        """The payment rows of the card's history table."""
        return self.page.get_by_role("table", name=DonorMessages.PAYMENTS_TABLE).locator("tbody tr")

    # --- correspondence group ------------------------------------------------------
    @property
    def group_section(self) -> Locator:
        return self.page.get_by_role("region", name=GroupUiMessages.SECTION)

    @property
    def group_header(self) -> Locator:
        """The mailing header shown in the section (bold after "Nagłówek: ")."""
        return self.group_section.locator("p", has_text=GroupUiMessages.HEADER_LABEL).locator(
            "strong"
        )

    @property
    def group_members(self) -> Locator:
        """One list item per member: a button with the name, the primary one marked."""
        return self.group_section.get_by_role("listitem")

    def group_member(self, name: str) -> Locator:
        return self.group_members.filter(has=self.page.get_by_role("button", name=name))

    def group_button(self, label: str) -> Locator:
        """ "Utwórz grupę" or "Edytuj grupę"."""
        return self.group_section.get_by_role("button", name=label, exact=True)

    @property
    def group_dialog(self) -> Locator:
        return self.page.locator("dialog.correspondence-dialog")

    @property
    def group_header_input(self) -> Locator:
        return self.group_dialog.get_by_label(GroupUiMessages.HEADER_FIELD)

    @property
    def group_primary_select(self) -> Locator:
        return self.group_dialog.get_by_label(GroupUiMessages.PRIMARY_FIELD)

    @property
    def group_suggestions(self) -> Locator:
        return self.group_dialog.get_by_role("region", name=GroupUiMessages.SUGGESTIONS)

    @property
    def group_search(self) -> Locator:
        return self.group_dialog.get_by_role("region", name=GroupUiMessages.SEARCH)

    def group_checkbox(self, name: str, within: Locator | None = None) -> Locator:
        """The checkbox of a donor, labelled "name, street, postal code, city"."""
        scope = within if within is not None else self.group_dialog
        return scope.get_by_role("checkbox", name=re.compile(rf"^{re.escape(name)},"))

    def group_dialog_button(self, label: str) -> Locator:
        return self.group_dialog.get_by_role("button", name=label, exact=True)

    def start_editing(self):
        self.edit_button.click()

    def set_field(self, field: str, value: str):
        self.edit_field(field).fill(value)

    def choose_field(self, field: str, value: str):
        """Pick an option of a listed field (``""`` is the empty first option)."""
        self.edit_field(field).select_option(value)

    def save(self):
        self.save_button.click()
