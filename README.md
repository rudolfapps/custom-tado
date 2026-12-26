# Tado — app-client fork for Home Assistant

A drop-in replacement for Home Assistant's built-in **Tado** integration that
authenticates as the **first-party Tado mobile app** instead of the third-party
API client. This avoids the daily per-client API quota that makes the stock
integration drop offline and ask you to re-link.

> Unofficial. Not affiliated with, endorsed by, or supported by tado GmbH. It
> talks to the same cloud API as the official app, using an undocumented client.
> Use at your own risk.

## Why this exists

The built-in integration signs in with Tado's **third-party** OAuth client via
the device-code flow. That client is subject to a **per-client daily request
quota**. Busy homes (many zones, frequent changes) exhaust it, after which the
token refresh fails and the integration logs out — the familiar "sometimes it
works, sometimes it doesn't" behaviour.

The official app uses a **first-party client** that is not subject to that quota.
This fork switches to that client. In testing, calls made as the app client
return **no rate-limit headers at all**, so the quota-induced logouts go away.

## What's different from upstream

This is the stock `homeassistant/components/tado` integration (see the version in
[`custom_components/tado/manifest.json`](custom_components/tado/manifest.json))
with a **minimal auth swap** — the entities, polling and services are unchanged:

- **Client ID** → the first-party app client (patched into PyTado at import).
- **User-Agent** → impersonates the Tado Android app (a generic device model).
- **Sign-in** → Authorization-Code + **PKCE** instead of device-code (the app
  client does not support device-code). See below.
- **Reconfigure** → a manual "Reconfigure" action re-runs sign-in on demand, in
  addition to automatic reauth.
- **Token hardening** → the rotated refresh token is persisted immediately at
  setup, closing a window where a failed first update could strand a stale token.

Everything else is vendored unchanged so it stays easy to update (see below).

> **Tado X** (LINE_X) devices are **not** supported — that line uses a different
> API Tado does not expose to third parties. Use Matter + a Thread border router.

## Install

**Via HACS (recommended):** HACS → ⋮ → **Custom repositories** → add this repo's
URL, category **Integration** → install **Tado (app-client fork)** → restart HA.

**Manual:** copy `custom_components/tado/` into your HA config's
`custom_components/` directory and restart. (A custom `tado` component overrides
the built-in one of the same name.)

## Signing in (PKCE)

When you add the integration (or hit **Reconfigure**), you'll get a sign-in link
and a paste box. Because the app client redirects to a custom `tado://` URL that
browsers can't open, you capture the result from the browser's Network tab:

1. Open the sign-in link in a **desktop** browser. Before logging in, open
   DevTools (**Ctrl/Cmd+Shift+I**) → **Network** → tick **Preserve log**.
2. Log in. The browser tries to open `tado://…` and errors — **cancel** that.
3. In **Network**, click the `authorize` row (status **302**) → **Headers** →
   **Response Headers** → copy the **`location`** value (`tado://…?code=…`).
4. Paste that whole line into the integration. Done.

The code is single-use and short-lived — paste it promptly.

## Keeping it up to date with upstream

The repo is structured so upstream changes merge cleanly:

- Branch **`vendor`** holds the **pristine** upstream component, tagged per HA
  release (e.g. `vendor/2026.12.3`). No local edits live here.
- Branch **`main`** = `vendor` + the auth changes above + this scaffolding.

To pull a newer Home Assistant release:

```
git switch vendor
python scripts/sync_from_upstream.py 2026.13.0   # the HA tag you want
git commit -am "vendor: Tado component from home-assistant/core 2026.13.0"
git tag vendor/2026.13.0
git switch main
git merge vendor        # 3-way merge: conflicts only where upstream touched our lines
python scripts/build_translations.py   # regenerate translations/en.json from strings.json
```

Because only a handful of files are modified, conflicts (if any) are small and
localised to the auth files. `build_translations.py` regenerates
`translations/en.json` from the (possibly updated) `strings.json`; it fails
loudly if upstream introduces a translation reference it does not know how to
resolve. Bump `version` in `manifest.json` and tag a release so HACS offers the
update.

## Credits & license

Derived from [home-assistant/core](https://github.com/home-assistant/core)
(Apache-2.0) and uses [PyTado](https://github.com/wmalgadey/PyTado). This
derivative is distributed under the same **Apache-2.0** license; see `LICENSE`.
