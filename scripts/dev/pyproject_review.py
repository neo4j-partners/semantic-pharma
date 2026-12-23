"""Classify a PR's configuration changes using the policy from its base commit.

Arguments: the base pyproject.toml, the proposed one, and a file holding the PR's
changed paths as `git diff --name-only --no-renames -z` prints them.

Exit 0 for reviewer scope, 3 for maintainer scope. Malformed input fails CI.
"""

import json
import os
import sys
import tomllib
from pathlib import Path, PurePosixPath

# Files a tool reads instead of the root pyproject.toml, or on top of it. Ruff and
# pytest also read them in subfolders, so the name counts in every folder.
_OVERRIDES = frozenset(
    {
        ".importlinter",
        ".mypy.ini",
        ".pytest.ini",
        ".pytest.toml",
        ".ruff.toml",
        "hatch.toml",
        "mypy.ini",
        "pytest.ini",
        "pytest.toml",
        "ruff.toml",
        "setup.cfg",
        "tox.ini",
        "uv.toml",
    }
)

# Allow only additions to positive constraints. In particular, a new exception,
# a removed package, or a reordered layer needs a maintainer.
_FIELDS = {
    "layers": ("layers",),
    "independence": ("modules",),
    "forbidden": ("source_modules", "forbidden_modules"),
}


def _overrides_pyproject(path: str) -> bool:
    name = PurePosixPath(path).name
    nested = name == "pyproject.toml" and path != name
    return nested or name in _OVERRIDES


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


def _registered(
    wheel: tuple[list[str], list[str]],
    first_party: tuple[list[str], list[str]],
    roots: list[str],
) -> bool:
    """Whether each new wheel package is also a root package and first party.

    Each pair holds the old list and the new one. No other name may become first
    party, because deptry stops checking the imports of a first-party name.
    """
    added = {path.removeprefix("src/") for path in set(wheel[1]) - set(wheel[0])}
    return (
        _additions(*wheel)
        and _additions(*first_party)
        and set(first_party[1]) - set(first_party[0]) <= added
        and added <= set(first_party[1])
        and added <= set(roots)
    )


def reviewer_allowed(base: str, proposed: str) -> bool:
    """Compare parsed values, including every setting outside the allowlist."""
    if base == proposed:
        return True
    old, new = tomllib.loads(base), tomllib.loads(proposed)
    try:
        previous = _packages(old["tool"]["hatch"]["build"]["targets"]["wheel"])
        current = _packages(new["tool"]["hatch"]["build"]["targets"]["wheel"])
        left, right = old["tool"]["importlinter"], new["tool"]["importlinter"]
        roots = left.pop("root_packages"), right.pop("root_packages")
        first_party = (
            old["tool"]["deptry"].pop("known_first_party"),
            new["tool"]["deptry"].pop("known_first_party"),
        )
        before, after = left.pop("contracts"), right.pop("contracts")
        rules = {rule["id"]: rule for rule in after}
        if len(rules) != len(after):
            return False
        preserved = all(_preserved(rule, rules.pop(rule["id"])) for rule in before)
        return (
            _additions(*roots)
            and _registered((previous, current), first_party, roots[1])
            and preserved
            and all(_new_contract(rule) for rule in rules.values())
            and json.dumps(old, sort_keys=True) == json.dumps(new, sort_keys=True)
        )
    except (KeyError, ValueError, TypeError, AttributeError):
        return False


def main(args: list[str]) -> int:
    base, proposed, changed = (Path(arg).read_bytes() for arg in args)
    if any(_overrides_pyproject(path) for path in os.fsdecode(changed).split("\0")):
        return 3
    return 0 if reviewer_allowed(base.decode(), proposed.decode()) else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
