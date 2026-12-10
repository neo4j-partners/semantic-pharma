"""Behavior of scripts/questions/duck.py, the authors' DuckDB runner."""

import ast
import importlib.util
import json
import sys
import tempfile
from pathlib import Path
from types import ModuleType

import duckdb
import pytest

_TOOLS = Path(__file__).resolve().parents[2] / "scripts" / "questions"
_ALLOWED_IMPORTS = {"duckdb", "sqlglot", "pydantic", "yaml", "duck"}


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("questions_duck", _TOOLS / "duck.py")
    if spec is None or spec.loader is None:
        raise ImportError(_TOOLS)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


duck = _load()


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "data"
    (folder / "databricks" / "core").mkdir(parents=True)
    (folder / "fabric" / "dbo").mkdir(parents=True)
    (folder / "knowledge").mkdir()
    con = duckdb.connect()
    for target in ("databricks/core/sales.parquet", "fabric/dbo/stock.parquet"):
        con.execute(f"COPY (SELECT 1 AS a, 2 AS b) TO '{folder / target}'")
    (folder / "knowledge" / "terms.json").write_text(json.dumps([{"term": "x"}]))
    monkeypatch.setattr(duck, "DATA", folder)
    return folder


def _run(tmp_path: Path, sql: str, *extra: str) -> tuple[int, Path]:
    query = tmp_path / "q.sql"
    query.write_text(sql)
    log = tmp_path / "duck.log"
    return duck.main(["--log", str(log), str(query), *extra]), log


def test_query_reads_every_catalog_and_logs_each_file(
    tmp_path: Path, data: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sql = (
        "SELECT s.a + t.b AS total, k.term FROM pharma_demo.core.sales s, "
        "supply_demo.dbo.stock t, knowledge.main.terms k"
    )
    code, log = _run(tmp_path, sql, "--transpile", "databricks")
    out = capsys.readouterr().out.splitlines()
    assert code == 0
    assert json.loads(out[0]) == {"total": 3, "term": "x"}
    assert out[1].startswith("-- 1 rows in ")
    assert out[2] == "-- transpile databricks: ok"
    logged = log.read_text().splitlines()
    assert logged[0] == str((tmp_path / "q.sql").resolve())
    assert sorted(Path(p).name for p in logged[1:]) == [
        "sales.parquet",
        "stock.parquet",
        "terms.json",
    ]


# /tmp on purpose: the test shows a query cannot read it.
@pytest.mark.parametrize("folder", ["/tmp", tempfile.gettempdir(), None])  # noqa: S108
def test_a_query_cannot_read_other_files(
    tmp_path: Path, data: Path, folder: str | None
) -> None:
    """Not even under /tmp or the system temp folder, where other sessions keep
    scratch files."""
    with tempfile.TemporaryDirectory(dir=folder or tmp_path) as where:
        other = Path(where) / "other.csv"
        other.write_text("a\n1\n")
        with pytest.raises(duckdb.Error):
            _run(tmp_path, f"SELECT * FROM read_csv('{other}')")


def test_the_private_temp_folder_is_gone_after_a_run(
    tmp_path: Path, data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    made: list[str] = []
    real = tempfile.TemporaryDirectory

    def spy(prefix: str) -> tempfile.TemporaryDirectory[str]:
        folder = real(prefix=prefix)
        made.append(folder.name)
        return folder

    monkeypatch.setattr(duck.tempfile, "TemporaryDirectory", spy)
    assert _run(tmp_path, "SELECT 1 AS x")[0] == 0
    (name,) = made
    assert Path(name).name.startswith("duck-")
    assert not Path(name).exists()


def test_a_query_that_does_not_transpile_fails(
    tmp_path: Path, data: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sql = "SELECT TRY(a / 0) AS x FROM pharma_demo.core.sales"
    code, _ = _run(tmp_path, sql, "--transpile", "tsql")
    assert code == 1
    assert "-- transpile tsql: " in capsys.readouterr().out


@pytest.mark.parametrize("name", ["duck.py", "check_questions.py"])
def test_standalone_scripts_import_no_project_code(name: str) -> None:
    path = _TOOLS / name
    if not path.exists():
        pytest.skip(f"{name} is not written yet")
    tree = ast.parse(path.read_text())
    found = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    found |= {
        (node.module or ".").split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.level == 0
    }
    assert found <= set(sys.stdlib_module_names) | _ALLOWED_IMPORTS
    assert not any(isinstance(n, ast.ImportFrom) and n.level for n in ast.walk(tree))
