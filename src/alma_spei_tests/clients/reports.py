"""Financial report endpoints (any signed-in account with a changed password).

The bank report and the source evidence are reads; the bank download is a POST
that also checks the CSRF token and origin, which the session adds for every
mutation.
"""

from collections.abc import Mapping

import httpx

from alma_spei_tests.clients.base import BaseClient
from alma_spei_tests.constants import ApiPath
from alma_spei_tests.http import HeaderOverrides

#: Query values as httpx accepts them; a list of pairs allows repeated keys.
QueryParams = Mapping[str, str | int] | list[tuple[str, str]]


class ReportsClient(BaseClient):
    def bank(
        self, params: QueryParams | None = None, *, headers: HeaderOverrides | None = None
    ) -> httpx.Response:
        """Totals per period and currency, and a page of the contributing payments."""
        return self._session.get(ApiPath.REPORTS_BANK, params=params, headers=headers)

    def sources(
        self,
        batch_id: str,
        params: QueryParams | None = None,
        *,
        headers: HeaderOverrides | None = None,
    ) -> httpx.Response:
        """One page of one kind of source evidence of an import."""
        return self._session.get(
            f"{ApiPath.REPORTS_SOURCES}/{batch_id}", params=params, headers=headers
        )

    def export(
        self,
        payload: Mapping[str, object],
        *,
        params: QueryParams | None = None,
        headers: HeaderOverrides | None = None,
    ) -> httpx.Response:
        """The bank report as a CSV or XLSX download."""
        return self._session.post(
            ApiPath.REPORTS_BANK_EXPORT, json=payload, params=params, headers=headers
        )
