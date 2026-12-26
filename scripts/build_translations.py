#!/usr/bin/env python3
"""Generate custom_components/tado/translations/en.json from strings.json.

Home Assistant serves a core integration's UI text from a build step that both
copies strings.json to translations/en.json and resolves the `[%key:common::…%]`
references it contains against HA's shared `common` strings. Custom components
ship translations/<lang>.json directly (HA loads only that directory at runtime,
never strings.json), so this fork has to do that resolution itself.

Run this after syncing strings.json from upstream:

    python scripts/build_translations.py

It fails loudly if strings.json gains a `[%key:…%]` reference this script does
not know how to resolve, so new references are never silently dropped.
"""

from __future__ import annotations

import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
COMPONENT = ROOT / "custom_components" / "tado"
STRINGS = COMPONENT / "strings.json"
OUT = COMPONENT / "translations" / "en.json"

# Resolved English values for the HA shared `common` strings that upstream's
# strings.json references. Add an entry here if build fails on an unknown key.
COMMON_STRINGS = {
    "common::config_flow::abort::already_configured_account": (
        "Account is already configured"
    ),
    "common::config_flow::error::cannot_connect": "Failed to connect",
    "common::state::auto": "Auto",
}

_KEY_RE = re.compile(r"^\[%key:(.+)%\]$")


def resolve(value):
    if isinstance(value, dict):
        return {k: resolve(v) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v) for v in value]
    if isinstance(value, str):
        match = _KEY_RE.match(value)
        if match:
            key = match.group(1)
            if key not in COMMON_STRINGS:
                sys.exit(
                    f"Unknown translation reference [%key:{key}%] in strings.json. "
                    f"Add it to COMMON_STRINGS in {pathlib.Path(__file__).name}."
                )
            return COMMON_STRINGS[key]
        return value
    return value


def main() -> None:
    strings = json.loads(STRINGS.read_text(encoding="utf-8"))
    resolved = resolve(strings)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps(resolved, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"Wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
