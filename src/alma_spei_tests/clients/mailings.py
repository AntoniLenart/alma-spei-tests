"""Mailing-list endpoints (any signed-in account with a changed password).

The preview and the export history are reads; the download is a POST that also
checks the CSRF token and origin, which the session adds for every mutation, and
needs the token of a current preview.
"""

from collections.abc import Mapping

import httpx

from alma_spei_tests.clients.base import BaseClient
from alma_spei_tests.clients.reports import QueryParams
from alma_spei_tests.constants import ApiPath
from alma_spei_tests.http import HeaderOverrides


class MailingsClient(BaseClient):
    def preview(
        self, params: QueryParams | None = None, *, headers: HeaderOverrides | None = None
    ) -> httpx.Response:
        """One page of the envelopes for the year filters, with a preview token."""
        return self._session.get(ApiPath.MAILINGS_PREVIEW, params=params, headers=headers)

    def history(
        self, params: QueryParams | None = None, *, headers: HeaderOverrides | None = None
    ) -> httpx.Response:
        """One page of the export history, newest first."""
        return self._session.get(ApiPath.MAILINGS_HISTORY, params=params, headers=headers)

    def export(
        self,
        payload: Mapping[str, object],
        *,
        params: QueryParams | None = None,
        headers: HeaderOverrides | None = None,
    ) -> httpx.Response:
        """Every envelope of a previewed selection as a CSV or XLSX download."""
        return self._session.post(
            ApiPath.MAILINGS_EXPORT, json=payload, params=params, headers=headers
        )
