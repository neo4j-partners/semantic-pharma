"""Swap the whole-suite test allow rules in .claude/settings.json for changed_checks.py.

Agents never edit permissions, so the user runs this once. Without --apply it
prints the planned change and writes nothing. With --apply it first copies the
file to .claude/settings.json.bak-<UTC time>, then writes the new file.

It removes the allow rules for whole-suite pytest and mypy, so an agent that
tries one gets a permission prompt. It adds no deny rules, so the full suite can
still run before a live step when the user approves the prompt. It keeps
"Bash(uv run pytest *)", so a node-id run such as
`uv run pytest tests/x.py::test_name` still needs no prompt. It allows the
changed_checks.py command with or without --list and --base.

Run it from the repository root:
    uv run python scripts/dev/swap_allow_rules.py            # show the change
    uv run python scripts/dev/swap_allow_rules.py --apply    # write it
"""

import argparse
import json
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

SETTINGS = Path(__file__).resolve().parents[2] / ".claude" / "settings.json"

WHOLE_SUITE = (
    "Bash(uv run mypy)",
    "Bash(uv run pytest)",
    "Bash(uv run pytest -q)",
    'Bash(uv run pytest -q -m "not docker")',
    'Bash(uv run pytest -m "not docker" -q)',
    'Bash(uv run pytest -m "not docker")',
    "Bash(uv run --frozen pytest -q)",
    "Bash(uv run --quiet pytest -q)",
)

CHANGED_CHECKS = (
    "Bash(timeout 1200 uv run python scripts/dev/changed_checks.py < /dev/null)",
    "Bash(timeout 1200 uv run python scripts/dev/changed_checks.py * < /dev/null)",
    "Bash(uv run python scripts/dev/changed_checks.py --list*)",
)


def swap(permissions: dict[str, list[str]]) -> tuple[list[str], list[str]]:
    """Change the allow list in place. Return the removed and the added rules."""
    allow = permissions.setdefault("allow", [])
    removed = [rule for rule in allow if rule in WHOLE_SUITE]
    allow[:] = [rule for rule in allow if rule not in WHOLE_SUITE]
    added_allow = [rule for rule in CHANGED_CHECKS if rule not in allow]
    allow.extend(added_allow)
    return removed, added_allow


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="write the change")
    args = parser.parse_args()

    settings = json.loads(SETTINGS.read_text())
    removed, added_allow = swap(settings.setdefault("permissions", {}))
    for label, rules in (
        ("remove from allow", removed),
        ("add to allow", added_allow),
    ):
        for rule in rules:
            print(f"{label}: {rule}")
    if not (removed or added_allow):
        print("nothing to change")
        return 0
    if not args.apply:
        print("dry run: nothing written. Add --apply to write.")
        return 0
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    backup = SETTINGS.with_name(f"settings.json.bak-{stamp}")
    shutil.copy2(SETTINGS, backup)
    SETTINGS.write_text(json.dumps(settings, indent=2) + "\n")
    print(f"written: {SETTINGS} (backup {backup.name})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
