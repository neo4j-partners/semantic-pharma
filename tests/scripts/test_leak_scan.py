"""Behavior of scripts/questions/leak_scan.py, the G5 leak scan."""

import importlib.util
import os
import subprocess  # noqa: TID251 - the fixture tree needs git ls-files
import sys
from pathlib import Path
from types import ModuleType

import pytest
import yaml

_TOOLS = Path(__file__).resolve().parents[2] / "scripts" / "questions"
SHORT = "Which plant shipped late?"
LONG = "Which plant shipped the most late orders to the north region last year?"
HIT = " semantic/x.md\n"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "questions_leak_scan", _TOOLS / "leak_scan.py"
    )
    if spec is None or spec.loader is None:
        raise ImportError(_TOOLS)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


leak_scan = _load()


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    # A parent hook can export its index or working tree. Use only the fixture.
    for key in tuple(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    root = tmp_path / "repo"
    root.mkdir()
    monkeypatch.setattr(leak_scan, "ROOT", root)
    monkeypatch.setattr(leak_scan, "PUBLIC", (tmp_path / "spec.md",))
    return root


def _track(repo: Path) -> None:
    for args in (["init", "-q"], ["add", "."]):
        subprocess.run(["git", *args], cwd=repo, check=True)  # noqa: S603, S607


def _file(
    question: str, key: object, set_: str = "eval", dropped: bool = False
) -> dict[str, object]:
    fact: dict[str, object] = {"name": "f", "type": "value", "tolerance": "exact"}
    fact |= {"weight": "main", "key_source": "sql", "prompt": "p"}
    fact |= {"key": key, "sql": "sql/x.sql"}
    text: dict[str, object] = {"set": set_, "question": question}
    text |= {"reading": "one reading"}
    text |= {"dropped": True} if dropped else {}
    return text | {"answer_schema": [fact], "forbidden_tables": []}


ROWS = {
    "exact": (f"see {SHORT}", {"EQ1": _file(SHORT, 1)}, "", 1, "EQ1" + HIT),
    "shingle": (
        "Shipped THE most late orders to stores.",
        {"EQ2": _file(LONG, 1), "EQ1": _file(SHORT, 1)},
        "",
        1,
        "EQ2" + HIT,
    ),
    "multi-word key": (
        "hub: North East Hub",
        {"EQ3": _file(SHORT, ["North East Hub", "West"])},
        "",
        1,
        "EQ3" + HIT,
    ),
    "number": ("98765", {"EQ4": _file(SHORT, 98765)}, "", 0, ""),
    "word": ("Boston", {"EQ4": _file(SHORT, "Boston")}, "", 0, ""),
    "public doc": (LONG, {"EQ5": _file(LONG, 1)}, LONG, 0, ""),
    "dev question": (
        LONG,
        {"EQ5": _file(LONG, 1), "DQ1": _file(LONG, 1, "dev")},
        "",
        0,
        "",
    ),
    "missing folder": (SHORT, None, "", 2, ""),
    "no scored question": (SHORT, {}, "", 2, ""),
    "dropped": (
        f"see {SHORT}",
        {"EQ6": _file(SHORT, 1, dropped=True), "EQ7": _file(LONG, 1)},
        "",
        0,
        "",
    ),
    "dropped and live": (
        f"see {SHORT}",
        {"EQ6": _file(SHORT, 1, dropped=True), "EQ1": _file(SHORT, 1)},
        "",
        1,
        "EQ1" + HIT,
    ),
    "only dropped": (SHORT, {"EQ6": _file(SHORT, 1, dropped=True)}, "", 2, ""),
}


@pytest.mark.parametrize("row", ROWS.values(), ids=ROWS.keys())
def test_leak_scan(
    tmp_path: Path,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    row: tuple[str, dict[str, dict[str, object]] | None, str, int, str],
) -> None:
    scanned, files, public, code, out = row
    (repo / "semantic").mkdir()
    (repo / "semantic" / "x.md").write_text(scanned)
    (repo / "outside.md").write_text(scanned)
    _track(repo)
    (tmp_path / "spec.md").write_text(public)
    folder = tmp_path / "schemas"
    if files is not None:
        folder.mkdir()
        for qid, data in files.items():
            (folder / f"{qid}.yaml").write_text(yaml.safe_dump(data))

    got = leak_scan.main(["--schemas", str(folder)])

    captured = capsys.readouterr()
    assert (got, captured.out) == (code, out), captured.err
    assert captured.err == (f"cannot run: {folder}\n" if code == 2 else "")


def test_model_inputs(
    tmp_path: Path, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Detect tracked prompt and tool canaries without emitting the terms."""
    targets = (
        "semantic/shared/knowledge/domain.yaml",
        "src/pharma_eval/agent/prompts.py",
        "src/pharma_eval/prompts.py",
        "src/pharma_eval/arms.py",
        "src/pharma_eval/graph.py",
        "src/pharma_eval/tool_context.py",
        "src/pharma_eval/tools/warehouse.py",
        "src/pharma_eval/tools/databricks.py",
        "src/pharma_eval/tools/neo4j.py",
        "src/pharma_eval/tools/snowflake.py",
        "src/pharma_eval/tools/genie.py",
        "src/pharma_eval/warehouse/sql_guard.py",
        "src/pharma_eval/sf/layer_tables.py",
        "src/pharma_semantic/databricks/genie_instructions.py",
        "src/pharma_semantic/databricks/tools.py",
        "src/pharma_semantic/neo4j/tool_describe.py",
        "src/pharma_semantic/shared/context_shape.py",
        "src/pharma_semantic/shared/tags_constraints.py",
        "src/pharma_semantic/shared/tool_contract.py",
        "contracts/tools.md",
        "contracts/tables.json",
        "eval/config/arms.yaml",
        "eval/config/tables.snowflake.json",
        "eval/config/tables.snowflake.native.json",
    )
    excluded = ("tests/example.py", "eval/questions/example.yaml")
    key = "Velvet river shipment"
    for rel in (*targets, *excluded):
        path = repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(key)
    _track(repo)
    (repo / "src/pharma_eval/tools/untracked.py").write_text(key)
    (tmp_path / "spec.md").write_text("")
    folder = tmp_path / "schemas"
    folder.mkdir()
    (folder / "EQ1.yaml").write_text(yaml.safe_dump(_file(SHORT, key)))
    assert leak_scan.main(["--schemas", str(folder)]) == 1
    captured = capsys.readouterr()
    assert not captured.err
    assert captured.out.splitlines() == [f"EQ1 {path}" for path in sorted(targets)]
