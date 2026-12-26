# Repository guidance (read this first)

This is a **public, intentionally anonymized** repository. Treat the following
as hard rules whenever you edit, commit, or open issues/PRs here.

## Anonymity — never leak identifying information

Do **not** put any personal or identifying information into commits, code,
comments, docs, commit messages, issues, or PRs. That includes (non-exhaustively):
real names, personal or employer email addresses, employer names, home or
network hostnames, local filesystem paths, Tado home IDs, real room/zone names,
IP addresses, and any tokens, refresh tokens, or credentials.

- **Commit identity must be** the repo's dedicated GitHub account + its
  `…@users.noreply.github.com` address. If `git config user.email` is not that,
  stop and fix it before committing. (A server-side ruleset may also reject
  mismatched commits; don't rely on that alone.)
- **Examples and config use placeholders** — `<HOME_ID>`, `Room 1`, `Example` —
  never real values.
- **Secrets never enter the repo.** The Tado refresh token lives only in the
  Home Assistant config entry on the HA host. `*.env` and similar are gitignored.

## Repository structure

- `custom_components/tado/` — the integration. It is the upstream Home Assistant
  `tado` component with a **minimal auth swap**; keep changes minimal and
  localised so upstream merges stay clean.
  - `_app_client.py` — the only genuinely new file: patches PyTado to use the
    first-party app client and provides the PKCE login helpers.
  - `__init__.py`, `config_flow.py`, `strings.json`, `manifest.json` — modified
    from upstream. Everything else is vendored as-is.
  - `translations/en.json` — **generated** from `strings.json` by
    `scripts/build_translations.py`; do not hand-edit it. (HA core builds this at
    release time; custom components must ship it, since HA loads translations
    only from this directory, not `strings.json`.)
- `scripts/sync_from_upstream.py` — pulls a given HA release's component onto the
  `vendor` branch.
- `scripts/build_translations.py` — regenerates `translations/en.json` from
  `strings.json`; run after each upstream sync.
- `reference/` — standalone, dependency-free client used for prototyping; not
  loaded by Home Assistant.

## Branch model

- `vendor` — pristine upstream component, tagged `vendor/<ha-version>`.
- `main` — `vendor` + our changes + scaffolding. Update by merging `vendor`.
  See the README for the exact steps.

## Local guard hooks (optional)

If present, activate them once per clone with:

```
git config core.hooksPath .githooks
```

They check the commit author identity and scan for obvious secrets. The list of
specific strings to block lives only in a local, gitignored
`.githooks/denylist.local` (so the forbidden values are never themselves
committed).
