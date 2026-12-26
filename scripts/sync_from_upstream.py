#!/usr/bin/env python3
"""Vendor the Tado component from a given home-assistant/core release.

Usage:
    git switch vendor
    python scripts/sync_from_upstream.py <ha-version-tag>      # e.g. 2026.13.0

It sparse-checks-out `homeassistant/components/tado` at the requested tag and
copies it over `custom_components/tado/` (mirroring upstream, including
deletions), then stages the result. You review, commit and tag on `vendor`,
then merge `vendor` into `main`:

    git commit -am "vendor: Tado component from home-assistant/core <tag>"
    git tag vendor/<tag>
    git switch main
    git merge vendor

This script only touches the working tree on the current branch; it does not
commit, tag, or switch branches for you.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

UPSTREAM = "https://github.com/home-assistant/core.git"
COMPONENT_PATH = "homeassistant/components/tado"
DEST = Path("custom_components/tado")


def run(cmd: list[str], cwd: Path | None = None) -> str:
    result = subprocess.run(
        cmd, cwd=cwd, check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    tag = sys.argv[1]

    repo_root = Path(run(["git", "rev-parse", "--show-toplevel"]))
    if Path.cwd().resolve() != repo_root.resolve():
        print(f"Run this from the repo root: {repo_root}")
        return 2

    branch = run(["git", "rev-parse", "--abbrev-ref", "HEAD"])
    if branch != "vendor":
        print(f"You are on '{branch}'. Switch to the 'vendor' branch first:")
        print("    git switch vendor")
        return 2

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        print(f"Fetching {COMPONENT_PATH} at tag {tag} ...")
        try:
            run(
                [
                    "git", "clone", "--depth", "1", "--branch", tag,
                    "--filter=blob:none", "--sparse", UPSTREAM, str(tmp_path / "core"),
                ]
            )
        except subprocess.CalledProcessError as err:
            print(f"Clone failed (is '{tag}' a valid HA tag?):\n{err.stderr}")
            return 1
        core = tmp_path / "core"
        run(["git", "sparse-checkout", "set", COMPONENT_PATH], cwd=core)

        src = core / COMPONENT_PATH
        if not src.is_dir():
            print(f"Upstream path not found at tag {tag}: {COMPONENT_PATH}")
            return 1

        # Mirror upstream onto DEST: wipe DEST, copy the pristine component in.
        # (On the 'vendor' branch DEST holds only the pristine component, so this
        #  faithfully reflects additions, changes and deletions.)
        if DEST.exists():
            shutil.rmtree(DEST)
        shutil.copytree(src, DEST)

    run(["git", "add", "-A", str(DEST)])
    print(f"\nVendored {COMPONENT_PATH} @ {tag} into {DEST} and staged it.")
    print("\nReview, then:")
    print(f'    git commit -am "vendor: Tado component from home-assistant/core {tag}"')
    print(f"    git tag vendor/{tag}")
    print("    git switch main")
    print("    git merge vendor")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
