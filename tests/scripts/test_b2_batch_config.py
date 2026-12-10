"""Behavior of scripts/questions/batch_config.py, the B3 batch file and the results
ignore."""

import importlib.util
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pydantic
import pytest
import yaml

_ROOT = Path(__file__).resolve().parents[2]
_B3_FILE = _ROOT / "eval" / "config" / "batches" / "b3.yaml"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        f"b2cfg_{name}", _ROOT / "scripts" / "questions" / f"{name}.py"
    )
    if spec is None or spec.loader is None:
        raise ImportError(name)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


batch_config = _load("batch_config")

Data = dict[str, object]


def _base(tmp_path: Path) -> Data:
    """A valid config whose tree holds the plan file."""
    tree = tmp_path / "tree"
    (tree / "docs").mkdir(parents=True)
    (tree / "docs" / "plan.md").write_text("x\n")
    return {
        "name": "b9",
        "tree": str(tree),
        "worktrees": str(tmp_path / "tree-wp"),
        "scratch": str(tmp_path / "tree-scratch"),
        "sealed": str(tmp_path / "tree-sealed"),
        "lead_tmux": "b9-lead",
        "watcher_tmux": "b9-watcher",
        "state": "runs-local/b9",
        "records": "docs/b9",
        "plan": "docs/plan.md",
        "modules": ["pharma_eval.bench"],
        "stages": {"O2": ["Bash(git status)"]},
        "ready": ["host", "settings", "grants"],
    }


def _write(tmp_path: Path, data: Data) -> Path:
    path = tmp_path / "batch.yaml"
    path.write_text(yaml.safe_dump(data))
    return path


def test_load_builds_a_frozen_typed_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    data = _base(tmp_path)
    data["worktrees"] = "~/tree-wp"
    cfg = batch_config.load(_write(tmp_path, data))
    assert cfg.worktrees == tmp_path / "tree-wp", "~ is expanded"
    assert cfg.results == tmp_path / "tree-scratch" / "results", "results default"
    assert cfg.state == Path("runs-local/b9")
    assert cfg.modules == ("pharma_eval.bench",)
    assert cfg.ready == ("host", "settings", "grants"), "config order"
    with pytest.raises(pydantic.ValidationError):
        cfg.name = "other"
    data["results"] = str(tmp_path / "out")
    assert batch_config.load(_write(tmp_path, data)).results == tmp_path / "out"


def _set(**changes: object) -> Callable[[Data], Data]:
    return lambda data: {**data, **changes}


def _drop(field: str) -> Callable[[Data], Data]:
    return lambda data: {k: v for k, v in data.items() if k != field}


def _results_in_tree(data: Data) -> Data:
    return {**data, "results": f"{data['tree']}/eval/results"}


@pytest.mark.parametrize(
    ("change", "field"),
    [
        pytest.param(None, "batch.yaml", id="missing file"),
        pytest.param("name: [b9\n", "batch.yaml", id="yaml does not parse"),
        pytest.param(_drop("name"), "name", id="missing field"),
        pytest.param(_set(colour="red"), "colour", id="unknown field"),
        pytest.param(_set(scratch="tree-scratch"), "scratch", id="relative path"),
        pytest.param(_set(results="out"), "results", id="relative results"),
        pytest.param(_set(plan="no.md"), "plan", id="no plan file"),
        pytest.param(_set(plan=__file__), "plan", id="absolute plan"),
        pytest.param(_set(plan="docs"), "plan", id="plan is a folder"),
        pytest.param(_set(watcher_tmux="b9-lead"), "lead_tmux", id="same tmux"),
        pytest.param(
            _set(modules=["pharma_eval.nope"]), "modules", id="no such module"
        ),
        pytest.param(
            _set(modules=["no_such_package.bench"]), "modules", id="no such package"
        ),
        pytest.param(_results_in_tree, "results", id="results inside tree"),
        pytest.param(_set(stages={"X2": ["Bash(ls)"]}), "stages", id="bad stage"),
        pytest.param(_set(stages={"O10a": []}), "stages", id="long stage name"),
        pytest.param(_set(stages={"O2": [""]}), "stages", id="empty rule"),
        pytest.param(_set(stages={"O2": [5]}), "stages", id="rule not a string"),
        pytest.param(_set(ready=["host", "cluster"]), "ready", id="unknown item"),
        pytest.param(_set(ready="host"), "ready", id="ready not a list"),
    ],
)
def test_a_bad_config_refuses_and_names_the_field(
    tmp_path: Path, change: Callable[[Data], Data] | str | None, field: str
) -> None:
    path = tmp_path / "batch.yaml"
    if isinstance(change, str):
        path.write_text(change)
    elif change is not None:
        path = _write(tmp_path, change(_base(tmp_path)))
    with pytest.raises(batch_config.BatchConfigError) as caught:
        batch_config.load(path)
    assert field in str(caught.value), str(caught.value)


def test_the_b3_file_loads_with_the_batch_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The file names the lead tree under ~. A tmp home links that path to this
    # checkout, so the file checks hold here and in CI.
    lead_tree = tmp_path / "projects" / "neo4j-field" / "semantic-pharma-b3"
    lead_tree.parent.mkdir(parents=True)
    lead_tree.symlink_to(_ROOT)
    monkeypatch.setenv("HOME", str(tmp_path))
    cfg = batch_config.load(_B3_FILE)
    assert cfg.name == "b3"
    assert cfg.tree == lead_tree
    assert cfg.worktrees == cfg.tree.parent / f"{cfg.tree.name}-wp"
    assert cfg.scratch == cfg.tree.parent / f"{cfg.tree.name}-scratch"
    assert cfg.sealed == cfg.tree.parent / f"{cfg.tree.name}-sealed"
    assert cfg.modules == ("pharma_eval.bench", "pharma_eval.scoring")
    assert cfg.plan == Path("docs/plans/b3-plan.md")
    assert cfg.stages == {
        "O2": (
            "Bash(gh workflow run b3.yml --ref b3)",
            "Bash(uv run python scripts/b2/*)",
        )
    }
    assert cfg.ready == ("host", "settings", "role_keys", "grants", "governance")
    assert cfg.results == cfg.scratch / "results"
    assert "results" not in yaml.safe_load(_B3_FILE.read_text())


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout


def test_a_finished_phase_leaves_the_tree_clean(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    shutil.copy(_ROOT / ".gitignore", repo / ".gitignore")
    _git(repo, "add", ".gitignore")
    _git(repo, "commit", "-q", "--no-gpg-sign", "-m", "ignore")
    phase = repo / "eval" / "results" / "p2-arms"
    (phase / "transcripts").mkdir(parents=True)
    (phase / "runs.jsonl").write_text('{"run": 1}\n')
    (phase / "transcripts" / "q001.json").write_text("{}\n")
    status = _git(repo, "status", "--porcelain", "--untracked-files=all")
    assert status == "", status
