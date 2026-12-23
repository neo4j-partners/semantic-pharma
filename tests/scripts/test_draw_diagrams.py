"""draw_diagrams.py: the committed diagrams match a fresh run of the script."""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _ROOT / "scripts" / "dev" / "draw_diagrams.py"
_COMMITTED = _ROOT / "docs" / "design" / "diagrams"

DIAGRAMS = (
    "complexity-by-area.svg",
    "current-imports.svg",
    "inside-pharma-eval.svg",
    "layers.svg",
    "services.svg",
    "system-overview.svg",
)


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("draw_diagrams", _SCRIPT)
    if spec is None or spec.loader is None:
        raise ImportError(_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


draw = _load_script()


def test_writes_the_six_diagrams_and_no_other_file(tmp_path: Path) -> None:
    draw.main(tmp_path)

    written = sorted(str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*"))
    assert written == list(DIAGRAMS)


@pytest.mark.parametrize("name", DIAGRAMS)
def test_committed_diagram_matches_a_fresh_run(name: str, tmp_path: Path) -> None:
    draw.main(tmp_path)

    same = (tmp_path / name).read_bytes() == (_COMMITTED / name).read_bytes()
    assert same, (
        f"docs/design/diagrams/{name} differs from a fresh run. "
        "Run: uv run python scripts/dev/draw_diagrams.py"
    )
