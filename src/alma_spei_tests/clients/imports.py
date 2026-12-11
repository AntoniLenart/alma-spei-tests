"""Import endpoints: bank file upload and the staged-row report (task 35), the
review queue and comparison (task 37), review decisions, donor proposals and
import previews (task 38), and backup receipts, commit, undo and the outcome
reads (task 39)."""

from collections.abc import Mapping, Sequence

import httpx

from alma_spei_tests.clients.base import BaseClient
from alma_spei_tests.constants import ApiPath, CsvSeparator, ImportSource
from alma_spei_tests.http import HeaderOverrides

#: Content type of the uploaded file part (the server sniffs by extension).
FILE_PART_TYPE = "application/octet-stream"


class ImportsClient(BaseClient):
    @staticmethod
    def batch_path(batch_id: str) -> str:
        return f"{ApiPath.IMPORTS}/{batch_id}"

    def upload(
        self,
        filename: str,
        content: bytes,
        *,
        separator: CsvSeparator | None = CsvSeparator.SEMICOLON,
        source: str = ImportSource.BANK,
        fields: Mapping[str, str] | None = None,
        headers: HeaderOverrides | None = None,
    ) -> httpx.Response:
        """Multipart upload: ``source`` (+ ``separator`` for CSV) and one ``file`` part.

        ``fields`` adds or overrides form fields (retry fields, invalid extras);
        ``separator=None`` omits the separator field.
        """
        data = {"source": str(source)}
        if separator is not None:
            data["separator"] = str(separator)
        data.update(fields or {})
        return self._session.post(
            ApiPath.IMPORT_UPLOAD,
            data=data,
            files={"file": (filename, content, FILE_PART_TYPE)},
            headers=headers,
        )

    def retry(
        self,
        batch_id: str,
        version: int,
        filename: str,
        content: bytes,
        *,
        separator: CsvSeparator | None = CsvSeparator.SEMICOLON,
        source: str = ImportSource.BANK,
        headers: HeaderOverrides | None = None,
    ) -> httpx.Response:
        """Re-upload the original bytes as the next attempt of a failed batch."""
        retry_fields = {"retry-batch-id": batch_id, "version": str(version), "confirmed": "true"}
        return self.upload(
            filename,
            content,
            separator=separator,
            source=source,
            fields=retry_fields,
            headers=headers,
        )

    def cancel(
        self,
        batch_id: str,
        payload: Mapping[str, object],
        *,
        headers: HeaderOverrides | None = None,
    ) -> httpx.Response:
        """Cancel an attempt that is not committed (#94); the history keeps it as cancelled."""
        return self._session.post(
            f"{self.batch_path(batch_id)}/cancel", json=payload, headers=headers
        )

    def rows(self, batch_id: str, **page: int | str) -> httpx.Response:
        """A page of the batch's staged rows (``limit``/``offset``)."""
        return self._session.get(f"{self.batch_path(batch_id)}/rows", params=page)

    # --- review (task 37) ------------------------------------------------------
    def review_queue(self, **page: int | str) -> httpx.Response:
        """Bank batches awaiting review, newest first (``limit``/``offset``)."""
        return self.review_queue_with(list(page.items()))

    def review_queue_with(self, params: Sequence[tuple[str, str | int]]) -> httpx.Response:
        return self._session.get(ApiPath.IMPORT_REVIEW, params=params)

    def batch(self, batch_id: str, params: list[tuple[str, str]] | None = None) -> httpx.Response:
        """One bank batch's metadata (the endpoint accepts no query parameters)."""
        return self._session.get(self.batch_path(batch_id), params=params or [])

    def comparison(
        self,
        batch_id: str,
        worksheet: int | str,
        row: int | str,
        donor_id: str | None = None,
        *,
        params: list[tuple[str, str]] | None = None,
    ) -> httpx.Response:
        """A staged row next to one chosen donor; ``params`` replaces ``donor-id``."""
        query = params if params is not None else [("donor-id", donor_id or "")]
        path = f"{self.batch_path(batch_id)}/rows/{worksheet}/{row}/comparison"
        return self._session.get(path, params=query)

    def rows_with(self, batch_id: str, params: list[tuple[str, str]]) -> httpx.Response:
        """Rows with raw query params (for invalid/duplicate parameter tests)."""
        return self._session.get(f"{self.batch_path(batch_id)}/rows", params=params)

    # --- decisions, proposals and previews (task 38) ---------------------------
    def decision_path(self, batch_id: str, worksheet: int | str, row: int | str) -> str:
        return f"{self.batch_path(batch_id)}/rows/{worksheet}/{row}/decision"

    def decision(self, batch_id: str, worksheet: int | str, row: int | str) -> httpx.Response:
        """The row's saved decision (or null) with the current batch."""
        return self._session.get(self.decision_path(batch_id, worksheet, row))

    def save_decision(
        self,
        batch_id: str,
        worksheet: int | str,
        row: int | str,
        payload: Mapping[str, object],
        *,
        headers: HeaderOverrides | None = None,
    ) -> httpx.Response:
        return self._session.put(
            self.decision_path(batch_id, worksheet, row), json=payload, headers=headers
        )

    def proposals(self, batch_id: str, **page: int | str) -> httpx.Response:
        return self._session.get(f"{self.batch_path(batch_id)}/donor-proposals", params=page)

    def create_proposal(
        self,
        batch_id: str,
        payload: Mapping[str, object],
        *,
        headers: HeaderOverrides | None = None,
    ) -> httpx.Response:
        return self._session.post(
            f"{self.batch_path(batch_id)}/donor-proposals", json=payload, headers=headers
        )

    def update_proposal(
        self, batch_id: str, proposal_id: str, payload: Mapping[str, object]
    ) -> httpx.Response:
        path = f"{self.batch_path(batch_id)}/donor-proposals/{proposal_id}"
        return self._session.put(path, json=payload)

    def payments(self, batch_id: str, params: Sequence[tuple[str, str | int]]) -> httpx.Response:
        """Existing payments of one explicitly chosen donor (``donor-id`` + paging)."""
        return self._session.get(f"{self.batch_path(batch_id)}/payments", params=params)

    def review_events(self, batch_id: str, **page: int | str) -> httpx.Response:
        return self._session.get(f"{self.batch_path(batch_id)}/review-events", params=page)

    def review_blockers(self, batch_id: str, **page: int | str) -> httpx.Response:
        return self._session.get(f"{self.batch_path(batch_id)}/review-blockers", params=page)

    def create_preview(
        self,
        batch_id: str,
        payload: Mapping[str, object],
        *,
        headers: HeaderOverrides | None = None,
    ) -> httpx.Response:
        return self._session.post(
            f"{self.batch_path(batch_id)}/preview", json=payload, headers=headers
        )

    def preview(self, batch_id: str, preview_id: str) -> httpx.Response:
        """Preview metadata with ``stale`` recomputed against the current review."""
        return self._session.get(f"{self.batch_path(batch_id)}/previews/{preview_id}")

    def preview_items(self, batch_id: str, preview_id: str, **page: int | str) -> httpx.Response:
        path = f"{self.batch_path(batch_id)}/previews/{preview_id}/items"
        return self._session.get(path, params=page)

    # --- automatic reconciliation (task 60) -------------------------------------
    def reconciliation(self, batch_id: str, **page: int | str) -> httpx.Response:
        """The reconciliation report: counts, totals and the rows left for a person."""
        return self._session.get(f"{self.batch_path(batch_id)}/reconciliation", params=page)

    def reconcile(
        self,
        batch_id: str,
        payload: Mapping[str, object],
        *,
        headers: HeaderOverrides | None = None,
    ) -> httpx.Response:
        """Run the automatic matching under a confirmed policy (currency, new-donor type)."""
        return self._session.post(
            f"{self.batch_path(batch_id)}/reconciliation", json=payload, headers=headers
        )

    # --- commit and undo (task 39) ----------------------------------------------
    def backup(
        self, batch_id: str, preview_id: str, payload: Mapping[str, object]
    ) -> httpx.Response:
        """Ask the configured backup provider for a receipt bound to this preview."""
        path = f"{self.batch_path(batch_id)}/previews/{preview_id}/backup"
        return self._session.post(path, json=payload)

    def commit(
        self, payload: Mapping[str, object], *, headers: HeaderOverrides | None = None
    ) -> httpx.Response:
        return self._session.post(ApiPath.IMPORT_COMMIT, json=payload, headers=headers)

    def undo_last(self, payload: Mapping[str, object]) -> httpx.Response:
        return self._session.post(ApiPath.IMPORT_UNDO_LAST, json=payload)

    def capabilities(self) -> httpx.Response:
        """Whether commits are enabled and in which mode (task 40)."""
        return self._session.get(ApiPath.IMPORT_CAPABILITIES)

    def history(self, **page: int | str) -> httpx.Response:
        """Every import attempt, newest upload first (``limit``/``offset``)."""
        return self._session.get(ApiPath.IMPORTS, params=page)

    def outcome(self, batch_id: str) -> httpx.Response:
        """The batch with its commit and undo receipts (when they exist)."""
        return self._session.get(f"{self.batch_path(batch_id)}/outcome")

    def commit_items(self, batch_id: str, **page: int | str) -> httpx.Response:
        """The applied effects of a committed batch, with their reversal state."""
        return self._session.get(f"{self.batch_path(batch_id)}/commit-items", params=page)

    def undo_eligibility(self, batch_id: str, **page: int | str) -> httpx.Response:
        return self._session.get(f"{self.batch_path(batch_id)}/undo-eligibility", params=page)
