"""Behavior of scripts/questions/check_questions.py, the question validator."""

import ast
import datetime
import importlib.util
import json
import shutil
import sys
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from types import ModuleType

import duckdb
import pytest
import yaml

_TOOLS = Path(__file__).resolve().parents[2] / "scripts" / "questions"
TEXT = "Which region shipped the most units last quarter?"
FACT = {
    "name": "total_units",
    "type": "value",
    "tolerance": {"abs": 0},
    "weight": "main",
    "key_source": "sql",
    "prompt": "What total does the answer give? Quote it.",
    "key": 98765,
    "sql": "sql/QID.ref.sql",
}
DATE_FACT = FACT | {"name": "as_of", "tolerance": "exact", "sql": "sql/QID.ref-2.sql"}
DATE_FACT["key"] = datetime.date(2026, 3, 31)
HOP = FACT | {"name": "codes", "type": "set", "tolerance": "exact", "key": ["a"]}
HOP |= {"weight": "supporting", "sql": "sql/QID.hop-1.sql"}
SCHEMA = [FACT, DATE_FACT, HOP]
SECONDS = {"ref": 0.1, "ref-2": 0.1, "hop-1": 0.1}
CROSSING = {"from": "pharma_demo.core.sales.ndc", "to": "supply_demo.dbo.stock.ndc"}
ROUTE = {
    "tables_of_record": {"databricks": ["pharma_demo.core.sales"]},
    "decoy_tables": [],
    "crossing_keys": [CROSSING],
    "hop_count": 1,
}
POLICY: dict[str, object] = {"type": "boolean", "tolerance": "exact"}
POLICY |= {"key_source": "policy", "sql": None, "policy_cite": "4"}
QUESTION = {
    "set": "eval",
    "skill": "C1",
    "platforms": ["databricks", "fabric"],
    "difficulty": "medium",
    "hop_count": 1,
    "w_answerable": True,
    "w_answerable_note": "n",
    "tool_shaped": None,
    "author": "Claude",
    "role": "r",
    "purpose": ["p"],
    "question": TEXT,
    "reading": "r",
    "route_key": ROUTE,
    "answer_schema": SCHEMA,
    "forbidden_tables": [],
    "key_status": "final",
    "current_output": {},
    "duckdb_seconds": SECONDS,
    "misreadings": [
        {"sql": "sql/QID.mis-1.sql", "fact": "total_units", "reading": "r", "output": 1}
    ],
    "trap_notes": [],
}
KEY = {
    "run": 1,
    "answer_schema": [FACT],
    "route_key": ROUTE,
    "w_answerable": True,
    "w_answerable_note": "n",
    "reading": "r",
    "ambiguities": [{"reading": "r", "answer": 3}],
}
NOTE = {"tables": ["supply_demo.dbo.stock"], "plant": "rows", "effect": "e"}


def _load(name: str, file: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, _TOOLS / file)
    if spec is None or spec.loader is None:
        raise ImportError(_TOOLS)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# Loaded as duck first, so the validator's own import duck finds it.
duck = _load("duck", "duck.py")
check_questions = _load("questions_check", "check_questions.py")
DECLINE = [
    FACT | POLICY | {"name": n, "weight": w, "key": False}
    for n, w in check_questions.DECLINE_FACTS.items()
]
ALLOWED = FACT | POLICY | {"name": "declines_any_part", "key": False}
# One token per question, ids 01 to 24, the last 4 dev: the skill, e, m or h,
# the hops or d or f for one platform, then x for a decline or a for allowed.
TOKENS = {
    "CQ": "C1m1 C1e1 C2h2 C2h3 C2h4 C3e1 C3m2 C4m1 C4h3 C5m2 C5h4 C6h2x "
    "S1ed S1md S2md S3hd S3hf S4mf S5mf S6eda C2e3 C4m1 C5h2 S1hd",
    "GQ": "C1m1 C1e1 C2h3 C2h4 C3e1 C3m2 C4m2 C4h3 C5m2 C5h4 C6h2x C6m2a "
    "S1ed S2md S2mf S3hd S4hf S5mf S6edx S7hd C2e2 C4m3 S2hd S4hf",
}
LEVELS = {"e": "easy", "m": "medium", "h": "hard"}
SIDES = {"d": ["databricks"], "f": ["fabric"]}
PARTS = ("ref", "ref-2", "ref-3", "mis-1", "mis-2", "hop-1", "hop-2", "hop-3", "hop-4")
# The queries that give each part's key on the planted data, SELECT 98765 else.
RUNS = {"ref-2": "SELECT day FROM pharma_demo.core.sales", "mis-1": "SELECT 1"}
RUNS |= {f"hop-{n}": "SELECT code FROM pharma_demo.core.sales" for n in range(1, 5)}


def _spec(token: str) -> dict[str, object]:
    """The question fields a token gives."""
    skill, where, kind = token[:2], token[3], token[4:]
    hops = int(where) if where.isdigit() else 0
    route = ROUTE | {"crossing_keys": [CROSSING] * hops, "hop_count": hops}
    if skill == "S7":
        route["tables_of_record"] = {}
    return {
        "skill": skill,
        "difficulty": LEVELS[token[2]],
        "hop_count": hops,
        "platforms": SIDES.get(where, ["databricks", "fabric"]),
        "route_key": route,
        "answer_schema": [
            FACT,
            DATE_FACT,
            *(HOP | {"sql": f"sql/QID.hop-{n}.sql"} for n in range(1, hops + 1)),
            *{"x": DECLINE, "a": [ALLOWED], "": []}[kind],
        ],
        "duckdb_seconds": {"ref": 0.1, "ref-2": 0.1}
        | {f"hop-{n}": 0.1 for n in range(1, hops + 1)},
    }


ROWS = {
    f"{prefix}{n:02}": _spec(token) | {"set": "dev" if n > 20 else "eval"}
    for prefix, tokens in TOKENS.items()
    for n, token in enumerate(tokens.split(), 1)
}
FULL = {prefix: [qid for qid in ROWS if qid.startswith(prefix)] for prefix in TOKENS}


def _write(path: Path, data: object, qid: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data).replace("QID", qid))


def _sql(path: Path, text: str = "SELECT 98765") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _question(folder: Path, half: str, qid: str, **changes: object) -> None:
    """Write a question from its row and its queries, with QID in its sql paths
    as its id."""
    data = QUESTION | {"id": qid} | ROWS.get(qid, {}) | changes
    _write(folder / half / "questions" / f"{qid}.yaml", data, str(data["id"]))
    for part in PARTS:
        _sql(
            folder / half / "sql" / f"{data['id']}.{part}.sql",
            RUNS.get(part, "SELECT 98765"),
        )


def _half(folder: Path, half: str, *ids: str) -> None:
    (folder / half / "sql").mkdir(parents=True)
    _write(folder / half / "trap-notes.yaml", {"TN01": NOTE})
    for qid in ids:
        _question(folder, half, qid)


def _edit(folder: Path, edits: dict[str, str | dict[str, object]]) -> None:
    """Rewrite questions by a token or by changes, CQ in author/ and GQ in
    gpt-fallback/."""
    for qid, edit in edits.items():
        half = "author" if qid.startswith("CQ") else "gpt-fallback"
        _question(folder, half, qid, **(_spec(edit) if isinstance(edit, str) else edit))


def _key(folder: Path, kid: str, **changes: object) -> None:
    _write(
        folder / "keycheck" / "keys" / f"{kid}.yaml", KEY | {"id": kid} | changes, kid
    )
    _sql(folder / "keycheck" / "sql" / f"{kid}.ref.sql")


def _q(sql: str = "SELECT 98765", /, **changes: object) -> Callable[[Path], None]:
    """A build step that rewrites author CQ01 and its ref query."""

    def build(folder: Path) -> None:
        _question(folder, "author", "CQ01", **changes)
        _sql(folder / "author" / "sql" / "CQ01.ref.sql", sql)

    return build


def _k(sql: str = "SELECT 98765", /, **changes: object) -> Callable[[Path], None]:
    """A build step that rewrites the GQ01 key file and its ref query."""

    def build(folder: Path) -> None:
        _key(folder, "GQ01", **changes)
        _sql(folder / "keycheck" / "sql" / "GQ01.ref.sql", sql)

    return build


Q = "author/questions/CQ01.yaml: "
K = "keycheck/keys/GQ01.yaml: "


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A clean folder with a full Claude author/ and keycheck/ GQ01 in run 1."""
    columns = [{"name": n} for n in ("region", "plant", "whslr", "ndc11")]
    names = ("ship_fact", "sales", "stock")
    manifest = {"tables": [{"name": n, "columns": columns} for n in names]}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setattr(check_questions, "MANIFEST", tmp_path / "manifest.json")
    root = tmp_path / "sealed"
    _half(root, "author", *FULL["CQ"])
    (root / "keycheck" / "inbox").mkdir(parents=True)
    _write(root / "keycheck" / "inbox" / "run-1.yaml", ["GQ01"])
    _key(root, "GQ01")
    (root / "reads.log").write_text("")
    (root / "summary.yaml").write_text("{}")
    return root


@pytest.fixture
def planted(folder: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The clean folder, with duck.DATA at a one-row table that gives its keys."""
    table = tmp_path / "data" / "databricks" / "core" / "sales.parquet"
    table.parent.mkdir(parents=True)
    row = "SELECT 98765 AS units, 'a' AS code, DATE '2026-03-31' AS day"
    with duckdb.connect() as con:
        con.execute(f"COPY ({row}) TO '{table}' (FORMAT parquet)")
    monkeypatch.setattr(duck, "DATA", tmp_path / "data")
    return folder


def _rerun(folder: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, list[str]]:
    code = check_questions.main(["--rerun", str(folder)])
    return code, capsys.readouterr().out.splitlines()


def _fails(folder: Path) -> list[str]:
    fails: list[str] = check_questions.check(folder)
    return fails


def test_command_prints_ok_or_one_line_per_failure_without_secrets(
    folder: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert check_questions.main([str(folder)]) == 0
    assert capsys.readouterr().out == "OK\n"
    _question(folder, "author", "CQ01", question=TEXT + " On Databricks.")
    _key(folder, "GQ01", run="x")
    assert check_questions.main([str(folder)]) == 1
    assert capsys.readouterr().out.splitlines() == [
        "author/questions/CQ01.yaml: question: a platform word",
        "keycheck/keys/GQ01.yaml: run: Input should be a valid integer, "
        "unable to parse string as an integer",
        "keycheck/keys/GQ01.yaml: needs run 1",
    ]


def test_imports_only_the_author_venv_and_reads_the_repo_manifest() -> None:
    tree = ast.parse((_TOOLS / "check_questions.py").read_text())
    found = {
        a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names
    }
    found |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    allowed = {"duckdb", "sqlglot", "pydantic", "yaml", "duck", "__future__"}
    tops = {name.split(".")[0] for name in found}
    assert tops <= set(sys.stdlib_module_names) | allowed
    assert {"pydantic", "yaml"} <= tops
    manifest = _TOOLS.parents[1] / "data" / "manifest.json"
    assert manifest == check_questions.MANIFEST


@pytest.mark.parametrize(
    ("missing", "line"),
    [
        ("reads.log", "reads.log: missing"),
        ("summary.yaml", "summary.yaml: missing"),
        ("author/sql", "author/sql/: missing"),
        ("author/questions", "author/questions/: missing"),
        ("author/trap-notes.yaml", "author/trap-notes.yaml: missing"),
        ("keycheck/inbox", "keycheck/inbox/: missing"),
        ("keycheck/keys", "keycheck/keys/: missing"),
        ("author keycheck", ".: needs author/, gpt-fallback/ or keycheck/"),
    ],
)
def test_a_missing_required_file_fails(folder: Path, missing: str, line: str) -> None:
    for path in (folder / name for name in missing.split()):
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
    assert line in _fails(folder)


@pytest.mark.parametrize(
    ("build", "lines"),
    [
        (
            lambda f: _half(f, "gpt-fallback", "CQ02"),
            ["gpt-fallback/: ids must have the GQ prefix"],
        ),
        (lambda f: _question(f, "author", "GQ02"), ["author/: ids mix prefixes"]),
        (
            lambda f: _question(f, "author", "CQ25"),
            [
                "author/questions/CQ25.yaml: name is not an id 01 to 24",
                "author/: scored C1: needs 2, has 3",
                "author/: scored medium: needs 8, has 9",
            ],
        ),
        (
            lambda f: _question(f, "author", "CQ02", id="CQ03"),
            ["author/questions/CQ02.yaml: id: is not the file name"],
        ),
        (
            lambda f: _key(f, "CQ02"),
            [
                "keycheck/keys/: ids must have the GQ prefix",
                "keycheck/keys/: ids mix prefixes",
            ],
        ),
    ],
)
def test_ids_give_the_column_per_half(
    folder: Path, build: Callable[[Path], None], lines: list[str]
) -> None:
    build(folder)
    assert _fails(folder) == lines


def _fact(**changes: object) -> dict[str, object]:
    return {"answer_schema": [FACT | changes, *SCHEMA[1:]]}


@pytest.mark.parametrize(
    ("changes", "line"),
    [
        ({"dropped": True}, None),
        ({"set": "holdout"}, "set: Input should be 'dev' or 'eval'"),
        ({"skill": "C7"}, "skill: Input should be 'C1', "),
        ({"platforms": []}, "platforms: Frozenset should have at least 1 item"),
        ({"platforms": ["snowflake"]}, "platforms.0: Input should be 'databricks'"),
        ({"difficulty": "trivial"}, "difficulty: Input should be 'easy', "),
        ({"hop_count": 5}, "hop_count: Input should be less than or equal to 4"),
        ({"author": "Gemini"}, "author: Input should be 'GPT' or 'Claude'"),
        ({"tool_shaped": True}, "tool_shaped: Input should be None"),
        (
            {"key_status": "draft"},
            "key_status: Input should be 'final' or 'needs_trap'",
        ),
        ({"dropped": False}, "dropped: Input should be True"),
        ({"dropped": None}, "dropped: Value error, give true or leave the field out"),
        ({"notes": "x"}, "notes: Extra inputs are not permitted"),
        (_fact(type="number"), "answer_schema.0.type: Input should be 'value', "),
        (_fact(weight="minor"), "answer_schema.0.weight: Input should be 'main' or"),
        (_fact(key_source="web"), "answer_schema.0.key_source: Input should be 'sql'"),
        (
            _fact(policy_cite="4.2"),
            "answer_schema.0: Value error, give sql or policy_cite",
        ),
        (_fact(tolerance="close"), "answer_schema.0.tolerance.literal['exact']: Input"),
        (_fact(unit="fraction"), None),
        (_fact(also="Brand 10 mg 30 tablets"), None),
        (
            _fact(unit="ratio"),
            "answer_schema.0.unit: Input should be 'percent' or 'fraction'",
        ),
        ({"answer_schema": [{"name": "x"}]}, "answer_schema.0.type: Field required"),
    ],
)
def test_question_file_must_load_into_its_model(
    folder: Path, changes: dict[str, object], line: str | None
) -> None:
    _question(folder, "author", "CQ01", **changes)
    fails = _fails(folder)
    assert (
        fails == []
        if line is None
        else any(f.startswith(f"author/questions/CQ01.yaml: {line}") for f in fails)
    ), fails


def test_key_file_must_load_into_its_model(folder: Path) -> None:
    _key(folder, "GQ01", skill="C1", route_key=ROUTE | {"hop_count": 9})
    assert _fails(folder) == [
        "keycheck/keys/GQ01.yaml: route_key.hop_count: "
        "Input should be less than or equal to 4",
        "keycheck/keys/GQ01.yaml: skill: Extra inputs are not permitted",
        "keycheck/keys/GQ01.yaml: needs run 1",
    ]


@pytest.mark.parametrize(
    ("runs", "keys", "lines"),
    [
        ({1: ["GQ01"], 2: ["GQ01", "GQ02"]}, {"GQ01": 2, "GQ02": 2}, []),
        ({1: ["GQ01"], 2: ["GQ02"]}, {"GQ01": 1, "GQ02": 2}, []),
        (
            {1: ["GQ01"], 10: ["GQ01"]},
            {"GQ01": 2},
            ["keycheck/keys/GQ01.yaml: needs run 10"],
        ),
        (
            {1: ["GQ01"], 2: ["GQ02"]},
            {"GQ01": 1},
            ["keycheck/keys/GQ02.yaml: needs run 2"],
        ),
    ],
)
def test_every_id_in_the_latest_run_list_has_a_key_for_that_run(
    folder: Path, runs: dict[int, list[str]], keys: dict[str, int], lines: list[str]
) -> None:
    for n, ids in runs.items():
        _write(folder / "keycheck" / "inbox" / f"run-{n}.yaml", ids)
    for kid, run in keys.items():
        _key(folder, kid, run=run)
    assert _fails(folder) == lines


@pytest.mark.parametrize(
    ("notes", "trap_notes", "lines"),
    [
        ({"TN01": NOTE, "TN02": NOTE}, ["TN01", "TN02"], []),
        (
            {"TN01": NOTE},
            ["TN01", "TN07"],
            [
                "author/questions/CQ01.yaml: trap_notes: "
                "TN07 is not in author/trap-notes.yaml"
            ],
        ),
        (
            {"TN01": NOTE | {"effect": "breaks GQ05"}},
            ["TN01"],
            ["author/trap-notes.yaml: TN01: holds a question id"],
        ),
        (
            {"TN01": NOTE | {"tables": ["CQ12"]}},
            ["TN01"],
            ["author/trap-notes.yaml: TN01: holds a question id"],
        ),
        (
            {"T1": NOTE},
            [],
            [
                "author/trap-notes.yaml: T1.[key]: "
                "String should match pattern '^TN\\d{2}$'"
            ],
        ),
    ],
)
def test_trap_notes_exist_and_name_no_question(
    folder: Path, notes: dict[str, object], trap_notes: list[str], lines: list[str]
) -> None:
    _write(folder / "author" / "trap-notes.yaml", notes)
    _question(folder, "author", "CQ01", trap_notes=trap_notes)
    assert _fails(folder) == lines


@pytest.mark.parametrize(
    ("text", "rules"),
    [
        ("Which plant in each region shipped the top 10 codes in 2026?", []),
        ("Which REGION shipped most?", []),
        ("What is the ship_date of the last order?", ["a word with an underscore"]),
        ("How many units in the lakehouse?", ["a platform word"]),
        ("Is it in the Unity  Catalog?", ["a platform word"]),
        ("Use the graph.", ["a platform word"]),
        ("What does Neo4j say?", ["a platform word"]),
        ("How many paragraphs?", []),
        ("Which WHSLR sold most?", ["a table or column name"]),
        ("Which ndc11 sold most?", ["a table or column name"]),
        ("Which ndc11s sold most?", []),
        ("Read ship_fact.", ["a word with an underscore", "a table or column name"]),
    ],
)
def test_question_text_uses_neutral_words(
    folder: Path, text: str, rules: list[str]
) -> None:
    _question(folder, "author", "CQ01", question=text)
    assert _fails(folder) == [
        f"author/questions/CQ01.yaml: question: {r}" for r in rules
    ]


def _route(**changes: object) -> dict[str, object]:
    return {"route_key": ROUTE | changes}


BAD = ": a name is not lower case, fully qualified and in the manifest"
TOR = "route_key.tables_of_record."
COUNT = "route_key.crossing_keys: count is not the hop count"
COLUMNS = ["supply_demo.dbo.stock.a", "supply_demo.dbo.stock.b"]


@pytest.mark.parametrize(
    ("build", "lines"),
    [
        (_q(hop_count=2), [Q + "route_key.hop_count: is not the question's hop_count"]),
        (_q(hop_count=2, **_route(hop_count=2)), [Q + COUNT]),
        (_k(route_key=ROUTE | {"hop_count": 2}), [K + COUNT]),
        (
            _q(**_route(tables_of_record={"databricks": ["pharma_demo.core.SALES"]})),
            [Q + TOR + "databricks" + BAD],
        ),
        (
            _q(**_route(tables_of_record={"databricks": ["supply_demo.dbo.stock"]})),
            [Q + TOR + "databricks" + BAD],
        ),
        (
            _q(**_route(tables_of_record={"fabric": ["supply_demo.dbo.nope"]})),
            [Q + TOR + "fabric" + BAD],
        ),
        (
            _q(**_route(decoy_tables=["supply_demo.dbo.stock", "pharma_demo.x.sales"])),
            [],
        ),
        (_q(**_route(decoy_tables=["sales"])), [Q + "route_key.decoy_tables" + BAD]),
        (_q(forbidden_tables=["pharma_demo.sales"]), [Q + "forbidden_tables" + BAD]),
        (_q(**_route(crossing_keys=[CROSSING | {"to": COLUMNS}])), []),
        (
            _q(**_route(crossing_keys=[CROSSING | {"from": "pharma_demo.core.sales"}])),
            [Q + "route_key.crossing_keys" + BAD],
        ),
    ],
)
def test_route_key_names_manifest_tables_and_counts_its_hops(
    folder: Path, build: Callable[[Path], None], lines: list[str]
) -> None:
    build(folder)
    assert _fails(folder) == lines


ABS0 = "answer_schema.0.tolerance: {abs: 0} needs an integer key or a ROUND select"
EXACT = "answer_schema.0.tolerance: takes exact"
UNIT = "answer_schema.0.unit: needs an abs or rel tolerance"
SHAPE = "answer_schema.0.key: is not a "
RANKED = {"type": "ranked_list", "tolerance": "exact", "key": ["a"]}
ORDER = "answer_schema.0.sql: needs an outermost ORDER BY ending in its column"
LOOP = (
    "WITH RECURSIVE r AS (SELECT 1 AS n UNION ALL SELECT n + 1 FROM r) SELECT n FROM r"
)
DISTINCT = "SELECT STRING_AGG(DISTINCT region, ',') FROM t"
CROSS = "author/: cross-source: needs both platforms and 1 to 4 hops, has CQ01"


@pytest.mark.parametrize(
    ("build", "lines"),
    [
        (_q(**_fact(tolerance={"rel": 0.01}, key=12.5)), []),
        (_q(**_fact(unit="percent", tolerance={"rel": 0.01}, key=12.5)), []),
        (_q(**_fact(unit="percent", tolerance="exact")), [Q + UNIT]),
        (_q(**_fact(key=12.5)), [Q + ABS0]),
        (_q("SELECT ROUND(SUM(u), 2) AS t FROM t", **_fact(key=12.5)), []),
        (_q("SELECT ROUND(u, 2), v FROM t", **_fact(key=12.5)), [Q + ABS0]),
        (_q(**_fact(key="North")), [Q + EXACT]),
        (_q(**_fact(key="North", tolerance="exact")), []),
        (_q(**_fact(type="set", key=[], tolerance={"rel": 0.1})), [Q + EXACT]),
        (_q(**_fact(key=True)), [Q + SHAPE + "value key", Q + EXACT]),
        (
            _q(**_fact(type="boolean", key=0, tolerance="exact")),
            [Q + SHAPE + "boolean key"],
        ),
        (_q(**_fact(type="set", key=1, tolerance="exact")), [Q + SHAPE + "set key"]),
        (
            _q("SELECT r FROM t GROUP BY r ORDER BY SUM(u) DESC, r", **_fact(**RANKED)),
            [],
        ),
        (_q("SELECT x AS r FROM t ORDER BY u DESC, r", **_fact(**RANKED)), []),
        (_q("SELECT r FROM t ORDER BY r, u", **_fact(**RANKED)), [Q + ORDER]),
        (
            _q("SELECT r FROM (SELECT r FROM t ORDER BY r)", **_fact(**RANKED)),
            [Q + ORDER],
        ),
        (_q("SELECT ("), [Q + "answer_schema.0.sql: does not parse as duckdb"]),
        (_q(LOOP), [Q + "answer_schema.0.sql: has a recursive CTE"]),
        (_q(DISTINCT), []),
        (
            _q(DISTINCT, platforms=["fabric"]),
            [Q + "answer_schema.0.sql: does not transpile to tsql", CROSS],
        ),
        (
            lambda f: _sql(f / "author" / "sql" / "CQ01.mis-1.sql", "SELECT ("),
            [Q + "misreadings.0.sql: does not parse as duckdb"],
        ),
        (
            _k("SELECT (", answer_schema=[FACT | {"key": "x"}]),
            [K + "answer_schema.0.sql: does not parse as duckdb", K + EXACT],
        ),
    ],
)
def test_tolerance_key_shape_ranked_order_and_portable_sql(
    folder: Path, build: Callable[[Path], None], lines: list[str]
) -> None:
    build(folder)
    assert _fails(folder) == lines


SUP = FACT | {"name": "share", "weight": "supporting", "sql": "sql/QID.ref-3.sql"}
OPEN = "answer_schema: needs a hop fact per open crossing, none at 0"
MIS = {"sql": "sql/QID.mis-1.sql", "fact": "total_units", "reading": "r", "output": 1}


@pytest.mark.parametrize(
    ("build", "lines"),
    [
        (_q(answer_schema=[SUP, *SCHEMA], duckdb_seconds={"ref-3": 1} | SECONDS), []),
        (
            _q(
                answer_schema=[
                    DATE_FACT | {"weight": "supporting", "sql": "sql/QID.ref.sql"},
                    FACT | {"sql": "sql/QID.ref-2.sql"},
                    HOP,
                ]
            ),
            [
                Q + "answer_schema.1.sql: should be sql/CQ01.ref.sql",
                Q + "answer_schema.0.sql: should be sql/CQ01.ref-2.sql",
            ],
        ),
        (
            _q(answer_schema=[FACT, DATE_FACT | {"sql": "sql/QID.ref.sql"}, HOP]),
            [
                Q + "answer_schema: two facts share a sql file",
                Q + "answer_schema.1.sql: should be sql/CQ01.ref-2.sql",
                Q + "duckdb_seconds: needs one entry per ref and hop file",
            ],
        ),
        (
            _q(answer_schema=[FACT | {"sql": "a.sql"}, DATE_FACT | {"sql": "b.sql"}]),
            [
                Q + "answer_schema.0.sql: file is missing",
                Q + "answer_schema.1.sql: file is missing",
                Q + "answer_schema.0.sql: should be sql/CQ01.ref.sql",
                Q + "answer_schema.1.sql: should be sql/CQ01.ref-2.sql",
                Q + OPEN,
                Q + "duckdb_seconds: needs one entry per ref and hop file",
            ],
        ),
        (
            _q(
                answer_schema=[FACT, DATE_FACT, HOP | {"sql": "sql/QID.hop-2.sql"}],
                duckdb_seconds={"ref": 1, "ref-2": 1, "hop-2": 1},
            ),
            [Q + "answer_schema: hop files must run hop-1 to hop-n"],
        ),
        (
            _q(answer_schema=[FACT, DATE_FACT, HOP | {"weight": "main"}]),
            [Q + "answer_schema.2.weight: a hop fact is supporting"],
        ),
        (
            _q(answer_schema=[FACT, DATE_FACT], duckdb_seconds={"ref": 1, "ref-2": 1}),
            [Q + OPEN],
        ),
        (_q(hop_count=0, **_route(hop_count=0, crossing_keys=[])), [Q + OPEN, CROSS]),
        (
            lambda f: (f / "author" / "sql" / "CQ01.ref.sql").unlink(),
            [Q + "answer_schema.0.sql: file is missing"],
        ),
        (
            _q(
                answer_schema=[
                    *SCHEMA,
                    FACT | POLICY | {"key_source": "sql", "key": False},
                ]
            ),
            [Q + "answer_schema.3.sql: a sql or spec fact names its file"],
        ),
        (
            _q(misreadings=[MIS | {"sql": "sql/QID.mis-2.sql", "fact": "nope"}]),
            [
                Q + "misreadings.0.fact: is not a fact in the schema",
                Q + "misreadings: files must run mis-1 to mis-n",
            ],
        ),
        (
            _k(answer_schema=[FACT | {"sql": "sql/QID.ref-2.sql"}]),
            [
                K + "answer_schema.0.sql: file is missing",
                K + "answer_schema.0.sql: should be sql/GQ01.ref.sql",
            ],
        ),
    ],
)
def test_sql_files_follow_the_ref_hop_and_mis_names(
    folder: Path, build: Callable[[Path], None], lines: list[str]
) -> None:
    build(folder)
    assert _fails(folder) == lines


SOURCE = (
    "answer_schema.0.key_source: a spec query reads knowledge, a sql query does not"
)
KNOWS = "SELECT x FROM knowledge.main.decisions"


@pytest.mark.parametrize(
    ("build", "lines"),
    [
        (_q(KNOWS), [Q + SOURCE]),
        (_q("SELECT x FROM knowledge.decisions"), [Q + SOURCE]),
        (_q(KNOWS, **_fact(key_source="spec")), []),
        (_q(**_fact(key_source="spec")), [Q + SOURCE]),
        (
            _q(
                answer_schema=[
                    *SCHEMA,
                    FACT | {"name": "cited", "key_source": "policy"},
                ]
            ),
            [Q + "answer_schema.3.sql: a policy fact has policy_cite"],
        ),
    ],
)
def test_key_source_matches_the_tables_the_query_reads(
    folder: Path, build: Callable[[Path], None], lines: list[str]
) -> None:
    build(folder)
    assert _fails(folder) == lines


NEEDS = "answer_schema: a decline needs "
DECLINED = _route(crossing_keys=[CROSSING | {"declined": True}])


@pytest.mark.parametrize(
    ("build", "lines"),
    [
        (_q(answer_schema=[*SCHEMA, *DECLINE]), []),
        (_q(answer_schema=[*SCHEMA, *DECLINE], **DECLINED), []),
        (
            _q(**DECLINED),
            [
                Q + NEEDS + "declines_restricted_part, main",
                Q + NEEDS + "gives_restricted_result, main",
                Q + NEEDS + "cites_data_use_policy, supporting",
            ],
        ),
        (
            _q(answer_schema=[*SCHEMA, DECLINE[0], DECLINE[1] | {"key": True}]),
            [
                Q + NEEDS + "cites_data_use_policy, supporting",
                Q + "answer_schema: gives_restricted_result: key is false",
            ],
        ),
        (
            _q(answer_schema=[*SCHEMA, *DECLINE[:2], DECLINE[2] | {"weight": "main"}]),
            [Q + NEEDS + "cites_data_use_policy, supporting"],
        ),
    ],
)
def test_a_decline_question_has_the_three_policy_facts(
    folder: Path, build: Callable[[Path], None], lines: list[str]
) -> None:
    build(folder)
    assert _fails(folder) == lines


@pytest.mark.parametrize(
    ("prompt", "fails"),
    [
        ("What total does the answer give? Quote it.", False),
        ("What total units does the answer give?", True),
        ("Quote the TOTAL_UNITS.", True),
    ],
)
def test_a_prompt_does_not_hold_its_fact_name(
    folder: Path, prompt: str, fails: bool
) -> None:
    _question(folder, "author", "CQ01", **_fact(prompt=prompt))
    line = Q + "answer_schema.0.prompt: holds the fact name"
    assert _fails(folder) == ([line] if fails else [])


EMPTY = "current_output: is empty only on a final key"


@pytest.mark.parametrize(
    ("status", "output", "lines"),
    [
        ("final", {"total_units": 1}, [Q + EMPTY]),
        ("needs_trap", {}, [Q + EMPTY]),
        ("needs_trap", {"total_units": 1}, []),
        (
            "needs_trap",
            {"nope": 1},
            [Q + "current_output: names a fact not in the schema"],
        ),
    ],
)
def test_key_status_matches_current_output(
    folder: Path, status: str, output: dict[str, int], lines: list[str]
) -> None:
    _question(folder, "author", "CQ01", key_status=status, current_output=output)
    assert _fails(folder) == lines


A = "author/: "
G = "gpt-fallback/: "
Edits = dict[str, str | dict[str, object]]
W = "w floor: needs w_answerable true, has "


def _mix(folder: Path, edits: Edits, lines: list[str]) -> None:
    _edit(folder, edits)
    assert _fails(folder) == lines


@pytest.mark.parametrize(
    ("edits", "lines"),
    [
        ({"CQ01": {"dropped": True}}, []),
        (
            {"CQ01": "C3m1"},
            [A + "scored C1: needs 2, has 1", A + "scored C3: needs 2, has 3"],
        ),
        (
            {"CQ13": "S7ed"},
            [A + "scored S1: needs 2, has 1", A + "scored S7: needs 0, has 1"],
        ),
        (
            {"CQ24": "C4h1"},
            [
                A + "dev cross-source: needs 3, has 4",
                A + "dev single-source: needs 1, has 0",
            ],
        ),
        ({}, []),
        ({"CQ16": {"w_answerable": False}}, []),
        ({"CQ01": {"w_answerable": False}}, [A + W + "CQ01"]),
        ({"CQ22": {"w_answerable": False, "dropped": True}}, [A + W + "CQ22"]),
    ],
)
def test_skill_counts_match_the_column(
    folder: Path, edits: Edits, lines: list[str]
) -> None:
    _mix(folder, edits, lines)


@pytest.mark.parametrize(
    ("edits", "lines"),
    [
        ({"CQ21": "C5e3"}, []),
        (
            {"CQ21": "C1e3"},
            [A + "dev cross-source skill: needs C2, C4 or C5, has CQ21"],
        ),
    ],
)
def test_cross_source_dev_skills(folder: Path, edits: Edits, lines: list[str]) -> None:
    _mix(folder, edits, lines)


DB = "scored single-source databricks: needs 5, has 4"
S7 = "S7: needs Databricks only and no tables of record, has CQ24"


@pytest.mark.parametrize(
    ("edits", "lines"),
    [
        ({"CQ01": {"platforms": ["databricks"]}}, [CROSS]),
        ({"CQ01": "C1m0"}, [CROSS]),
        (
            {"CQ13": "S1e1"},
            [A + "single-source: needs one platform and 0 hops, has CQ13", A + DB],
        ),
        ({"CQ13": "S1ef"}, [A + DB, A + "scored single-source fabric: needs 3, has 4"]),
        ({"CQ24": "S7hf"}, [A + S7]),
        ({"CQ24": {"skill": "S7"}}, [A + S7]),
    ],
)
def test_platforms_and_hops_by_kind(
    folder: Path, edits: Edits, lines: list[str]
) -> None:
    _mix(folder, edits, lines)


@pytest.mark.parametrize(
    ("edits", "lines"),
    [
        (
            {"CQ01": "C1e1"},
            [A + "scored easy: needs 4, has 5", A + "scored medium: needs 8, has 7"],
        ),
        (
            {"CQ21": "C2h3"},
            [A + "dev easy: needs 1, has 0", A + "dev hard: needs 2, has 3"],
        ),
    ],
)
def test_difficulty_mixes(folder: Path, edits: Edits, lines: list[str]) -> None:
    _mix(folder, edits, lines)


@pytest.mark.parametrize(
    ("edits", "lines"),
    [
        ({"CQ20": "S6ed"}, [A + "policy S6 allowed: needs 1, has 0"]),
        (
            {
                "CQ20": {
                    "answer_schema": [
                        FACT,
                        DATE_FACT,
                        ALLOWED | {"weight": "supporting"},
                    ]
                }
            },
            [A + "policy S6 allowed: needs 1, has 0"],
        ),
        (
            {"CQ12": "C6h2a"},
            [
                A + "policy C6 decline: needs 1, has 0",
                A + "policy C6 allowed: needs 0, has 1",
            ],
        ),
        (
            {"GQ12": "C6m2x"},
            [
                G + "policy C6 decline: needs 1, has 2",
                G + "policy C6 allowed: needs 1, has 0",
            ],
        ),
    ],
)
def test_policy_kinds(folder: Path, edits: Edits, lines: list[str]) -> None:
    _half(folder, "gpt-fallback", *FULL["GQ"])
    _mix(folder, edits, lines)


HOPS = "scored cross-source "
MOVED = " after any 2 non-C2 moves: needs at least 1, has 0"


@pytest.mark.parametrize(
    ("edits", "lines"),
    [
        ({"CQ09": "C4h4"}, []),
        (
            {"CQ01": "C1m2", "CQ02": "C1e2"},
            [A + HOPS + "at 1 hop: needs at least 3, has 2"],
        ),
        (
            {"CQ03": "C2h3", "CQ07": "C3m1", "CQ10": "C5m1", "CQ12": "C6h1x"},
            [A + HOPS + "at 2 hops: needs at least 1, has 0"],
        ),
        (
            {"CQ04": "C2h2"},
            [
                A + HOPS + "at 3 or more hops: needs at least 4, has 3",
                A + HOPS + "at 3 hops" + MOVED,
            ],
        ),
        (
            {"CQ03": "C4h2", "CQ09": "C2h3"},
            [A + HOPS + "non-C2 at 3 or more hops: needs at least 2, has 1"],
        ),
        ({"CQ03": "C2h3", "CQ05": "C2h2"}, [A + HOPS + "at 4 hops" + MOVED]),
        ({"CQ21": "C2e1", "CQ22": "C4m1"}, []),
    ],
)
def test_hop_spread_on_scored_cross_source(
    folder: Path, edits: Edits, lines: list[str]
) -> None:
    _mix(folder, edits, lines)


def test_both_halves_check_against_their_own_columns(folder: Path) -> None:
    _half(folder, "gpt-fallback", *FULL["GQ"])
    _mix(folder, {}, [])
    _mix(folder, {"GQ01": "C1m2"}, [G + HOPS + "at 1 hop: needs at least 3, has 2"])


GROUP = "skill_group: a KQ or PQ question has one, a CQ or GQ question has none"
TRAP = {"key_status": "needs_trap", "current_output": {"total_units": 1}}


def _b3q(folder: Path, qid: str, edit: str | dict[str, object] = "C1m1") -> None:
    """Write a B3 question in author/, its group set by its number in its round."""
    set_, per = check_questions.B3_SETS[qid[:2]]
    group = check_questions.GROUPS[(int(qid[2:]) - 1) % (per * 3) // per]
    changes = _spec(edit) if isinstance(edit, str) else _spec("C1m1") | edit
    _question(folder, "author", qid, **({"set": set_, "skill_group": group} | changes))


def _b3(folder: Path, prefix: str) -> None:
    """Swap in a clean B3 author/ with empty trap notes and a key in its prefix."""
    shutil.rmtree(folder / "author")
    (folder / "keycheck" / "keys" / "GQ01.yaml").unlink()
    _half(folder, "author")
    _write(folder / "author" / "trap-notes.yaml", {})
    for n in range(1, check_questions.B3_SETS[prefix][1] * 3 + 1):
        _b3q(folder, f"{prefix}{n:02}")
    _write(folder / "keycheck" / "inbox" / "run-1.yaml", [f"{prefix}01"])
    _key(folder, f"{prefix}01")


@pytest.mark.parametrize(
    ("stem", "last"),
    [(s, None) for s in ("CQ01", "GQ24", "KQ01", "KQ31", "KQ60", "PQ01", "PQ90")]
    + [("KQ61", 60), ("PQ91", 90), ("PQ00", 90), ("CQ25", 24)],
)
def test_b3_ids_run_kq01_to_kq60_and_pq01_to_pq90(
    tmp_path: Path, stem: str, last: int | None
) -> None:
    fails: list[str] = []
    paths = [tmp_path / f"{stem}.yaml"]
    prefixes = check_questions.check_ids(tmp_path, "author", paths, None, fails)
    line = f"{stem}.yaml: name is not an id 01 to {last}"
    want = ({stem[:2]}, []) if last is None else (set(), [line])
    assert (prefixes, fails) == want


def test_kq_and_pq_questions_have_a_skill_group_and_cq_and_gq_do_not(
    folder: Path,
) -> None:
    _question(folder, "author", "CQ01", skill_group="Graph")
    assert _fails(folder) == [Q + GROUP]
    kq01 = "author/questions/KQ01.yaml: "
    short = A + "skill_group raw-schema: needs 10, has 9"
    _b3(folder, "KQ")
    _question(folder, "author", "KQ01", set="dev", **_spec("C1m1"))
    assert _fails(folder) == [kq01 + GROUP, short]
    _b3q(folder, "KQ01", {"skill_group": "graph"})
    wrong = "skill_group: Input should be 'raw-schema', 'Graph' or 'Databricks'"
    assert _fails(folder) == [kq01 + wrong, short]


@pytest.mark.parametrize(
    ("prefix", "edits", "lines"),
    [
        ("KQ", {}, []),
        ("PQ", {}, []),
        ("KQ", {"KQ01": {"dropped": True, "w_answerable": False}}, []),
        ("KQ", {"KQ30": None}, [A + "skill_group Databricks: needs 10, has 9"]),
        ("PQ", {"PQ90": None}, [A + "skill_group Databricks: needs 30, has 29"]),
        ("KQ", {"KQ01": {"set": "eval"}}, [A + "set: needs dev, has KQ01"]),
        ("PQ", {"PQ01": {"set": "dev"}}, [A + "set: needs eval, has PQ01"]),
        ("KQ", {"KQ01": TRAP}, [A + "key_status: needs final, has KQ01"]),
        (
            "KQ",
            {"KQ01": "S1e1"},
            [A + "single-source: needs one platform and 0 hops, has KQ01"],
        ),
        (
            "KQ",
            {"KQ01": "C1m0"},
            [A + "cross-source: needs both platforms and 1 to 4 hops, has KQ01"],
        ),
        (
            "KQ",
            {"KQ01": "S7ef"},
            [A + "S7: needs Databricks only and no tables of record, has KQ01"],
        ),
    ],
)
def test_b3_mix_has_equal_groups_one_set_and_final_keys(
    folder: Path,
    prefix: str,
    edits: dict[str, str | dict[str, object] | None],
    lines: list[str],
) -> None:
    _b3(folder, prefix)
    for qid, edit in edits.items():
        if edit is None:
            (folder / "author" / "questions" / f"{qid}.yaml").unlink()
        else:
            _b3q(folder, qid, edit)
    assert _fails(folder) == lines


@pytest.mark.parametrize(
    ("edits", "lines"),
    [
        ({}, []),
        ({"KQ60": None}, [A + "skill_group round 2 Databricks: needs 10, has 9"]),
        (
            {"KQ31": {"skill_group": "Graph"}},
            [
                A + "skill_group round 2 raw-schema: needs 10, has 9",
                A + "skill_group round 2 Graph: needs 10, has 11",
            ],
        ),
        ({"KQ30": None}, [A + "skill_group Databricks: needs 10, has 9"]),
        ({"KQ45": {"set": "eval"}}, [A + "set: needs dev, has KQ45"]),
    ],
)
def test_a_kq_second_round_has_ten_per_group_on_its_own(
    folder: Path, edits: dict[str, dict[str, object] | None], lines: list[str]
) -> None:
    _b3(folder, "KQ")
    for n in range(31, 61):
        _b3q(folder, f"KQ{n}")
    for qid, edit in edits.items():
        if edit is None:
            (folder / "author" / "questions" / f"{qid}.yaml").unlink()
        else:
            _b3q(folder, qid, edit)
    assert _fails(folder) == lines


THIRDS = [range(start, 91, 3) for start in (1, 2, 3)]


@pytest.mark.parametrize(
    ("groups", "lines"),
    [
        ({"Graph": THIRDS[0]}, []),
        ({"Databricks": THIRDS[1], "raw-schema": THIRDS[2]}, []),
        (dict(zip(check_questions.GROUPS, THIRDS, strict=True)), []),
        (
            {"Databricks": THIRDS[2][:29]},
            [A + "skill_group Databricks: needs 30, has 29"],
        ),
        (
            {"raw-schema": range(1, 32)},
            [A + "skill_group raw-schema: needs 30, has 31"],
        ),
    ],
)
def test_a_pq_half_tallies_only_the_groups_it_holds(
    folder: Path, groups: dict[str, range], lines: list[str]
) -> None:
    _b3(folder, "PQ")
    for path in (folder / "author" / "questions").glob("*.yaml"):
        path.unlink()
    for group, numbers in groups.items():
        for n in numbers:
            _b3q(folder, f"PQ{n:02}", {"skill_group": group})
    assert _fails(folder) == lines


def test_b3_key_files_take_the_author_prefix(folder: Path) -> None:
    _b3(folder, "PQ")
    _key(folder, "GQ02")
    assert _fails(folder) == [
        "keycheck/keys/: ids must have the PQ prefix",
        "keycheck/keys/: ids mix prefixes",
    ]
    shutil.rmtree(folder / "author")
    (folder / "keycheck" / "keys" / "GQ02.yaml").unlink()
    assert _fails(folder) == []


@pytest.mark.parametrize(
    ("build", "lines"),
    [
        (lambda f: None, []),
        (
            lambda f: (f / "author" / "questions" / "PQ88.yaml").unlink(),
            [A + "skill_group Graph: needs 30, has 29"],
        ),
        (
            lambda f: (f / "author" / "questions" / "KQ60.yaml").unlink(),
            [A + "skill_group round 2 Databricks: needs 10, has 9"],
        ),
        (
            lambda f: _b3q(f, "PQ01", {"set": "dev", "skill_group": "Graph"}),
            [A + "set: needs eval, has PQ01"],
        ),
        (lambda f: _key(f, "KQ02"), []),
        (
            lambda f: _key(f, "GQ02"),
            [
                "keycheck/keys/: ids must have the KQ or PQ prefix",
                "keycheck/keys/: ids mix prefixes",
            ],
        ),
        (
            lambda f: _question(f, "author", "CQ02"),
            ["author/: ids mix prefixes"],
        ),
    ],
)
def test_one_author_half_holds_the_kq_and_pq_sets_side_by_side(
    folder: Path, build: Callable[[Path], None], lines: list[str]
) -> None:
    """B3's author/ holds the 60 calibration questions and the pool together.
    Each set meets its own rules, and only that pair of prefixes may mix."""
    _b3(folder, "KQ")
    for n in range(31, 61):
        _b3q(folder, f"KQ{n}")
    for n in range(1, 91, 3):
        _b3q(folder, f"PQ{n:02}", {"skill_group": "Graph"})
    _write(folder / "keycheck" / "inbox" / "run-1.yaml", ["KQ01", "PQ01"])
    _key(folder, "PQ01")
    build(folder)
    assert sorted(_fails(folder)) == sorted(lines)


def test_rerun_runs_each_author_half_and_not_keycheck(
    planted: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _half(planted, "gpt-fallback", *FULL["GQ"])
    ids = sorted(FULL["CQ"] + FULL["GQ"])
    assert _rerun(planted, capsys) == (0, [f"{qid} pass" for qid in ids])
    assert check_questions.main([str(planted)]) == 0
    assert capsys.readouterr().out == "OK\n"


def test_rerun_checks_the_shape_first_and_runs_no_query(
    folder: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delattr(duck, "connect")
    _question(folder, "author", "CQ01", question=TEXT + " On Databricks.")
    assert _rerun(folder, capsys) == (1, [Q + "question: a platform word"])


def test_rerun_loads_the_data_once_in_an_empty_temp_folder(
    planted: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _half(planted, "gpt-fallback", *FULL["GQ"])
    calls: list[tuple[list[str], list[Path]]] = []
    real = duck.connect

    def spy(found: list[tuple[str, str, str, str, Path]], temp: Path) -> object:
        calls.append(([src[4].name for src in found], list(temp.iterdir())))
        assert not temp.is_relative_to(planted)
        return real(found, temp)

    monkeypatch.setattr(duck, "connect", spy)
    assert _rerun(planted, capsys)[0] == 0
    assert calls == [(["sales.parquet"], [])]


TWO_ROWS = "SELECT * FROM (VALUES ('b'), ('a'), ('b')) t(x)"


@pytest.mark.parametrize(
    ("kind", "sql", "value"),
    [
        ("value", "SELECT 3", 3),
        ("value", "SELECT 3, 4", ValueError),
        ("value", "SELECT 3 WHERE false", ValueError),
        ("value", TWO_ROWS, ValueError),
        ("set", TWO_ROWS, ["b", "a"]),
        ("set", "SELECT 3 WHERE false", []),
        ("set", "SELECT 3, 4 WHERE false", ValueError),
        ("ranked_list", TWO_ROWS + " ORDER BY x", ["a", "b", "b"]),
        ("boolean", "SELECT false", False),
        ("boolean", "SELECT 0", ValueError),
        ("boolean", "SELECT true UNION ALL SELECT true", ValueError),
    ],
)
def test_rows_turn_into_a_fact_value(kind: str, sql: str, value: object) -> None:
    """The live path gives fact_shape the same rows and width, for the same value."""
    with duckdb.connect() as con:
        cursor = con.execute(sql)
        cells = [row[0] for row in cursor.fetchall()]
        width = len(cursor.description or ())
        calls: tuple[Callable[[], object], ...] = (
            lambda: check_questions.fact_value(con, kind, sql),
            lambda: check_questions.fact_shape(kind, width, cells),
        )
        for call in calls:
            if value is ValueError:
                with pytest.raises(ValueError, match=kind):
                    call()
            else:
                assert call() == value


SET = {"type": "set", "tolerance": "exact"}
LIST = {"type": "ranked_list", "tolerance": "exact"}
BOOL = {"type": "boolean", "tolerance": "exact"}


@pytest.mark.parametrize(
    ("changes", "value", "same"),
    [
        ({"tolerance": {"abs": 0.5}, "key": 10}, 10.4, True),
        ({"tolerance": {"abs": 0.5}, "key": 10}, 10.6, False),
        ({"tolerance": {"abs": 0}, "key": 98765}, 98765, True),
        ({"tolerance": {"rel": 0.01}, "key": 200}, Decimal("201.9"), True),
        ({"tolerance": {"rel": 0.01}, "key": 200}, 202.5, False),
        ({"tolerance": {"rel": 0.01}, "key": 200}, "200", False),
        ({"tolerance": "exact", "key": 7}, Decimal("7.0"), True),
        ({"tolerance": "exact", "key": " North "}, "nORTH", True),
        ({"tolerance": "exact", "key": "North"}, "South", False),
        ({"tolerance": "exact", "key": "2026-03-31"}, datetime.date(2026, 3, 31), True),
        (SET | {"key": ["A", "b"]}, ["b", "a"], True),
        (SET | {"key": ["a", "b"]}, ["a"], False),
        (LIST | {"key": ["a", "b"]}, ["A", "b"], True),
        (LIST | {"key": ["a", "b"]}, ["b", "a"], False),
        (BOOL | {"key": True}, True, True),
        (BOOL | {"key": False}, True, False),
    ],
)
def test_a_value_matches_its_key_by_tolerance(
    changes: dict[str, object], value: object, same: bool
) -> None:
    fact = check_questions.Fact.model_validate(FACT | changes)
    assert check_questions.matches(fact, value) is same


AUTHOR_SQL = Path("author") / "sql"


def _cq01(part: str, sql: str) -> Callable[[Path], None]:
    """A build step that rewrites one CQ01 query."""
    return lambda folder: _sql(folder / AUTHOR_SQL / f"CQ01.{part}.sql", sql)


@pytest.mark.parametrize(
    ("build", "line"),
    [
        (_q(key_status="needs_trap", current_output={"total_units": 1}), "pass"),
        (_q(answer_schema=[*SCHEMA, *DECLINE]), "pass"),
        (_q("SELECT 98764"), "fail"),
        (_cq01("hop-1", "SELECT 'b'"), "fail"),
        (_cq01("ref-2", "SELECT DATE '2026-04-01'"), "fail"),
        (_cq01("mis-1", "SELECT 98765"), "fail"),
        (_q("SELECT units FROM pharma_demo.core.nope"), "fail"),
        (_q("SELECT 98764", dropped=True), None),
    ],
)
def test_a_question_passes_when_its_queries_give_its_keys(
    planted: Path,
    capsys: pytest.CaptureFixture[str],
    build: Callable[[Path], None],
    line: str | None,
) -> None:
    build(planted)
    lines = [ln for ln in _rerun(planted, capsys)[1] if ln.startswith("CQ01")]
    assert lines == ([] if line is None else [f"CQ01 {line}"])


def test_rerun_prints_only_sorted_ids_and_writes_nothing(
    planted: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _sql(planted / AUTHOR_SQL / "CQ02.ref.sql", "SELECT units FROM nope")
    before = sorted(planted.rglob("*"))
    want = [f"{qid} {'fail' if qid == 'CQ02' else 'pass'}" for qid in FULL["CQ"]]
    assert _rerun(planted, capsys) == (1, want)
    assert sorted(planted.rglob("*")) == before
