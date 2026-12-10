"""Behavior of scripts/questions/question_set.py and the dev pilot plan."""

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest
import yaml

from pharma_eval.agent.plan import load_plan

_REPO = Path(__file__).resolve().parents[2]
_TOOLS = _REPO / "scripts" / "questions"
AS_OF = "2026-09-30"
FACT: dict[str, object]
FACT = {"name": "units", "type": "value", "tolerance": "exact", "weight": "main"}
FACT |= {"key_source": "sql", "prompt": "p", "key": 7, "sql": "sql/x.ref.sql"}
# Made-up question text. No line the script prints may hold any of it.
TEXTS = {
    "CQ01": "Made-up text one about apples?",
    "CQ02": "Made-up text two about pears?",
    "CQ03": "Made-up text three about plums?",
    "GQ01": "Made-up text four about figs?",
    "GQ05": "Made-up text five about limes?",
}
SETS = {"CQ01": "eval", "CQ02": "eval", "CQ03": "dev", "GQ01": "eval", "GQ05": "dev"}
SEALED = "../semantic-pharma-b2-sealed/run"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "questions_question_set", _TOOLS / "question_set.py"
    )
    if spec is None or spec.loader is None:
        raise ImportError(_TOOLS)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


question_set = _load()


def _fields(qid: str) -> dict[str, object]:
    return {
        "id": qid,
        "set": SETS[qid],
        "skill": f"C{qid[-1]}",
        "platforms": ["databricks", "fabric"],
        "role": "SUPPLY_PLANNER" if qid.startswith("G") else "FIELD_SALES",
        "purpose": [f"purpose of {qid}"],
        "question": TEXTS[qid],
        "reading": f"reading of {qid}",
        "answer_schema": [FACT],
        "forbidden_tables": [],
    }


def _author(root: Path, qid: str, text: str) -> Path:
    folder = "question-author" if qid.startswith("C") else "codex"
    path = root / folder / "author" / "questions" / f"{qid}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A fake sealed root with both author folders, CQ02 dropped."""
    manifest = {"seed": 1, "as_of": AS_OF, "manifest_hash": "h", "tables": []}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(question_set, "MANIFEST", tmp_path / "manifest.json")
    sealed = tmp_path / "sealed"
    for qid in TEXTS:
        data = _fields(qid) | ({"dropped": True} if qid == "CQ02" else {})
        _author(sealed, qid, "# as the author wrote it\n" + yaml.safe_dump(data))
    return sealed


def _entry(qid: str) -> dict[str, object]:
    fields = _fields(qid)
    return {
        "id": qid,
        "category": fields["skill"],
        "role": fields["role"],
        "question": fields["question"],
        "check": fields["reading"],
        "platforms": fields["platforms"],
        "purpose": fields["purpose"],
    }


def _snapshot(run: Path) -> dict[str, bytes]:
    return {str(p.relative_to(run)): p.read_bytes() for p in run.rglob("*.yaml")}


def test_writes_the_c2_files_and_schema_copies_the_same_each_run(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run = root / "run"
    (run / "schemas").mkdir(parents=True)
    (run / "old.yaml").write_text("stale")
    (run / "schemas" / "CQ09.yaml").write_text("stale")
    assert question_set.main([str(root)]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "run/dev.yaml: 2 questions",
        "run/scored.yaml: 2 questions",
        "run/schemas: 5 files",
    ]
    header = {"holdout": True, "version": 1, "as_of": AS_OF}
    for name, ids in (("dev", ["CQ03", "GQ05"]), ("scored", ["CQ01", "GQ01"])):
        data = yaml.safe_load((run / f"{name}.yaml").read_text())
        assert data == header | {"questions": [_entry(qid) for qid in ids]}
    first = _snapshot(run)
    files = root.glob("*/author/questions/*.yaml")
    authors = {f"schemas/{p.name}": p.read_bytes() for p in files}
    assert first == authors | {
        "dev.yaml": first["dev.yaml"],
        "scored.yaml": first["scored.yaml"],
    }
    names = sorted(p.name for p in run.iterdir())
    assert names == ["dev.yaml", "schemas", "scored.yaml"]
    assert question_set.main([str(root)]) == 0
    assert _snapshot(run) == first


@pytest.mark.parametrize(
    ("qid", "text", "line"),
    [
        (
            "CQ01",
            yaml.safe_dump(_fields("CQ01")),
            "codex/author/questions/CQ01.yaml: "
            "id CQ01 is also in question-author/author/questions/CQ01.yaml",
        ),
        (
            "GQ01",
            yaml.safe_dump(_fields("GQ01") | {"role": "NOBODY"}),
            "codex/author/questions/GQ01.yaml: role is not a Role",
        ),
        (
            "GQ01",
            yaml.safe_dump(_fields("GQ01") | {"answer_schema": [FACT | {"key": {}}]}),
            "run/schemas/GQ01.yaml: answer schema does not load",
        ),
        (
            "GQ01",
            f"question: {TEXTS['GQ01']}\n  bad: [",
            "codex/author/questions/GQ01.yaml: does not load",
        ),
    ],
)
def test_a_failed_check_exits_1_with_one_line_and_no_question_text(
    root: Path, capsys: pytest.CaptureFixture[str], qid: str, text: str, line: str
) -> None:
    path = root / "codex" / "author" / "questions" / f"{qid}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    assert question_set.main([str(root)]) == 1
    out = capsys.readouterr()
    assert out.out.splitlines() == [line]
    assert not [t for t in TEXTS.values() if t in out.out + out.err]


def test_the_pilot_plan_runs_the_dev_set_in_one_phase() -> None:
    plan = load_plan(_REPO / "eval" / "plans" / "pilot.yaml")
    assert plan.model_dump(mode="json") == {
        "harness": "eval/config/harness.yaml",
        "manifest": "runs-local/b2/pilot-manifest.json",
        "questions": [],
        "holdout_dir": SEALED,
        "holdout_questions": [f"{SEALED}/dev.yaml"],
        "phases": [
            {
                "name": "b2-pilot",
                "sections": ["s1"],
                "questions": [
                    *("CQ03", "CQ08", "CQ14", "CQ21"),
                    *("GQ08", "GQ12", "GQ16", "GQ23"),
                ],
                "arms": ["W", "D", "N"],
                "seed": 1795901935,
                "workers": 1,
                "cap_usd": 15.0,
            }
        ],
    }
