"""Correspondence group endpoints (any authenticated, password-rotated user).

Unlike the other reads, the two group reads check the CSRF token too: every
request carries the ``X-CSRF-Token`` header, and mutations also the origin.
"""

from collections.abc import Mapping

import httpx

from alma_spei_tests.clients.base import BaseClient
from alma_spei_tests.constants import ApiPath, Header
from alma_spei_tests.http import HeaderOverrides

#: Query values as httpx accepts them; a list of pairs allows repeated keys.
QueryParams = Mapping[str, str | int] | list[tuple[str, str]]


class CorrespondenceClient(BaseClient):
    @staticmethod
    def group_path(group_id: str) -> str:
        return f"{ApiPath.CORRESPONDENCE_GROUPS}/{group_id}"

    def _read_headers(self, headers: HeaderOverrides | None) -> dict[str, str | None]:
        """The CSRF header a group read needs, then the caller's overrides."""
        return {Header.CSRF_TOKEN: self._session.csrf_token, **(headers or {})}

    def donor_group(
        self, donor_id: str, *, headers: HeaderOverrides | None = None
    ) -> httpx.Response:
        """The donor's active group and its members (``{group: null, members: []}``)."""
        return self._session.get(
            f"{ApiPath.DONORS}/{donor_id}/correspondence-group",
            headers=self._read_headers(headers),
        )

    def suggestions(
        self,
        donor_id: str,
        params: QueryParams | None = None,
        *,
        headers: HeaderOverrides | None = None,
    ) -> httpx.Response:
        """Active donors at the donor's address (``limit``, ``cursor``)."""
        return self._session.get(
            f"{ApiPath.DONORS}/{donor_id}/household-suggestions",
            params=params,
            headers=self._read_headers(headers),
        )

    def create(
        self,
        payload: Mapping[str, object],
        *,
        params: QueryParams | None = None,
        headers: HeaderOverrides | None = None,
    ) -> httpx.Response:
        return self._session.post(
            ApiPath.CORRESPONDENCE_GROUPS, json=payload, params=params, headers=headers
        )

    def update(self, group_id: str, payload: Mapping[str, object]) -> httpx.Response:
        """Replace the header, primary recipient and members; needs the current version."""
        return self._session.put(self.group_path(group_id), json=payload)

    def dissolve(self, group_id: str, payload: Mapping[str, object]) -> httpx.Response:
        """Dissolve the group; ``payload`` carries its current ``version``."""
        return self._session.post(f"{self.group_path(group_id)}/dissolve", json=payload)
