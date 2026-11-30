"""API security tests for response headers and error bodies.

Every response - the UI page and its script, API answers, refusals and "not
found" pages - must carry the protective headers, including the
Content-Security-Policy and the framing ban, and an error must explain itself in
Polish without exposing internals (stack traces, class names, file paths, server
versions).
"""

from http import HTTPStatus
from typing import Any

import allure
import httpx
import pytest
from assertpy import assert_that, soft_assertions

from alma_spei_tests.clients import AlmaSpeiApi
from alma_spei_tests.constants import (
    BODY_LIMIT_BYTES,
    CONTENT_SECURITY_POLICY,
    ContentType,
    Header,
    SecurityHeaderValue,
)
from alma_spei_tests.testbase import BaseApiTest

#: What the different kinds of response are, and how to get one anonymously.
RESPONSES: dict[str, tuple[str, str, dict[str, Any]]] = {
    "ui-page": ("GET", "/", {}),
    "ui-script": ("GET", "/js/app.js", {}),
    "session-probe": ("GET", "/api/auth/session", {}),
    "health": ("GET", "/api/health/live", {}),
    "api-not-found": ("GET", "/api/qa-no-such-route", {}),
    "page-not-found": ("GET", "/qa-no-such-page.html", {}),
    "unauthenticated": ("GET", "/api/donors", {}),
    "malformed-body": (
        "POST",
        "/api/auth/login",
        {"content": b"{not json", "headers": {Header.CONTENT_TYPE: ContentType.JSON}},
    ),
    "body-too-large": ("POST", "/api/auth/login", {"json": {"x": "y" * (BODY_LIMIT_BYTES + 1)}}),
}
ERRORS = ("api-not-found", "unauthenticated", "malformed-body", "body-too-large")

#: Signs of internals that must never reach a client (searched, case-insensitive).
INTERNALS_PATTERN = (
    r"(?i)Exception|\bat [a-z]+\.[\w.$]+\(|clojure\.|java\.|\.clj\b|/home/|C:\\|stack ?trace"
)

#: The server software the backend runs on, which no response should name.
SERVER_SOFTWARE = "jetty"
#: CSP source keywords.
SELF_SOURCE = "'self'"
NONE_SOURCE = "'none'"


@allure.feature("Security: headers")
class TestSecurityHeaders(BaseApiTest):
    @pytest.mark.parametrize("kind", list(RESPONSES))
    def test_every_kind_of_response_carries_the_protective_headers(
        self, anonymous_api: AlmaSpeiApi, kind: str
    ):
        # 1. Get one response of this kind without a session
        # 2. Verification: no MIME sniffing, no referrer, no caching, no framing and the
        #    app's Content-Security-Policy
        response = fetch(anonymous_api, kind)
        with soft_assertions():
            assert_that(protective_headers(response)).described_as(
                f"the {kind} response should carry the protective headers"
            ).is_equal_to(
                {
                    Header.CONTENT_TYPE_OPTIONS: SecurityHeaderValue.NOSNIFF,
                    Header.REFERRER_POLICY: SecurityHeaderValue.NO_REFERRER,
                    Header.CACHE_CONTROL: SecurityHeaderValue.NO_STORE,
                    Header.FRAME_OPTIONS: SecurityHeaderValue.FRAME_DENY,
                }
            )
            assert_that(csp_directives(response)).described_as(
                f"the {kind} response should carry the app's Content-Security-Policy"
            ).is_equal_to(CONTENT_SECURITY_POLICY)

    @pytest.mark.parametrize("kind", list(RESPONSES))
    def test_no_response_names_the_server_software(self, anonymous_api: AlmaSpeiApi, kind: str):
        # 1. Get one response of this kind
        # 2. Verification: neither the server software nor its version, and no
        #    X-Powered-By header
        response = fetch(anonymous_api, kind)
        server = response.headers.get("server", "")
        with soft_assertions():
            assert_that(server).described_as(
                "the Server header should not disclose a version"
            ).does_not_match(r".*\d")
            assert_that(server.lower()).described_as(
                "the Server header should not name the server software"
            ).does_not_contain(SERVER_SOFTWARE)
            assert_that(response.headers.get("x-powered-by")).described_as(
                "no X-Powered-By header should be sent"
            ).is_none()

    def test_the_ui_page_restricts_scripts_and_cannot_be_framed(self, anonymous_api: AlmaSpeiApi):
        # 1. Get the UI page
        # 2. Verification: scripts only from the app's origin (no inline code, no eval),
        #    no plugins, no foreign base URL, and no framing by any site
        directives = csp_directives(fetch(anonymous_api, "ui-page"))
        script_sources = directives.get("script-src", "").split()
        with soft_assertions():
            assert_that(script_sources).described_as(
                "scripts should only load from the app's own origin, with no inline code or eval"
            ).is_equal_to([SELF_SOURCE])
            assert_that(directives.get("object-src")).described_as(
                "plugins should be forbidden"
            ).is_equal_to(NONE_SOURCE)
            assert_that(directives.get("base-uri")).described_as(
                "the page should not accept a foreign base URL"
            ).is_equal_to(NONE_SOURCE)
            assert_that(directives.get("frame-ancestors")).described_as(
                "no site should be allowed to frame the page"
            ).is_equal_to(NONE_SOURCE)


@allure.feature("Security: headers")
class TestErrorBodies(BaseApiTest):
    @pytest.mark.parametrize("kind", ERRORS)
    def test_an_error_explains_itself_without_internals(
        self, anonymous_api: AlmaSpeiApi, kind: str
    ):
        # 1. Provoke one kind of error without a session
        # 2. Verification: a JSON body with only a code and a Polish message, and no stack
        #    trace, class name or path
        response = fetch(anonymous_api, kind)
        body = response.json()
        with soft_assertions():
            assert_that(response.status_code).described_as(
                f"{kind} should be a client error"
            ).is_between(HTTPStatus.BAD_REQUEST, HTTPStatus.INTERNAL_SERVER_ERROR - 1)
            assert_that(set(body)).described_as(
                "an error should carry only its code and message"
            ).is_equal_to({"code", "message"})
            assert_that(response.text).described_as(
                "an error should expose no internals"
            ).does_not_match(INTERNALS_PATTERN)


# --- file-local helpers -------------------------------------------------------
def fetch(client: AlmaSpeiApi, kind: str) -> httpx.Response:
    method, path, options = RESPONSES[kind]
    return client.session.request(method, path, **options)


def protective_headers(response: httpx.Response) -> dict[str, str | None]:
    return {
        name: response.headers.get(name)
        for name in (
            Header.CONTENT_TYPE_OPTIONS,
            Header.REFERRER_POLICY,
            Header.CACHE_CONTROL,
            Header.FRAME_OPTIONS,
        )
    }


def csp_directives(response: httpx.Response) -> dict[str, str]:
    """The Content-Security-Policy as ``{directive: sources}``."""
    policy = response.headers.get(Header.CONTENT_SECURITY_POLICY, "")
    pairs = (part.strip().split(maxsplit=1) for part in policy.split(";") if part.strip())
    return {pair[0]: pair[1] if len(pair) > 1 else "" for pair in pairs}
