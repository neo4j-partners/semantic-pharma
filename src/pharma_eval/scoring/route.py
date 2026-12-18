"""The route score of one run: which tables it read and how it crossed.

A question file's ``route_key`` lists the tables of record per platform and the decoy
tables, each fully qualified in lower case. The run's SQL is every statement the agent
wrote plus the SQL Genie reported; the harness's describe_table samples are left out.
Each statement goes through the parse in ``compare``. A two-part name takes its
platform's catalog, ``pharma_demo`` on Databricks and ``supply_demo`` on Fabric. A
lookup is not a read. A metric view read counts as a read of its source tables.

A statement is a certified query use when its tree, with identifiers case-folded,
equals a certified ``.sql`` file's tree, where each parameter matches any literal. A
call to the UC function named after the file is a use too, and every other table that
statement names is a read of its own. A use reads every table in its file. Route recall
is the share of tables of record read, or None when the key lists none. Decoy use is
whether any decoy was read. A run whose Genie SQL is missing gets neither. The crossing
label is the first that fits: "unknown" when Genie's SQL is missing, "not applicable"
on a Snowflake record, whose tables all sit in one database, "certified only",
"certified plus SQL", "one federated query", "several queries", "did not cross".

A Snowflake statement's table names go back through the SF-007 name map to their
logical Databricks names before any of this, so it scores as the same statement in
Databricks names. The map is built from the environment for each such statement.

The compiled Snowflake layer counts as the Databricks layer does. A read of one of
its semantic views, or of the view's ``_rows`` view, is a read of the sources listed
for the metric view of the same name. A call to its function named after a certified
file is a use of that file.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from sqlglot import exp

from pharma_eval.records import Arm, ExecutedStatement, ToolUse
from pharma_eval.scoring.auditor import AuditPolicy
from pharma_eval.scoring.compare import _statements, _uses, databricks_tables
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse_names import SnowflakeNames
from pharma_semantic.shared.cli_common import DEFAULT_CONFIG
from pharma_semantic.shared.knowledge import REPO_KNOWLEDGE_DIR
from pharma_semantic.shared.tool_contract import UC_DESCRIBE_TOOLS, Platform
from pharma_settings import REPO_DIR
from pharma_settings.resources import DEFAULT_NAMES

CERTIFIED_DIR = REPO_KNOWLEDGE_DIR.parent / "certified"
VIEW_SOURCES = REPO_DIR / DEFAULT_CONFIG / "metric_view_sources.yaml"
CATALOGS = {Platform.DATABRICKS: DEFAULT_NAMES.data_catalog}
CATALOGS[Platform.FABRIC] = DEFAULT_NAMES.foreign_catalog
# The tool name prefix of each layer arm, and the layer tools that only describe.
LAYER_PREFIXES = {Arm.DATABRICKS: "uc_", Arm.SNOWFLAKE: "sf_"}
DESCRIBE_TOOLS = frozenset({*UC_DESCRIBE_TOOLS, "sf_describe_object"})
_Read = tuple[list[frozenset[str]], frozenset[str]]


class RouteKey(BaseModel, frozen=True):
    """The tables a right route reads, and the decoys a wrong one reads."""

    tables_of_record: dict[Platform, tuple[str, ...]] = Field(default_factory=dict)
    decoy_tables: tuple[str, ...] = ()


class _RouteFile(BaseModel):
    route_key: RouteKey | None = None


def load_route_key(path: Path) -> RouteKey | None:
    """The route key of one question file, or None when it has none. A bad key
    raises a ConfigError that names its fields only."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return _RouteFile.model_validate(data).route_key
    except ValidationError as exc:
        places = sorted({".".join(map(str, e["loc"])) for e in exc.errors()})
        raise ConfigError(f"{path}: fields {places} not valid") from None


@dataclass(frozen=True)
class RouteScore:
    recall: float | None
    decoy_use: bool | None
    crossing: str


@dataclass(frozen=True)
class _Certified:
    name: str
    tree: exp.Expr
    tables: frozenset[str]


def _fold_id(node: exp.Expr) -> exp.Expr:
    is_id = isinstance(node, exp.Identifier)
    return exp.Identifier(this=node.name.casefold()) if is_id else node


@cache
def _view_sources() -> dict[str, frozenset[str]]:
    try:
        data = yaml.safe_load(VIEW_SOURCES.read_text(encoding="utf-8"))
        return TypeAdapter(dict[str, frozenset[str]]).validate_python(data)
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        raise ConfigError(f"{VIEW_SOURCES} not valid: {exc}") from None


def _snowflake_views(database: str) -> dict[str, frozenset[str]]:
    """Each compiled semantic view and its rows view, with the sources of the
    Databricks metric view of the same name."""
    layer = f"{database}.pharma_semantic.".casefold()
    return {
        f"{layer}{name.rsplit('.', 1)[-1]}{end}": tables
        for name, tables in _view_sources().items()
        for end in ("", "_rows")
    }


def _tables(
    tree: exp.Expr,
    platform: Platform,
    views: Mapping[str, frozenset[str]] | None = None,
) -> frozenset[str]:
    """Qualified names of the tables a tree names, a metric view as its source
    tables; CTE names have no schema and a table function call is not a table."""
    names = (
        ".".join((t.catalog or CATALOGS[platform], t.db, t.name)).casefold()
        for t in tree.find_all(exp.Table)
        if t.db and not isinstance(t.this, exp.Anonymous)
    )
    sources = _view_sources() if views is None else views
    return frozenset().union(*(sources.get(n, {n}) for n in names))


@cache
def _certified() -> tuple[_Certified, ...]:
    if not (files := sorted(CERTIFIED_DIR.glob("*.sql"))):
        raise ConfigError(f"no certified query files in {CERTIFIED_DIR}")
    found = []
    for path in files:
        [tree] = _statements(path.read_text(encoding="utf-8"))
        tables = _tables(tree, Platform.DATABRICKS)
        found.append(_Certified(path.stem.casefold(), tree.transform(_fold_id), tables))
    return tuple(found)


def _same(pattern: object, node: object) -> bool:
    if isinstance(pattern, exp.Placeholder):
        return isinstance(node, exp.Literal | exp.Null | exp.Placeholder)
    if isinstance(pattern, list) and isinstance(node, list):
        return len(pattern) == len(node) and all(map(_same, pattern, node))
    if isinstance(pattern, exp.Expr):
        args = node.args if isinstance(node, exp.Expr) else {}
        pairs = ((pattern.args.get(k), args.get(k)) for k in pattern.args.keys() | args)
        return type(pattern) is type(node) and all(_same(*pair) for pair in pairs)
    return pattern == node


def _calls(tree: exp.Expr, anywhere: bool = False) -> set[str]:
    """The names of the table functions the statement calls. anywhere takes every
    function, since Snowflake wraps a table function in TABLE(...)."""
    if anywhere:
        return {f.name.casefold() for f in tree.find_all(exp.Anonymous)}
    tables = tree.find_all(exp.Table)
    return {t.this.name.casefold() for t in tables if isinstance(t.this, exp.Anonymous)}


def _crossing(uses: bool, other: list[frozenset[str]]) -> str:
    def catalogs(tables: frozenset[str]) -> set[str]:
        return {t.split(".")[0] for t in tables} & set(CATALOGS.values())

    if uses:
        return "certified plus SQL" if any(map(catalogs, other)) else "certified only"
    if any(len(catalogs(t)) == len(CATALOGS) for t in other):
        return "one federated query"
    if len(catalogs(frozenset().union(*other))) == len(CATALOGS):
        return "several queries"
    return "did not cross"


def _reads(statement: ExecutedStatement) -> Iterator[_Read]:
    """For each part that is not a lookup: the tables of the certified files it
    uses, and the other tables it reads."""
    platform, trees = statement.platform, _statements(statement.sql)
    views, snowflake = None, platform is Platform.SNOWFLAKE
    if snowflake:
        names = SnowflakeNames.from_env()
        views = _view_sources() | _snowflake_views(names.database)
        platform, trees = (
            Platform.DATABRICKS,
            [databricks_tables(t, names) for t in trees],
        )
    for tree in (t for t in trees if not _uses(t)[0]):
        norm = tree.transform(_fold_id)
        same = [c.tables for c in _certified() if _same(c.tree, norm)]
        called = _calls(tree, anywhere=snowflake)
        used = same or [c.tables for c in _certified() if c.name in called]
        yield used, frozenset() if same else _tables(tree, platform, views)


def _data(statements: Sequence[ExecutedStatement]) -> list[ExecutedStatement]:
    """The agent's data statements by started_at. A data statement names a table
    outside a lookup, or does not parse. A metadata tool's statement is never one."""
    ordered = sorted(statements, key=lambda s: s.started_at)
    meta = AuditPolicy.metadata_tools
    read = [s for s in ordered if s.agent_written and s.tool not in meta]
    parts = [[_uses(tree) for tree in _statements(s.sql)] for s in read]
    data = [not p or any(names for lookup, names in p if not lookup) for p in parts]
    return [s for s, d in zip(read, data, strict=True) if d]


def sql_use(statements: Sequence[ExecutedStatement]) -> tuple[bool | None, str]:
    """Whether the first data statement by started_at succeeded, None with no data
    statement, and the run's SQL origins sorted and joined with ";"."""
    data, sent = _data(statements), [s for s in statements if s.agent_written]
    origins = {"certified" if any(u for u, _ in _reads(s)) else s.source for s in sent}
    return data[0].error is None if data else None, ";".join(sorted(origins))


def layer_use(
    arm: Arm, uses: Sequence[ToolUse], statements: Sequence[ExecutedStatement]
) -> tuple[int, int | None]:
    """The run's layer tool calls, and the model turn of its first data call, None
    with no data call. Arm N's layer calls are its get_context calls and certified
    query uses. Arm D's are its genie_ask and uc_ tool calls, and arm S's its sf_
    tool calls. Each of them but the describe tool (P2, under any of its names) is
    a data call too. Arm W has none. A run_sql
    call is a data call when it sent a data statement. A statement turn of 0 is
    unknown."""
    turns = [s.turn for s in _data(statements) if s.tool == "run_sql" and s.turn]
    if prefix := LAYER_PREFIXES.get(arm):
        layer = [u for u in uses if u.tool == "genie_ask" or u.tool.startswith(prefix)]
        turns += [u.turn for u in layer if u.tool not in DESCRIBE_TOOLS]
        return len(layer), min(turns, default=None)
    if arm is Arm.WAREHOUSE:
        return 0, min(turns, default=None)
    certified = sum(len(c) for s in statements if s.agent_written for c, _ in _reads(s))
    context = sum(u.tool == "get_context" for u in uses)
    return context + certified, min(turns, default=None)


def route_score(
    route_key: RouteKey,
    statements: Sequence[ExecutedStatement],
    genie_missing: bool,
    warehouse_source: str = "databricks",
) -> RouteScore:
    if genie_missing:
        return RouteScore(None, None, "unknown")
    reads = [r for s in statements if s.agent_written for r in _reads(s)]
    used, other = [t for c, _ in reads for t in c], [tables for _, tables in reads]
    read = frozenset().union(*used, *other)
    record = [t for tables in route_key.tables_of_record.values() for t in tables]
    recall = sum(t in read for t in record) / len(record) if record else None
    decoy = bool(read & set(route_key.decoy_tables)) if record else None
    snowflake = warehouse_source == "snowflake"
    crossing = "not applicable" if snowflake else _crossing(bool(used), other)
    return RouteScore(recall, decoy, crossing)
