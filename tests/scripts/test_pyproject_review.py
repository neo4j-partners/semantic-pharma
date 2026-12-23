"""Only additive import constraints and package registrations can skip owner review."""

import runpy
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/dev/pyproject_review.py"
reviewer_allowed = runpy.run_path(str(SCRIPT))["reviewer_allowed"]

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


def test_register_package_and_strengthen_import_boundaries() -> None:
    proposed = (
        BASE.replace(
            'packages = [\n    "src/pharma_data"',
            'packages = [\n    "src/pharma_budget",\n    "src/pharma_data"',
        )
        .replace("root_packages = [", 'root_packages = ["pharma_budget",')
        .replace("forbidden_modules = [", 'forbidden_modules = ["pharma_budget",', 1)
    )
    assert proposed != BASE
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
    ("before", "after"),
    [
        ("azure-identity", "new-dependency"),
        ("hatchling.build", "custom.build"),
        ("not docker", "not docker and not integration"),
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
