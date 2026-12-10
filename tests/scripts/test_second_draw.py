"""Behavior of scripts/questions/second_draw.py."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest
import yaml

_TOOLS = Path(__file__).resolve().parents[2] / "scripts" / "questions"
SEED = 20261129
# Files the pool leaves out, each with a skill no pool file has.
LEFT_OUT = {
    "GQ01": {"set": "dev", "difficulty": "hard", "skill": "X1"},
    "GQ02": {"set": "eval", "difficulty": "easy", "skill": "X2"},
    "GQ03": {"set": "eval", "difficulty": "medium", "skill": "X3"},
    "GQ04": {"set": "eval", "difficulty": "hard", "skill": "X4", "dropped": True},
}


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "questions_second_draw", _TOOLS / "second_draw.py"
    )
    if spec is None or spec.loader is None:
        raise ImportError(_TOOLS)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


second_draw = _load()


def _hard(skills: list[str]) -> dict[str, dict[str, object]]:
    """Hard eval files CQ01 onward, one per skill in the list."""
    return {
        f"CQ{n:02}": {"set": "eval", "difficulty": "hard", "skill": skill}
        for n, skill in enumerate(skills, start=1)
    }


@pytest.mark.parametrize(
    ("files", "code", "lines"),
    [
        pytest.param(
            _hard(["K1", "K1", "K1", "K2", "K3", "K3", "K4", "K5", "K6", "K7"])
            | LEFT_OUT,
            0,
            ["CQ03", "CQ04", "CQ06", "CQ08", "CQ09"],
            id="more-than-5-skills",
        ),
        pytest.param(
            _hard(["K1", "K2", "K3", "K4", "K5"]) | LEFT_OUT,
            0,
            ["CQ01", "CQ02", "CQ03", "CQ04", "CQ05"],
            id="left-out-files",
        ),
        pytest.param(
            _hard(["K1", "K1", "K2", "K3", "K4", "K4"]) | LEFT_OUT,
            1,
            ["pool has 4 skills, the draw needs 5"],
            id="4-skills",
        ),
        pytest.param(
            _hard(["K1", "K2", "K3", "K4", "K5", "K6"])
            | {"CQ07": {"set": "eval", "difficulty": "hard"}},
            1,
            ["schemas/CQ07.yaml: does not load"],
            id="no-skill",
        ),
    ],
)
def test_draws_5_hard_eval_ids_with_distinct_skills(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    files: dict[str, dict[str, object]],
    code: int,
    lines: list[str],
) -> None:
    (tmp_path / "schemas").mkdir()
    texts = {}
    for qid, fields in files.items():
        texts[qid] = f"Made-up text of {qid} about figs?"
        data = {"id": qid, "question": texts[qid], "sql": f"select {qid}"} | fields
        (tmp_path / "schemas" / f"{qid}.yaml").write_text(yaml.safe_dump(data))
    outs = []
    for _ in range(2):
        assert second_draw.main([str(tmp_path), str(SEED)]) == code
        out = capsys.readouterr()
        assert not [t for t in texts.values() if t in out.out + out.err]
        assert "select" not in out.out + out.err
        outs.append(out.out.splitlines())
    assert outs[0] == outs[1], "the same seed gave different ids"
    assert outs[0] == lines
