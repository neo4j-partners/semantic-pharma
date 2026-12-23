"""Only additive import constraints and package registrations can skip owner review."""

import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
POLICY = runpy.run_path(str(ROOT / "scripts/dev/pyproject_review.py"))
reviewer_allowed = POLICY["reviewer_allowed"]
main = POLICY["main"]

BASE = """
[project]
dependencies = ["azure-identity"]
[project.scripts]
demo = "pharma_data.cli:main"
[build-system]
build-backend = "hatchling.build"
[tool.hatch.build.targets.wheel]
packages = [
    "src/pharma_data",
]
[tool.hatch.build.targets.wheel.force-include]
"eval/grader/scrub.yaml" = "pharma_eval/scrub.yaml"
[tool.pytest.ini_options]
addopts = "-m 'not docker'"
[tool.deptry]
known_first_party = ["pharma_data"]
extend_exclude = ["scripts"]
[tool.deptry.per_rule_ignores]
DEP003 = ["pydantic_core"]
[tool.importlinter]
root_packages = ["pharma_data"]
include_external_packages = true
[[tool.importlinter.contracts]]
id = "top"
name = "Layers"
type = "layers"
exhaustive = true
layers = [
    "pharma_infra",
    "pharma_eval",
]
[[tool.importlinter.contracts]]
id = "settings"
name = "Settings"
type = "forbidden"
source_modules = ["pharma_settings"]
forbidden_modules = ["pharma_eval"]
"""


WHEEL = (
    'packages = [\n    "src/pharma_data"',
    'packages = [\n    "src/pharma_budget",\n    "src/pharma_data"',
)
ROOTS = ("root_packages = [", 'root_packages = ["pharma_budget",')
FIRST_PARTY = ("known_first_party = [", 'known_first_party = ["pharma_budget",')
FORBIDDEN = ("forbidden_modules = [", 'forbidden_modules = ["pharma_budget",')


def _edit(*edits: tuple[str, str]) -> str:
    text = BASE
    for before, after in edits:
        assert text.count(before) == 1
        text = text.replace(before, after)
    return text


def test_register_package_and_strengthen_import_boundaries() -> None:
    proposed = _edit(WHEEL, ROOTS, FIRST_PARTY, FORBIDDEN)
    assert reviewer_allowed(BASE, proposed)
    assert not reviewer_allowed(proposed, BASE)


def test_adding_a_new_independent_contract() -> None:
    addition = """
[[tool.importlinter.contracts]]
id = "budget-independent"
name = "Budget independent"
type = "independence"
modules = ["pharma_settings", "pharma_budget"]
"""
    assert reviewer_allowed(BASE, BASE + addition)
    assert not reviewer_allowed(BASE + addition, BASE)


@pytest.mark.parametrize(
    "edits",
    [
        pytest.param([WHEEL, FIRST_PARTY], id="not-a-root-package"),
        pytest.param([WHEEL, ROOTS], id="not-first-party"),
        pytest.param([WHEEL], id="wheel-only"),
        pytest.param([FIRST_PARTY], id="first-party-only"),
        pytest.param([ROOTS, FIRST_PARTY], id="not-in-wheel"),
    ],
)
def test_half_registered_package_requires_maintainer(
    edits: list[tuple[str, str]],
) -> None:
    assert not reviewer_allowed(BASE, _edit(*edits))


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ('extend_exclude = ["scripts"]', 'extend_exclude = ["scripts", "src"]'),
        ('DEP003 = ["pydantic_core"]', 'DEP003 = ["pydantic_core", "requests"]'),
        ('DEP003 = ["pydantic_core"]', 'DEP001 = ["requests"]'),
        ("known_first_party = [", 'known_first_party = ["requests",'),
        ('known_first_party = ["pharma_data"', 'known_first_party = ["pharma_budget"'),
    ],
)
def test_other_deptry_edits_require_maintainer(before: str, after: str) -> None:
    edits = [WHEEL, ROOTS, FIRST_PARTY]
    assert reviewer_allowed(BASE, _edit(*edits))
    if before.startswith("known_first_party"):
        edits.remove(FIRST_PARTY)
        after = after.replace("[", '["pharma_budget",', 1)
    assert not reviewer_allowed(BASE, _edit(*edits, (before, after)))


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(
            """type = "layers"
layers = ["pharma_eval", "pharma_data"]
ignore_imports = ["pharma_data -> pharma_eval"]""",
            id="exception",
        ),
        pytest.param(
            """type = "forbidden"
source_modules = ["pharma_data"]
forbidden_modules = ["pharma_eval"]
allow_indirect_imports = true""",
            id="weaker-option",
        ),
        pytest.param('type = "independence"', id="missing-field"),
        pytest.param('type = "custom"\nmodules = ["pharma_data"]', id="unknown-type"),
    ],
)
def test_new_contract_with_unexpected_fields_requires_maintainer(body: str) -> None:
    contract = '\n[[tool.importlinter.contracts]]\nid = "new"\nname = "New"\n'
    assert not reviewer_allowed(BASE, f"{BASE}{contract}{body}\n")


def test_duplicate_contract_id_requires_maintainer() -> None:
    # The original comes last, so a lookup by ID alone finds nothing changed.
    marker = '[[tool.importlinter.contracts]]\nid = "settings"'
    duplicate = """[[tool.importlinter.contracts]]
id = "settings"
name = "Settings"
type = "forbidden"
source_modules = ["pharma_settings"]
forbidden_modules = ["pharma_load"]
"""
    assert not reviewer_allowed(BASE, _edit((marker, duplicate + marker)))


def _run(tmp_path: Path, proposed: str, *changed: str) -> int:
    base, new, paths = (tmp_path / name for name in ("base", "new", "changed"))
    base.write_text(BASE, encoding="utf-8")
    new.write_text(proposed, encoding="utf-8")
    paths.write_text("".join(f"{path}\0" for path in changed), encoding="utf-8")
    code = main([str(base), str(new), str(paths)])
    assert isinstance(code, int)
    return code


@pytest.mark.parametrize("folder", ["", "tests/pharma_eval/"])
@pytest.mark.parametrize(
    "name",
    [
        ".importlinter",
        "setup.cfg",
        "tox.ini",
        "ruff.toml",
        ".ruff.toml",
        "pytest.ini",
        ".pytest.ini",
        "pytest.toml",
        ".pytest.toml",
        "mypy.ini",
        ".mypy.ini",
        "uv.toml",
        "hatch.toml",
    ],
)
def test_file_that_overrides_pyproject_requires_maintainer(
    tmp_path: Path, folder: str, name: str
) -> None:
    assert _run(tmp_path, BASE, "README.md", folder + name) == 3


def test_nested_pyproject_requires_maintainer(tmp_path: Path) -> None:
    assert _run(tmp_path, BASE, "src/pharma_eval/pyproject.toml") == 3


def test_ordinary_changes_stay_in_reviewer_scope(tmp_path: Path) -> None:
    changed = ("src/pharma_eval/ruff.toml.py", "docs/pytest.ini.md", "a\nb.py")
    assert _run(tmp_path, BASE) == 0
    assert _run(tmp_path, BASE, *changed) == 0
    proposed = _edit(WHEEL, ROOTS, FIRST_PARTY)
    assert _run(tmp_path, proposed, "pyproject.toml", *changed) == 0
    assert _run(tmp_path, _edit(WHEEL), "pyproject.toml") == 3


def test_unchanged_pyproject_passes_even_if_the_policy_cannot_read_it() -> None:
    assert reviewer_allowed("[project]\n", "[project]\n")


def test_policy_reads_this_repository() -> None:
    current = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    contract = """
[[tool.importlinter.contracts]]
id = "policy-probe"
name = "Policy probe"
type = "independence"
modules = ["pharma_load", "pharma_settings"]
"""
    assert reviewer_allowed(current, current + contract)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("azure-identity", "new-dependency"),
        ("hatchling.build", "custom.build"),
        ("not docker", "not docker and not integration"),
        ('root_packages = ["pharma_data"]', "root_packages = []"),
        ("include_external_packages = true", "include_external_packages = false"),
        ("exhaustive = true", "exhaustive = false"),
        ('"src/pharma_data",', '"src/pharma_data", "../private",'),
        ('"src/pharma_data",', '"src/pharma_data", "src/pharma_*/**",'),
        ('"src/pharma_data",', ""),
        ('type = "layers"', 'type = "layers"\nignore_imports = ["x -> y"]'),
        ('"pharma_infra",\n    "pharma_eval",', '"pharma_eval",\n    "pharma_infra",'),
        ('"pharma_settings"]', '"pharma_clients"]'),
        ("pharma_data.cli:main", "pharma_data.other:main"),
        ("eval/grader/scrub.yaml", "other.yaml"),
    ],
)
def test_sensitive_edits_still_require_maintainer(before: str, after: str) -> None:
    assert before in BASE
    proposed = BASE.replace(before, after, 1)
    assert not reviewer_allowed(BASE, proposed)
    assert not reviewer_allowed(
        BASE, proposed.replace("root_packages = [", 'root_packages = ["pharma_budget",')
    )
