"""Behavior of scripts/questions/leak_scan.py, the G5 leak scan."""

import importlib.util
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
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    row: tuple[str, dict[str, dict[str, object]] | None, str, int, str],
) -> None:
    scanned, files, public, code, out = row
    repo = tmp_path / "repo"
    (repo / "semantic").mkdir(parents=True)
    (repo / "semantic" / "x.md").write_text(scanned)
    (repo / "outside.md").write_text(scanned)
    for args in (["init", "-q"], ["add", "semantic", "outside.md"]):
        subprocess.run(["git", *args], cwd=repo, check=True)  # noqa: S603, S607
    (tmp_path / "spec.md").write_text(public)
    folder = tmp_path / "schemas"
    if files is not None:
        folder.mkdir()
        for qid, data in files.items():
            (folder / f"{qid}.yaml").write_text(yaml.safe_dump(data))
    monkeypatch.setattr(leak_scan, "ROOT", repo)
    monkeypatch.setattr(leak_scan, "PUBLIC", (tmp_path / "spec.md",))

    got = leak_scan.main(["--schemas", str(folder)])

    captured = capsys.readouterr()
    assert (got, captured.out) == (code, out), captured.err
    assert captured.err == (f"cannot run: {folder}\n" if code == 2 else "")
