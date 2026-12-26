"""Standalone Tado app-client — reference / prototyping tool (stdlib only).

Not used by Home Assistant; this is a minimal, dependency-free client that uses
the same first-party app client + PKCE login as the integration. Handy for
testing control calls or minting a refresh token outside HA.

It reads/writes a simple KEY=VALUE env file (default ~/.config/tado/tado.env):

    TADO_HOME_ID=<HOME_ID>
    TADO_REFRESH_TOKEN=<refresh-token>

The refresh token rotates on every refresh and is saved back each time. Fill in
your own values; this file ships with placeholders only and contains no secrets.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

ENV = os.path.expanduser(os.environ.get("TADO_ENV", "~/.config/tado/tado.env"))
APP_CLIENT = "eec8b609-9e2d-4403-9336-4f62a475271e"
REDIRECT = "tado://oauth2redirect/tado"
SCOPE = "home.user offline_access"
# Generic app user-agent (device model is cosmetic; the API does not validate it).
APP_UA = (
    "com.tado/10.14.0 (code:1601014000;type:release) "
    "Android/13 (api:33) Google (model:Pixel 7)"
)
APP_HEADERS = {
    "user-agent": APP_UA,
    "accept": "application/json, text/plain, */*",
    "accept-encoding": "identity",
}
LOGIN = "https://login.tado.com/oauth2"
API = "https://my.tado.com/api/v2"


def _load() -> dict[str, str]:
    env: dict[str, str] = {}
    with open(ENV, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                key, val = line.split("=", 1)
                env[key] = val
    return env


def _save(env: dict[str, str]) -> None:
    fd = os.open(ENV, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.write(fd, "".join(f"{k}={v}\n" for k, v in env.items()).encode())
    os.close(fd)


class Tado:
    """Minimal app-client Tado control + PKCE login."""

    def __init__(self) -> None:
        self.env = _load()
        self.home = self.env["TADO_HOME_ID"]
        self.access: str | None = None

    def refresh(self) -> tuple[int | None, bool]:
        data = urllib.parse.urlencode(
            {
                "grant_type": "refresh_token",
                "client_id": APP_CLIENT,
                "refresh_token": self.env["TADO_REFRESH_TOKEN"],
            }
        ).encode()
        req = urllib.request.Request(
            LOGIN + "/token", data=data, method="POST", headers=APP_HEADERS
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            tok = json.loads(resp.read())
        self.access = tok["access_token"]
        new = tok.get("refresh_token")
        if new and new != self.env["TADO_REFRESH_TOKEN"]:
            self.env["TADO_REFRESH_TOKEN"] = new
            _save(self.env)  # save on EVERY rotation
        return tok.get("expires_in"), (new is not None)

    def _req(self, method: str, path: str, body=None, tries: int = 4):
        last = None
        for i in range(tries):
            data = json.dumps(body).encode() if body is not None else None
            headers = dict(APP_HEADERS)
            headers["authorization"] = "Bearer " + (self.access or "")
            if body is not None:
                headers["content-type"] = "application/json; charset=UTF-8"
            req = urllib.request.Request(
                API + path, data=data, method=method, headers=headers
            )
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    raw = resp.read()
                    return resp.status, dict(resp.headers), (json.loads(raw) if raw else None)
            except urllib.error.HTTPError as err:
                if err.code in (429, 500, 502, 503, 504):
                    last = err
                    time.sleep(2**i)
                    continue
                raise
        raise last  # type: ignore[misc]

    def zone_states(self):
        return self._req("GET", f"/homes/{self.home}/zoneStates")

    def set_temp(self, zone, celsius, term="NEXT_TIME_BLOCK"):
        return self._req(
            "PUT",
            f"/homes/{self.home}/zones/{zone}/overlay",
            {
                "termination": {"typeSkillBasedApp": term},
                "setting": {
                    "type": "HEATING",
                    "power": "ON",
                    "temperature": {"celsius": celsius},
                    "isBoost": False,
                },
            },
        )

    def set_off(self, zone, term="MANUAL"):
        return self._req(
            "PUT",
            f"/homes/{self.home}/zones/{zone}/overlay",
            {
                "termination": {"typeSkillBasedApp": term},
                "setting": {"type": "HEATING", "power": "OFF"},
            },
        )

    def set_auto(self, zone):
        return self._req("DELETE", f"/homes/{self.home}/zones/{zone}/overlay")

    # --- PKCE login (used to mint a refresh token for the app client) ---
    def build_authorize_url(self) -> tuple[str, str, str]:
        verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )
        state = secrets.token_urlsafe(16)
        query = urllib.parse.urlencode(
            {
                "client_id": APP_CLIENT,
                "response_type": "code",
                "redirect_uri": REDIRECT,
                "scope": SCOPE,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": state,
            }
        )
        return f"{LOGIN}/authorize?{query}", verifier, state

    def complete_login(self, pasted: str, verifier: str, state: str) -> bool:
        if "code=" in pasted:
            params = urllib.parse.parse_qs(urllib.parse.urlparse(pasted).query)
            if params.get("state", [None])[0] != state:
                raise ValueError("state mismatch")
            code = params["code"][0]
        else:
            code = pasted.strip()
        data = urllib.parse.urlencode(
            {
                "grant_type": "authorization_code",
                "client_id": APP_CLIENT,
                "code": code,
                "code_verifier": verifier,
                "redirect_uri": REDIRECT,
            }
        ).encode()
        req = urllib.request.Request(
            LOGIN + "/token", data=data, method="POST", headers=APP_HEADERS
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            tok = json.loads(resp.read())
        self.env["TADO_REFRESH_TOKEN"] = tok["refresh_token"]
        _save(self.env)
        return True
