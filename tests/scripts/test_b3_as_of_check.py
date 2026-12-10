"""Behavior of scripts/b3_as_of_check.py, the question folder as-of date check."""

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest
import yaml

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "b3_as_of_check.py"
AS_OF = "2031-02-14"
OTHER = "2031-03-21"
# Made-up file names, ids and text. No line the script prints may hold any of them.
NAMES = ("fake-alpha", "fake-beta")
IDS = ("ZZ901", "ZZ902")
TEXTS = ("Made-up text about kiwis?", "Made-up text about dates?")


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("b3_as_of_check", _SCRIPT)
    if spec is None or spec.loader is None:
        raise ImportError(_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


as_of_check = _load_script()


def _manifest(path: Path, as_of: str = AS_OF) -> Path:
    doc = {"seed": 7, "as_of": as_of, "manifest_hash": "fake-hash", "tables": []}
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _question_file(folder: Path, n: int, as_of: str | None) -> None:
    question = {
        "id": IDS[n],
        "category": "parity",
        "role": "FIELD_SALES",
        "question": TEXTS[n],
        "check": f"made-up check {n}",
    }
    doc: dict[str, object] = {"version": 1, "questions": [question]}
    if as_of is not None:
        doc["as_of"] = as_of
    (folder / f"{NAMES[n]}.yaml").write_text(yaml.safe_dump(doc), encoding="utf-8")


def _run(
    tmp_path: Path, dates: tuple[str | None, ...], *, manifest: bool = True
) -> int:
    folder = tmp_path / "questions"
    folder.mkdir()
    for n, date in enumerate(dates):
        if date == "unreadable":
            (folder / f"{NAMES[n]}.yaml").write_text(
                f"as_of: {AS_OF}\nquestions: [{IDS[n]}: [", encoding="utf-8"
            )
        else:
            _question_file(folder, n, date)
    path = tmp_path / "manifest.json"
    if manifest:
        _manifest(path)
    else:
        path.write_text(f'{{"as_of": "{AS_OF}"', encoding="utf-8")
    code: int = as_of_check.main([str(folder), str(path)])
    return code


CASES = [
    pytest.param((AS_OF, AS_OF), True, (0, "as-of check pass: 2 files"), id="equal"),
    pytest.param(
        (AS_OF, OTHER), True, (1, "as-of check FAIL: 1 files differ"), id="differ"
    ),
    pytest.param(
        (AS_OF, ""), True, (1, "as-of check FAIL: 1 files differ"), id="empty"
    ),
    pytest.param(
        (AS_OF, None), True, (1, "as-of check FAIL: 1 files differ"), id="missing"
    ),
    pytest.param(
        (AS_OF, "unreadable"),
        True,
        (2, "as-of check ERROR: 1 files unreadable"),
        id="unreadable-file",
    ),
    pytest.param(
        (AS_OF,), False, (2, "as-of check ERROR: 1 files unreadable"), id="bad-manifest"
    ),
    pytest.param((), True, (2, "as-of check ERROR: 0 files unreadable"), id="no-files"),
]


@pytest.mark.parametrize(("dates", "manifest", "expected"), CASES)
def test_check_prints_one_line_and_exit_code(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    dates: tuple[str | None, ...],
    manifest: bool,
    expected: tuple[int, str],
) -> None:
    got = _run(tmp_path, dates, manifest=manifest)
    out = capsys.readouterr()
    code, line = expected
    assert (got, out.out, out.err) == (code, line + "\n", "")


def test_check_ignores_files_that_are_not_yaml_or_in_subfolders(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = tmp_path / "questions"
    (folder / "nested").mkdir(parents=True)
    _question_file(folder, 0, AS_OF)
    _question_file(folder / "nested", 1, OTHER)
    (folder / "notes.txt").write_text("not a question file", encoding="utf-8")
    code = as_of_check.main([str(folder), str(_manifest(tmp_path / "m.json"))])
    assert (code, capsys.readouterr().out) == (0, "as-of check pass: 1 files\n")


@pytest.mark.parametrize(
    ("dates", "code"),
    [((AS_OF, AS_OF), 0), ((AS_OF, OTHER), 1), ((AS_OF, "unreadable"), 2)],
    ids=["pass", "mismatch", "error"],
)
def test_output_holds_no_file_name_id_or_date(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    dates: tuple[str, ...],
    code: int,
) -> None:
    got = _run(tmp_path, dates)
    out = capsys.readouterr()
    printed = out.out + out.err
    assert got == code
    for secret in (*NAMES, *IDS, *TEXTS, AS_OF, OTHER, str(tmp_path), "2031"):
        assert secret not in printed
