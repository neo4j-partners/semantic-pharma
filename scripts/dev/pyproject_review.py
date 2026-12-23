"""Classify a PR's TOML changes using the policy from its trusted base commit.

Exit 0 for reviewer scope, 3 for maintainer scope. Malformed input fails CI.
"""

import json
import sys
import tomllib
from pathlib import Path

# Allow only additions to positive constraints. In particular, a new exception,
# a removed package, or a reordered layer needs a maintainer.
_FIELDS = {
    "layers": ("layers",),
    "independence": ("modules",),
    "forbidden": ("source_modules", "forbidden_modules"),
}


def _additions(old: list[str], new: list[str]) -> bool:
    remaining = iter(new)
    return all(item in remaining for item in old)


def _new_contract(rule: dict[str, object]) -> bool:
    kind = rule.get("type")
    if not isinstance(kind, str) or kind not in _FIELDS:
        return False
    return set(rule) == {"id", "name", "type", *_FIELDS[kind]}


def _preserved(old: dict[str, object], new: dict[str, object]) -> bool:
    for field in _FIELDS.get(str(old.get("type")), ()):
        before, after = old.pop(field, []), new.pop(field, [])
        if not isinstance(before, list) or not isinstance(after, list):
            return False
        if not _additions(before, after):
            return False
    return json.dumps(old, sort_keys=True) == json.dumps(new, sort_keys=True)


def _packages(config: dict[str, object]) -> list[str]:
    paths = config.pop("packages")
    if not isinstance(paths, list) or not all(
        isinstance(path, str)
        and path.startswith("src/pharma_")
        and path.removeprefix("src/").isidentifier()
        for path in paths
    ):
        raise ValueError("Unexpected package path")
    return paths


def reviewer_allowed(base: str, proposed: str) -> bool:
    """Compare parsed values, including every setting outside the allowlist."""
    old, new = tomllib.loads(base), tomllib.loads(proposed)
    try:
        previous = _packages(old["tool"]["hatch"]["build"]["targets"]["wheel"])
        current = _packages(new["tool"]["hatch"]["build"]["targets"]["wheel"])
        left, right = old["tool"]["importlinter"], new["tool"]["importlinter"]
        roots = _additions(left.pop("root_packages"), right.pop("root_packages"))
        before, after = left.pop("contracts"), right.pop("contracts")
        rules = {rule["id"]: rule for rule in after}
        if len(rules) != len(after):
            return False
        preserved = all(_preserved(rule, rules.pop(rule["id"])) for rule in before)
        return (
            roots
            and _additions(previous, current)
            and preserved
            and all(_new_contract(rule) for rule in rules.values())
            and json.dumps(old, sort_keys=True) == json.dumps(new, sort_keys=True)
        )
    except (KeyError, ValueError, TypeError, AttributeError):
        return False


if __name__ == "__main__":
    original, candidate = (
        Path(arg).read_text(encoding="utf-8") for arg in sys.argv[1:]
    )
    sys.exit(0 if reviewer_allowed(original, candidate) else 3)
