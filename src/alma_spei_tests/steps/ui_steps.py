"""Reusable steps for the Polish UI (shell, auth panel, donor and import screens)."""

from playwright.sync_api import Locator, Page, Response, Route, expect

from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.constants import REVIEW_CURRENCY, ApiPath, ContentType, DonorStatusFilter
from alma_spei_tests.data import DonorProfile, Financial
from alma_spei_tests.pages import (
    AccountsPage,
    AppPage,
    DonorCardPage,
    DonorListPage,
    DonorMessages,
    ExecutionMessages,
    ExecutionPage,
    GroupUiMessages,
    ImportMessages,
    ImportsPage,
    LoginPage,
    ReviewMessages,
    ReviewPage,
)
from alma_spei_tests.steps import step


# --- form controls ------------------------------------------------------------
def tick(checkbox: Locator):
    """Click a checkbox and wait until it shows as checked.

    The app's checkboxes are controlled by Reagent/re-frame state that renders
    on the next animation frame, so ``Locator.check()`` (which verifies the
    state right after its click) reports a false failure.
    """
    checkbox.click()
    expect(checkbox).to_be_checked()


# --- shell --------------------------------------------------------------------
def _is_readiness_probe(response: Response) -> bool:
    return response.url.endswith(ApiPath.HEALTH_READY)


@step("Open the application shell and wait for its health check")
def open_application(page: Page) -> AppPage:
    with page.expect_response(_is_readiness_probe):
        app = AppPage(page).open()
    return app


@step("Make the readiness probe answer HTTP {status} with {body}")
def fake_readiness(page: Page, status: int, body: str):
    """Route the shell's health check to a canned answer (the backend is untouched)."""

    def answer(route: Route):
        route.fulfill(status=status, content_type=ContentType.JSON, body=body)

    page.route(f"**{ApiPath.HEALTH_READY}", answer)


@step("Let the readiness probe reach the backend again")
def restore_readiness(page: Page):
    page.unroute(f"**{ApiPath.HEALTH_READY}")


@step("Re-check the connection from the notice")
def trigger_recheck(app: AppPage) -> AppPage:
    with app.page.expect_response(_is_readiness_probe):
        app.recheck_button.click()
    return app


# --- dialogs ------------------------------------------------------------------
@step("Accept the next browser confirmation")
def confirm_next_dialog(page: Page):
    """Save and reset ask ``window.confirm`` first; accept the next one."""
    page.once("dialog", lambda dialog: dialog.accept())


# --- auth panel ---------------------------------------------------------------
@step("Hand the API session's cookies to the browser")
def share_session_with_browser(page: Page, api: AlmaSpeiApi, base_url: str):
    """Sign the browser in as the API session's user without a UI login.

    Logins are throttled per client address, so e2e tests that are not about
    logging in reuse an existing session instead of spending login attempts.
    """
    page.context.add_cookies(
        [
            {"name": name, "value": value, "url": base_url}
            for name, value in api.session.cookies().items()
        ]
    )


@step("Open the login form")
def open_login(page: Page) -> LoginPage:
    login = LoginPage(page).open()
    expect(login.login_heading).to_be_visible()
    return login


@step("Log in through the form as {username}")
def log_in_via_form(login: LoginPage, username: str, password: str) -> LoginPage:
    login.log_in(username, password)
    return login


@step("Change the temporary password through the form")
def change_password_via_form(
    login: LoginPage, current: str, new: str, confirmation: str | None = None
) -> LoginPage:
    expect(login.password_form).to_be_visible()
    login.change_password(current, new, confirmation)
    return login


@step("Wait until signed in as {display_name}")
def wait_until_signed_in(login: LoginPage, display_name: str) -> LoginPage:
    expect(login.signed_in_as(display_name)).to_be_visible()
    return login


@step("Log out through the nav")
def log_out_via_nav(login: LoginPage) -> LoginPage:
    login.logout_button.click()
    expect(login.login_heading).to_be_visible()
    return login


# --- donors -------------------------------------------------------------------
@step("Open the donor list")
def open_donor_list(page: Page) -> DonorListPage:
    login = LoginPage(page).open()
    login.donors_nav.click()
    donors = DonorListPage(page)
    expect(donors.heading).to_be_visible()
    return donors


@step("Search donors for '{text}'")
def search_donors(donors: DonorListPage, text: str) -> DonorListPage:
    donors.search(text)
    return donors


@step("Wait until the list shows {count} donor(s)")
def wait_for_row_count(donors: DonorListPage, count: int) -> DonorListPage:
    expect(donors.rows).to_have_count(count)
    return donors


@step("Open the card of donor '{name}'")
def open_donor_card(donors: DonorListPage, name: str) -> DonorCardPage:
    donors.open_card(name)
    card = DonorCardPage(donors.page)
    expect(card.heading).to_have_text(name)
    return card


@step("Open the merge dialog and choose '{target_name}' as the profile to keep")
def choose_merge_target(card: DonorCardPage, search: str, target_name: str) -> DonorCardPage:
    card.merge_button.click()
    card.merge_search.fill(search)
    card.dialog.get_by_role("button", name=DonorMessages.SEARCH_BUTTON).click()
    card.merge_candidate(target_name).click()
    expect(card.merge_summary).to_be_visible()
    return card


@step("Choose '{choice}' for every differing field")
def choose_every_merge_field(card: DonorCardPage, choice: str) -> DonorCardPage:
    for select in card.merge_choices.all():
        select.select_option(choice)
    return card


@step("Archive the open donor card through its dialog")
def archive_via_dialog(card: DonorCardPage) -> DonorCardPage:
    card.archive_button.click()
    expect(card.dialog).to_contain_text(DonorMessages.ARCHIVE_EXPLANATION)
    card.confirm_archive_button.click()
    expect(card.notice(DonorMessages.ARCHIVED_NOTICE)).to_be_visible()
    return card


@step("Open the correspondence group dialog with '{label}'")
def open_group_dialog(card: DonorCardPage, label: str) -> DonorCardPage:
    """Open the dialog from the card's group section ("Utwórz grupę" or "Edytuj grupę")."""
    card.group_button(label).click()
    expect(card.group_dialog).to_be_visible()
    return card


@step("Tick '{name}' in the correspondence group dialog")
def tick_group_member(
    card: DonorCardPage, name: str, within: Locator | None = None
) -> DonorCardPage:
    """Tick a donor among the suggestions, the search results or the chosen members.

    The checkbox is controlled: it shows the new state a frame after the click, so
    the step clicks and waits instead of using ``check()``.
    """
    checkbox = card.group_checkbox(name, within).first
    expect(checkbox).not_to_be_checked()
    checkbox.click()
    expect(checkbox).to_be_checked()
    return card


@step("Untick '{name}' in the correspondence group dialog")
def untick_group_member(card: DonorCardPage, name: str) -> DonorCardPage:
    checkbox = card.group_checkbox(name).first
    expect(checkbox).to_be_checked()
    checkbox.click()
    expect(checkbox).not_to_be_checked()
    return card


@step("Save the correspondence group and wait for the confirmation")
def save_group(card: DonorCardPage, label: str = GroupUiMessages.SAVE) -> DonorCardPage:
    card.group_dialog_button(label).click()
    expect(card.notice(GroupUiMessages.SAVED)).to_be_visible()
    expect(card.group_dialog).to_have_count(0)
    return card


@step("Edit the donor's {field} to '{value}' and save")
def edit_and_save(card: DonorCardPage, field: str, value: str) -> DonorCardPage:
    card.start_editing()
    card.set_field(field, value)
    card.save()
    return card


@step("Edit the donor's {field}: choose '{value}' and save")
def choose_and_save(card: DonorCardPage, field: str, value: str) -> DonorCardPage:
    card.start_editing()
    card.choose_field(field, value)
    card.save()
    return card


@step("Wait for the save confirmation")
def wait_until_saved(card: DonorCardPage) -> DonorCardPage:
    expect(card.saved_notice).to_have_text(DonorMessages.SAVED)
    return card


# --- bank upload (task 36) ----------------------------------------------------
@step("Open the import upload screen")
def open_imports(page: Page) -> ImportsPage:
    imports = ImportsPage(page).open_from_nav()
    expect(imports.heading).to_be_visible()
    return imports


@step("Choose '{filename}' in the upload form")
def choose_import_file(
    imports: ImportsPage, filename: str, content: bytes, separator: str | None = None
) -> ImportsPage:
    imports.choose_file(filename, content)
    if separator is not None:
        imports.choose_separator(separator)
    return imports


@step("Confirm the file's currency {currency} and submit it")
def submit_upload(imports: ImportsPage, currency: str = REVIEW_CURRENCY) -> ImportsPage:
    """Confirm the source currency once for the file and send it for matching."""
    imports.currency_select.select_option(currency)
    imports.upload_button.click()
    return imports


@step("Wait for the analysis status '{state_label}'")
def wait_for_import_state(imports: ImportsPage, state_label: str) -> ImportsPage:
    expect(imports.summary_value(ImportMessages.STATUS)).to_have_text(state_label)
    return imports


@step("Choose the document type '{source}'")
def choose_import_source(imports: ImportsPage, source: str) -> ImportsPage:
    imports.choose_source(source)
    return imports


@step("Send the file for a format check and wait for its report")
def submit_source_check(imports: ImportsPage) -> ImportsPage:
    """Submit a master or tax file; the screen ends at its validation report, shown open."""
    imports.check_button.click()
    expect(imports.report).to_be_visible()
    return imports


@step("Confirm and retry the format check of '{filename}'")
def retry_source_check(imports: ImportsPage, filename: str, content: bytes) -> ImportsPage:
    """Retry a failed master or tax analysis with the same file (no currency to confirm)."""
    imports.choose_file(filename, content)
    tick(imports.retry_confirmation)
    imports.retry_button.click()
    return imports


@step("Confirm and retry the analysis of '{filename}' in {currency}")
def retry_upload(
    imports: ImportsPage, filename: str, content: bytes, currency: str = REVIEW_CURRENCY
) -> ImportsPage:
    imports.choose_file(filename, content)
    imports.currency_select.select_option(currency)
    tick(imports.retry_confirmation)
    imports.retry_button.click()
    return imports


# --- import review (task 37, automatic reconciliation) -------------------------
@step("Open the import review queue")
def open_review_queue(page: Page) -> ReviewPage:
    review = ReviewPage(page).open_from_nav()
    expect(review.screen_heading(ReviewMessages.QUEUE_TITLE)).to_be_visible()
    return review


@step("Deep-link to the summary of import {batch_id}")
def open_review_batch(page: Page, batch_id: str, filename: str) -> ReviewPage:
    return wait_for_summary(ReviewPage(page).open_batch(batch_id), filename)


@step("Wait for the import summary of '{filename}'")
def wait_for_summary(review: ReviewPage, filename: str) -> ReviewPage:
    """Wait until the summary shows its settings form or its counts, and is idle."""
    expect(review.screen_heading(ReviewMessages.SUMMARY_TITLE)).to_be_visible()
    expect(review.batch_filename).to_have_text(filename)
    expect(review.summary_button(ReviewMessages.RUN_MATCHING).or_(review.counts)).to_be_visible()
    expect(review.idle_summary).to_be_visible()
    return review


@step("Confirm the source currency {currency} and run the matching")
def run_matching(review: ReviewPage, currency: str = REVIEW_CURRENCY) -> ReviewPage:
    review.settings_currency_select.select_option(currency)
    review.summary_button(ReviewMessages.RUN_MATCHING).click()
    expect(review.counts).to_be_visible()
    expect(review.idle_summary).to_be_visible()
    return review


@step("Explain the exception of row {row} (the card showing '{card_text}')")
def explain_exception(review: ReviewPage, row: int, card_text: str) -> ReviewPage:
    """Open one exception beside its source row, once its decision is loaded.

    An invalid row has no decision editor, only the alert to correct the file.
    """
    review.exception_card(card_text).get_by_role("button", name=ReviewMessages.EXPLAIN).click()
    expect(review.exception_heading).to_have_text(ReviewMessages.EXCEPTION_HEADING)
    expect(review.source_card).to_contain_text(ReviewMessages.source_location(row))
    expect(review.idle_editor.or_(review.invalid_row_alert)).to_be_visible()
    return review


@step("Look up {status} donors in the catalogue")
def look_up_donors(
    review: ReviewPage, status: DonorStatusFilter = DonorStatusFilter.ACTIVE
) -> ReviewPage:
    review.choice_button(ReviewMessages.FROM_CATALOGUE).click()
    review.status_filter_select.select_option(status.value)
    return review


@step("Search for '{text}' and compare with '{name}'")
def compare_with_donor(review: ReviewPage, text: str, name: str, city: str) -> ReviewPage:
    review.search_donor(text)
    review.compare_button(name, city).click()
    expect(review.card_value(review.donor_card, ReviewMessages.DONOR_NAME)).to_have_text(name)
    return review


@step("Assign the transfer to the compared donor")
def assign_compared_donor(review: ReviewPage) -> ReviewPage:
    """Choose the donor for the draft; the payment question follows (task 62)."""
    review.choice_button(ReviewMessages.ASSIGN).click()
    expect(review.payment_form).to_be_visible()
    return review


@step("Choose the suggested donor '{name}'")
def choose_suggested_donor(review: ReviewPage, name: str) -> ReviewPage:
    review.candidate_card(name).get_by_role("button", name=ReviewMessages.THIS_DONOR).click()
    expect(review.chosen_donor).to_contain_text(name)
    expect(review.payment_form).to_be_visible()
    return review


@step("Prepare new donor '{profile.name}' for the transfer")
def propose_new_donor(review: ReviewPage, profile: DonorProfile) -> ReviewPage:
    return save_new_donor(open_new_donor_form(review), profile)


@step("Open the new donor form for the transfer")
def open_new_donor_form(review: ReviewPage) -> ReviewPage:
    review.choice_button(ReviewMessages.NEW_DONOR).click()
    expect(review.proposal_type_select).to_be_visible()
    return review


@step("Fill in and save new donor '{profile.name}'")
def save_new_donor(review: ReviewPage, profile: DonorProfile) -> ReviewPage:
    review.proposal_type_select.select_option(profile.entity_type.value)
    review.proposal_field("name").fill(profile.name)
    review.proposal_field("city").fill(profile.city)
    review.proposal_field("province").select_option(profile.province or "")
    tick(review.proposal_check(ReviewMessages.CHECKED_EXISTING))
    tick(review.proposal_check(ReviewMessages.CHECKED_PROPOSALS))
    review.donor_choice.get_by_role("button", name=ReviewMessages.SAVE_PROPOSAL).click()
    expect(review.payment_form).to_be_visible()
    return review


@step("Answer the payment question ({financial.currency}, {financial.disposition})")
def answer_payment_question(review: ReviewPage, financial: Financial) -> ReviewPage:
    """Choose the currency and treatment, type the evidence and confirm the overlap check."""
    expect(review.payment_form).to_be_visible()
    review.currency_select.select_option(financial.currency or "")
    review.evidence_input.fill(financial.evidence)
    review.disposition_select.select_option(financial.disposition.value)
    if financial.overlap_checked:
        tick(review.overlap_checkbox)
    return review


@step("Settle the payment as {financial.disposition} and return to the summary")
def settle_payment_via_form(review: ReviewPage, financial: Financial) -> ReviewPage:
    answer_payment_question(review, financial)
    review.editor_button(ReviewMessages.SAVE_EXPLANATION).click()
    return review


@step("Open the full change plan from the summary")
def review_changes(review: ReviewPage) -> ExecutionPage:
    review.summary_button(ReviewMessages.REVIEW_CHANGES).click()
    execution = ExecutionPage(review.page)
    expect(execution.heading(ExecutionMessages.CONFIRM_HEADING)).to_be_visible()
    return execution


# --- confirmation, history and undo (task 40) ---------------------------------
@step("Open the import history from the navigation")
def open_history(page: Page) -> ExecutionPage:
    execution = ExecutionPage(page).open_history_from_nav()
    expect(execution.heading(ExecutionMessages.HISTORY_HEADING)).to_be_visible()
    return execution


@step("Open the confirmation of preview {preview_id} of import {batch_id}")
def open_confirmation(page: Page, batch_id: str, preview_id: str) -> ExecutionPage:
    execution = ExecutionPage(page).open_confirmation(batch_id, preview_id)
    expect(execution.heading(ExecutionMessages.CONFIRM_HEADING)).to_be_visible()
    expect(execution.text(ExecutionMessages.SYNTHETIC_MODE)).to_be_visible()
    return execution


@step("Request the test backup receipt, consent and commit")
def commit_via_confirmation(execution: ExecutionPage) -> ExecutionPage:
    execution.button(ExecutionMessages.REQUEST_BACKUP).click()
    expect(execution.backup_status).to_be_visible()
    tick(execution.consent_checkbox)
    execution.button(ExecutionMessages.COMMIT).click()
    expect(execution.heading(ExecutionMessages.OUTCOME_HEADING)).to_be_visible()
    return execution


@step("Open the outcome of import {batch_id}")
def open_outcome(page: Page, batch_id: str) -> ExecutionPage:
    execution = ExecutionPage(page).open_outcome(batch_id)
    expect(execution.heading(ExecutionMessages.OUTCOME_HEADING)).to_be_visible()
    return execution


@step("Open the undo dialog")
def open_undo_dialog(execution: ExecutionPage) -> ExecutionPage:
    undo = execution.button(ExecutionMessages.UNDO)
    expect(undo).to_be_enabled()
    undo.click()
    expect(execution.undo_dialog).to_be_visible()
    return execution


def imports_page(page: Page) -> ImportsPage:
    """The upload form shown inside another screen (e.g. the re-import context)."""
    return ImportsPage(page)


# --- account management (task 58) ---------------------------------------------
@step("Open the account management panel")
def open_accounts(page: Page) -> AccountsPage:
    accounts = AccountsPage(page).open_from_nav()
    expect(accounts.heading).to_be_visible()
    return accounts


@step("Create account {username} through the panel")
def create_account_via_panel(accounts: AccountsPage, username: str, display_name: str) -> str:
    """Create the account and return the one-time temporary password the panel shows."""
    accounts.create(username, display_name)
    expect(accounts.temporary_password).not_to_be_empty()
    return accounts.temporary_password.inner_text()


@step("Reset the password of {username} through the panel")
def reset_password_via_panel(accounts: AccountsPage, username: str) -> str:
    confirm_next_dialog(accounts.page)
    accounts.reset_button(username).click()
    expect(accounts.temporary_password).not_to_be_empty()
    return accounts.temporary_password.inner_text()


@step("Deactivate {username} through the panel")
def deactivate_via_panel(accounts: AccountsPage, username: str) -> AccountsPage:
    accounts.active_checkbox(username).uncheck()
    confirm_next_dialog(accounts.page)
    with accounts.page.expect_response(lambda r: r.request.method == "PATCH"):
        accounts.save_button(username).click()
    return accounts
