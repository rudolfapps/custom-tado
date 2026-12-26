"""First-party (app) client authentication for the Tado fork.

Why this exists
---------------
The upstream Tado integration authenticates with the *third-party* OAuth client
(device-code flow). That client is subject to a per-client daily API quota, and
when the quota is exhausted the integration's refresh chain breaks and the
integration logs out. The official Tado mobile app uses a *first-party* OAuth
client that is not subject to that quota.

This module switches PyTado's refresh-token grant to the first-party app client
and provides the Authorization-Code + PKCE helpers needed to obtain a refresh
token for it (the app client does not support the device-code flow). Everything
else in the integration is unchanged: once a refresh token bound to the app
client exists, PyTado's normal refresh + REST calls work as-is.

Nothing here contains personal data; the refresh token lives in the Home
Assistant config entry on the HA host, never in this repository.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import urllib.parse

import requests

import PyTado.const as _pytado_const
import PyTado.http as _pytado_http

# First-party ("app") OAuth client. Public identifier, not a secret.
APP_CLIENT_ID = "eec8b609-9e2d-4403-9336-4f62a475271e"
REDIRECT_URI = "tado://oauth2redirect/tado"
SCOPE = "home.user offline_access"

# Impersonate the Tado Android app. The device model is cosmetic (the API does
# not validate it); a common, generic model is used deliberately so no specific
# device is advertised. Override via a local, uncommitted change if desired.
APP_USER_AGENT = (
    "com.tado/10.14.0 (code:1601014000;type:release) "
    "Android/13 (api:33) Google (model:Pixel 7)"
)

_AUTHORIZE_URL = "https://login.tado.com/oauth2/authorize"
_TOKEN_URL = "https://login.tado.com/oauth2/token"

# --- CORE PATCH -------------------------------------------------------------
# Make PyTado's refresh-token grant use the first-party app client. The seeded
# refresh token is bound to this client, so the refresh must present it too.
# PyTado.http binds CLIENT_ID_DEVICE into its own namespace at import and uses
# that value in the grant, so patch it there; also patch PyTado.const for any
# code that reads it at call time. The assert makes a future PyTado refactor
# that moves or renames this fail loudly during testing instead of silently
# reverting to the quota-limited third-party client.
assert hasattr(_pytado_http, "CLIENT_ID_DEVICE"), (
    "PyTado.http.CLIENT_ID_DEVICE missing; the app-client patch point changed"
)
_pytado_http.CLIENT_ID_DEVICE = APP_CLIENT_ID
_pytado_const.CLIENT_ID_DEVICE = APP_CLIENT_ID
# ---------------------------------------------------------------------------

# --- HEADER PATCH -----------------------------------------------------------
# PyTado builds a fresh requests.Session via Http._create_session() for the
# initial connection AND again on every token refresh and connection-error
# retry. Without this, those refresh requests fall back to the python-requests
# default User-Agent. Patch _create_session so every session PyTado makes
# carries the Tado app's default headers (the per-request Authorization and
# Content-Type that PyTado sets still take precedence where it sets them).
_APP_DEFAULT_HEADERS = {
    "user-agent": APP_USER_AGENT,
    "accept": "application/json, text/plain, */*",
    "accept-encoding": "identity",
    "x-amzn-trace-id": "tado=Android-1601014000",
}

assert hasattr(_pytado_http.Http, "_create_session"), (
    "PyTado.http.Http._create_session missing; the header patch point changed"
)
_orig_create_session = _pytado_http.Http._create_session


def _create_session_with_app_headers(self):
    session = _orig_create_session(self)
    session.headers.update(_APP_DEFAULT_HEADERS)
    return session


_pytado_http.Http._create_session = _create_session_with_app_headers

# API requests (to my.tado.com) are built from Http._headers and sent via
# session.send(), which bypasses the session defaults above. Http.request() is
# the single entry point for every API call (including the get_me/get_home calls
# PyTado makes during construction), so ensure _headers carries the app headers
# there. PyTado's own per-call Authorization / Content-Type still take
# precedence where it sets them.
assert hasattr(_pytado_http.Http, "request"), (
    "PyTado.http.Http.request missing; the header patch point changed"
)
_orig_request = _pytado_http.Http.request


def _request_with_app_headers(self, request):
    self._headers.update(_APP_DEFAULT_HEADERS)
    return _orig_request(self, request)


_pytado_http.Http.request = _request_with_app_headers

# We intentionally stop at headers: PyTado's own request construction (including
# how it builds the token-grant body) is left exactly as upstream ships it. We
# never rewrite how PyTado forms its requests, only the default headers it sends.
# This keeps the patch surface minimal and makes tracking new PyTado releases
# trivial.
# ---------------------------------------------------------------------------


def build_authorize_url() -> tuple[str, str, str]:
    """Return (authorize_url, code_verifier, state) for a new PKCE login.

    The caller shows the URL to the user, who signs in; the browser then
    redirects to the custom-scheme REDIRECT_URI carrying ?code=...&state=...
    """
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    state = secrets.token_urlsafe(16)
    query = urllib.parse.urlencode(
        {
            "client_id": APP_CLIENT_ID,
            "response_type": "code",
            "redirect_uri": REDIRECT_URI,
            "scope": SCOPE,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
        }
    )
    return f"{_AUTHORIZE_URL}?{query}", verifier, state


def exchange_code(pasted: str, verifier: str, state: str) -> str:
    """Exchange the pasted redirect (or bare code) for a refresh token.

    ``pasted`` may be the full ``tado://oauth2redirect/tado?code=..&state=..``
    URL copied from the browser, or just the ``code`` value.

    This is a blocking network call; run it in an executor from async code.
    """
    if "code=" in pasted:
        parsed = urllib.parse.urlparse(pasted.strip())
        params = urllib.parse.parse_qs(parsed.query)
        if state and params.get("state", [None])[0] != state:
            raise ValueError("OAuth state mismatch; start the login again")
        code = params["code"][0]
    else:
        code = pasted.strip()

    response = requests.post(
        _TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "client_id": APP_CLIENT_ID,
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": REDIRECT_URI,
        },
        headers={"user-agent": APP_USER_AGENT},
        timeout=30,
    )
    if not response.ok:
        # raise_for_status() reports only the status line; include the response
        # body (e.g. {"error": "invalid_grant"}) so a failed exchange is
        # diagnosable. Only error responses reach here, never a token.
        raise requests.HTTPError(
            f"{response.status_code} from token endpoint: {response.text[:500]}",
            response=response,
        )
    return response.json()["refresh_token"]
