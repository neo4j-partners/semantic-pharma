"""Contract pairs P1 to P7: arms D and N give equal answers on the same inputs.

Each test runs both sides through the seam in sides.py and checks its pair's
"equal when" rule from docs/b3/tool-contract.md. P8 keeps today's test,
tests/pharma_semantic_databricks/test_purpose_agreement.py.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from pharma_semantic.databricks.common import uc_table
from pharma_semantic.databricks.context import BuildContext
from pharma_semantic.neo4j.catalog import ManifestCatalogReader, compile_catalog
from pharma_semantic.neo4j.model import LoadPlan
from pharma_semantic.shared.certified import load_certified
from pharma_semantic.shared.manifest import Catalog, load_manifest
from pharma_semantic.shared.tool_contract import REFERENCE_SETS, to_n_terms
from pharma_settings.resources import DEFAULT_NAMES, ResourceNames

from ...pharma_data.conftest import data_dir  # noqa: F401
from .sides import (
    DSide,
    JoinAnswer,
    MetricFilter,
    NSide,
    PairGraph,
    SharedMetric,
    d_name,
    warehouse_tables,
)

WAREHOUSE_SETS: tuple[str, ...] = ("market_definition", "reject_codes", "channels")
WAREHOUSE_SETS += ("territories", "ndc_crosswalk")
PLATFORM_META = frozenset({"platform", "latency_s", "sql"})
SQL_TEXT = re.compile(r"\bSELECT\b|\bJOIN\b|\bFROM\s+\w+\.\w+")

ROOT = Path(__file__).resolve().parents[3]
CERTIFIED = ROOT / "semantic/shared/certified"
TABLES = ROOT / "contracts/tables.json"

# Written from domain.yaml's concepts and org.yaml's roles, one per area.
CONTEXT_CALLS = [
    ("Which payers rejected the most claims, by rejection group?", "MARKET_ACCESS", ()),
    ("Which finished goods are exposed if one supplier stops?", "SUPPLY_PLANNER", ()),
    ("How did share move by territory?", "FIELD_SALES", ("TherapeuticMarket",)),
    ("Days of supply at each DC", "SUPPLY_PLANNER", ("DistributionCenter",)),
]


def _path(
    name: str, ends: tuple[str, str], tables: str, transform: str = ""
) -> dict[str, Any]:
    """A join_paths.yaml entry whose steps read the fixture tables t<n>."""
    steps = [f"pharma_demo.fx.t{n}.k" for n in tables.split()]
    entry: dict[str, Any] = {
        "name": name,
        "from_concept": ends[0],
        "to_concept": ends[1],
    }
    entry |= {"platforms": ["databricks"], "description": name, "steps": steps}
    return entry | ({"transform": transform} if transform else {})


# Each group of paths shares tables only within itself, so each case below has
# one answer under the contract's P4 rule.
JOIN_PATHS = [
    _path("Payer to Plan one", ("Payer", "Plan"), "1 2", "trim plan ids"),
    _path("Payer to Plan two", ("Plan", "Payer"), "1 3"),
    _path("Prescriber to Channel", ("Prescriber", "Channel"), "4 5"),
    _path("Claim to Formulary", ("Claim", "Formulary"), "5 6"),
    _path("Territory to District", ("Territory", "District"), "7 8"),
    _path("SalesRep to Call", ("SalesRep", "Call"), "8 9"),
    _path("Plant to Shipment", ("Plant", "Shipment"), "9 10"),
    _path("Material to BillOfMaterials", ("Material", "BillOfMaterials"), "11 12"),
    _path("Material to PurchaseOrder", ("Material", "PurchaseOrder"), "11 13"),
    _path(
        "DistributionCenter to Wholesaler",
        ("DistributionCenter", "Wholesaler"),
        "12 13 14",
    ),
]
JOIN_CASES = {
    "direct": ("Payer", "Plan", ("Payer to Plan one", "Payer to Plan two")),
    "direct, reversed": ("Plan", "Payer", ("Payer to Plan one", "Payer to Plan two")),
    "chain of 2": (
        "Prescriber",
        "Formulary",
        ("Prescriber to Channel", "Claim to Formulary"),
    ),
    "chain of 2 from a table": (
        "pharma_demo.fx.t4",
        "Formulary",
        ("Prescriber to Channel", "Claim to Formulary"),
    ),
    "chain of 3": (
        "Territory",
        "Shipment",
        ("Territory to District", "SalesRep to Call", "Plant to Shipment"),
    ),
    "tie": (
        "Material",
        "Wholesaler",
        ("Material to BillOfMaterials", "DistributionCenter to Wholesaler"),
    ),
    "no path": ("Payer", "Shipment", ()),
}


def _n_terms(value: object) -> object:
    """A D side output with every string, keys included, in N's terms."""
    if isinstance(value, str):
        return to_n_terms(value)
    if isinstance(value, Mapping):
        return {_n_terms(k): _n_terms(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_n_terms(v) for v in value]
    return value


def _frozen_columns() -> dict[str, list[tuple[str, str]]]:
    """Each table's column names and types in the frozen tables.json order
    [contract 3.8]."""
    tables = json.loads(TABLES.read_text())["tables"]
    return {
        t["fq_name"]: [(c["name"], c["type"]) for c in t["columns"]] for t in tables
    }


def _typed(out: Mapping[str, Any]) -> list[tuple[str, str]]:
    return [(c["name"], c["type"]) for c in out["columns"]]


def _untyped(out: Mapping[str, Any]) -> dict[str, Any]:
    """A P2 answer less each column's ``type``, which each side checks against
    tables.json on its own (dbx-layer-11 rule 14)."""
    columns = [{k: v for k, v in c.items() if k != "type"} for c in out["columns"]]
    return {**out, "columns": columns}


def _in_d_names(out: Mapping[str, Any]) -> dict[str, Any]:
    """An N P2 answer with ``object`` and each constraint's ``references`` in D's
    names, after the ResourceNames mapping [contract 3.8]."""
    constraints = [
        c | {"references": c["references"] and d_name(c["references"])}
        for c in out["constraints"]
    ]
    return {**out, "object": d_name(out["object"]), "constraints": constraints}


def _one_line(sql: str) -> str:
    return " ".join(sql.split())


def test_the_term_map_swaps_each_d_term_for_n_terms() -> None:
    text = "uc_describe_object reads a Unity Catalog object, metric views and a "
    text += "Unity Catalog function, and Unity Catalog functions read tables."
    expected = "describe_object reads a knowledge graph node, metrics and a "
    expected += "certified query, and certified queries read tables."
    assert to_n_terms(text) == expected
    d_function = f"{DEFAULT_NAMES.semantic_catalog}.tools.get_reference"
    assert to_n_terms(f"{d_function}(x)") == "get_reference(x)"


@pytest.mark.parametrize(("question", "role", "focus"), CONTEXT_CALLS)
def test_p1_context_gives_equal_knowledge_keys(
    d_side: DSide, n_side: NSide, question: str, role: str, focus: tuple[str, ...]
) -> None:
    d_keys = d_side.context_keys(question, role, focus)
    assert d_keys
    assert d_keys == n_side.context_keys(question, role, focus)


def test_p2_describe_object_is_equal_after_the_term_map(
    d_side: DSide, n_side: NSide, metrics: list[SharedMetric]
) -> None:
    """dbx-layer-11 rule 14: every field is equal except column ``type``. The
    fixture manifest N reads here holds other types, so D's types meet
    tables.json here and N's in the seed-42 test below."""
    columns = _frozen_columns()
    tables = ["pharma_demo.core.product", "SUPPLY_DEMO.dbo.SUPPLIER"]
    names = [*tables, *(m.name for m in metrics)]
    names += [path.stem for path in sorted(CERTIFIED.glob("*.sql"))]
    for name in names:
        d_out = d_side.describe_object(name)
        n_out = n_side.describe_object(name)
        assert d_out["found"] and n_out["found"], name
        if name in tables:
            want = [column for column, _ in columns[name]]
            for side, out in (("N", n_out), ("D", d_out)):
                got = [c["name"] for c in out["columns"]]
                assert got == want, (side, name)
            assert _typed(d_out) == columns[name], name
        d_terms = _n_terms(_untyped(d_out))
        assert d_terms == _n_terms(_in_d_names(_untyped(n_out))), name


@pytest.fixture(scope="module")
def n_seed42(data_dir: Path, ctx: BuildContext) -> NSide:  # noqa: F811
    """N's catalog as production builds it, from a fresh seed-42 manifest, never
    the test fixture manifest or a local ``data/`` folder [seq M1 on db9de727]."""
    manifest = load_manifest(data_dir / "manifest.json")
    plan = LoadPlan()
    compile_catalog(plan, ManifestCatalogReader(manifest), ctx.kb)
    return NSide(PairGraph(plan))


def test_p2_n_column_types_are_tables_json_s(n_seed42: NSide) -> None:
    """dbx-layer-11 rule 14: N's P2 column types meet tables.json for all 43
    tables, so with D's check above both sides meet one source."""
    columns = _frozen_columns()
    assert len(columns) == 43
    for name, want in columns.items():
        assert _typed(n_seed42.describe_object(name)) == want, name


def test_p3_both_sides_compile_from_the_same_shared_spec(
    d_side: DSide, n_side: NSide, metrics: list[SharedMetric]
) -> None:
    assert metrics
    for m in metrics:
        calls: list[tuple[tuple[str, ...], tuple[MetricFilter, ...]]] = [((), ())]
        calls += [((m.dimensions[0],), ())] if m.dimensions else []
        calls += (
            [((), (MetricFilter(m.filter_columns[0], "=", "x"),))]
            if m.filter_columns
            else []
        )
        for dims, filters in calls:
            d_query = d_side.metric_query(m.name, dims, filters)
            assert d_query == n_side.metric_query(m.name, dims, filters), m.name
            assert not isinstance(d_query, str), d_query
            spec = (d_query.source_table, d_query.expression)
            assert spec == (m.source_table, m.expression), m.name
            assert (d_query.dimensions, d_query.filters) == (dims, filters), m.name
        bad = (("not_a_declared_column",), ())
        d_error = d_side.metric_query(m.name, *bad)
        assert isinstance(d_error, str), m.name
        assert d_error == n_side.metric_query(m.name, *bad), m.name


@pytest.mark.parametrize(
    ("start", "end", "chosen"), JOIN_CASES.values(), ids=JOIN_CASES
)
def test_p4_join_path_follows_the_contract_rule(
    d_side: DSide, n_side: NSide, start: str, end: str, chosen: tuple[str, ...]
) -> None:
    by_name = {p["name"]: p for p in JOIN_PATHS}
    if chosen:
        steps = tuple(tuple(by_name[n]["steps"]) for n in chosen)
        transforms = tuple(by_name[n].get("transform") for n in chosen)
        expected = JoinAnswer(chosen, steps, transforms)
    else:
        expected = JoinAnswer((), (), (), "no approved join path")
    assert d_side.join_path(JOIN_PATHS, start, end) == expected
    assert n_side.join_path(JOIN_PATHS, start, end) == expected


@pytest.mark.parametrize("name", ["trace_supply_exposure", "shortest_bom_path"])
def test_p5_p6_both_sides_hold_the_shared_sql(
    d_side: DSide, n_side: NSide, name: str
) -> None:
    """The shared SQL as load_certified reads it, its comment lines left out."""
    [shared] = [_one_line(q.text) for q in load_certified() if q.name == name]
    assert _one_line(d_side.certified_sql(name)) == shared
    assert _one_line(n_side.certified_sql(name)) == shared


def _envelope(out: Mapping[str, Any]) -> dict[str, object]:
    """A P7 envelope in N's terms, less the meta fields each platform fills its
    own way: D names its platform and stamps the call it ran, and N's graph read
    has neither. Each side times itself. The rows keep their text and their
    returned order: contract 3.9 seq M1 makes the row text byte-equal, and
    3.8 seq S1 fixes the order."""
    meta = {k: v for k, v in out["meta"].items() if k not in PLATFORM_META}
    result = out["result"]
    if isinstance(result, Mapping):
        result = {
            str(_n_terms(k)): v if k == "rows" else _n_terms(v)
            for k, v in result.items()
        }
    elif not isinstance(result, list):
        result = _n_terms(result)
    rest = {k: _n_terms(v) for k, v in out.items() if k not in ("result", "meta")}
    return {**rest, "meta": _n_terms(meta), "result": result}


def _fields(value: object, path: str = "") -> set[str]:
    """Every field path in ``value``: ``.a.b`` in a mapping, ``[]`` in a list."""
    if isinstance(value, Mapping):
        inner = {f for k, v in value.items() for f in _fields(v, f"{path}.{k}")}
        return inner | {f"{path}.{k}" for k in value}
    if isinstance(value, list):
        return {f for v in value for f in _fields(v, f"{path}[]")}
    return set()


def _strings(value: object) -> list[str]:
    """Every string in ``value``, keys included. ``row_json`` stays text, never
    decoded [cross-layer rule 15]."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, Mapping):
        return [s for k, v in value.items() for s in (str(k), *_strings(v))]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def _p7_equal(d_side: DSide, n_side: NSide, set_name: str, key: str | None) -> None:
    """Cross-layer rule 11 [seq check 3]: the whole result envelope is equal
    after the term map, N adds no field D lacks, and N shows no SQL text that
    D does not (a prior decision's rows hold query text as data). A warehouse
    set's N statement is shown to the model as D's after the term map
    [neo-layer-9 rule 22 R2], and N's audit record keeps the statement its
    warehouse ran with that shown text [p7-seed review, seq S1]."""
    d_out, n_out = d_side.reference(set_name, key), n_side.reference(set_name, key)
    assert _fields(n_out) <= _fields(_n_terms(d_out)), (set_name, key)
    d_sql = [to_n_terms(s["sql"]) for s in d_out["meta"]["sql"]]
    n_sql = [s["sql"] for s in n_out["meta"]["sql"]]
    assert n_sql == (d_sql if set_name in WAREHOUSE_SETS else []), (set_name, key)
    if set_name in WAREHOUSE_SETS:
        record, ran = n_side.reference_record(set_name, key)
        stamps = record["meta"]["sql"]
        assert [s["sql"] for s in stamps] == ran, (set_name, key)
        assert [s["shown"] for s in stamps] == n_sql, (set_name, key)
    sql_in_d = {s for s in _strings(_n_terms(d_out)) if SQL_TEXT.search(s)}
    sql_in_n = {s for s in _strings(n_out) if SQL_TEXT.search(s)}
    assert sql_in_n <= sql_in_d, (set_name, key)
    assert _envelope(d_out) == _envelope(n_out), (set_name, key)


def _first_key(d_side: DSide, set_name: str) -> str:
    """The first key that is not null in the rows D returns for ``set_name``
    with no key. A left join can leave a row's key null (ndc_crosswalk)."""
    rows = d_side.reference(set_name, None)["result"]["rows"]
    keys = [r["key_value"] for r in rows if r["key_value"] is not None]
    assert keys, set_name
    key: str = keys[0]
    return key


@pytest.mark.parametrize("keyed", [False, True], ids=["no-key", "key"])
@pytest.mark.parametrize("set_name", REFERENCE_SETS)
def test_p7_reference_envelopes_are_equal(
    d_side: DSide, n_side: NSide, set_name: str, keyed: bool
) -> None:
    """Cross-layer rule 11, with no key, and with a key that matches a row, the
    same key in the other case, and one that matches none [p7-seed rule 2,
    review NIT 2]."""
    first = _first_key(d_side, set_name)
    for key in (first, first.swapcase(), "NO-SUCH-KEY") if keyed else (None,):
        _p7_equal(d_side, n_side, set_name, key)


def test_p7_seeded_tables_are_the_seed42_manifest_s(
    d_side: DSide,
    ctx: BuildContext,
    data_dir: Path,  # noqa: F811
) -> None:
    """p7-seed rule 1: each table the warehouse sets read holds the seed-42
    manifest's columns, types and row count, under the run's ResourceNames."""
    catalog = Catalog(load_manifest(data_dir / "manifest.json"))
    names = ResourceNames.from_env()
    for ref in warehouse_tables(ctx.kb.warehouse_sets):
        table = catalog.table(ref)
        assert table is not None and table.row_count, ref
        target = names.physical(ref)
        described = d_side.store.execute(f"DESCRIBE {target}").fetchall()
        want = [(c.name, _duck_type(d_side, c.type)) for c in table.columns]
        assert [(r[0], r[1]) for r in described] == want, ref
        count = d_side.store.execute(f"SELECT COUNT(*) FROM {target}").fetchall()  # noqa: S608 - names from the manifest.
        assert count == [(table.row_count,)], ref


def _duck_type(d_side: DSide, sql_type: str) -> str:
    """The DuckDB type a manifest column type names."""
    typed = d_side.store.execute(f"SELECT typeof(CAST(NULL AS {sql_type}))")
    [(name,)] = typed.fetchall()
    return str(name)


@pytest.mark.parametrize("set_name", WAREHOUSE_SETS)
def test_p7_compare_fails_on_a_seeded_row_that_differs(
    d_side: DSide, n_side: NSide, ctx: BuildContext, set_name: str
) -> None:
    """p7-seed rule 3: N reads a store where the rows behind D's first key are
    changed, in a transaction rolled back after. N's read has no error and its
    rows differ from D's [review NIT 1], and the pair compare fails on them
    [review MUST 1]."""
    [ws] = [w for w in ctx.kb.warehouse_sets if w.name == set_name]
    table, _, column = ws.fields[ws.key].rpartition(".")
    target = ResourceNames.from_env().physical(uc_table(table))
    first = _first_key(d_side, set_name)
    changed = d_side.store.cursor()
    changed.execute("BEGIN TRANSACTION")
    try:
        changed.execute(
            f"UPDATE {target} SET {column} = {column} || '~' "  # noqa: S608 - names from the knowledge.
            f"WHERE LOWER(CAST({column} AS STRING)) = LOWER($key)",
            {"key": first},
        )
        d_rows = d_side.reference(set_name, None)["result"]["rows"]
        n_out = replace(n_side, store=changed).reference(set_name, None)
        assert "error" not in n_out, n_out["error"]
        assert n_out["result"]["rows"] != d_rows, set_name
        with pytest.raises(AssertionError):
            _p7_equal(d_side, replace(n_side, store=changed), set_name, None)
    finally:
        changed.execute("ROLLBACK")
    _p7_equal(d_side, n_side, set_name, None)


@pytest.mark.parametrize("set_name", ["no_such_set", "reject_codes"])
def test_p7_d_side_has_no_silent_fallback(
    d_side: DSide, tmp_path: Path, set_name: str
) -> None:
    """Cross-layer review round 2 R2-S1: a set with no branch of its own raises
    and names the set, whether it is unknown or its warehouse branch is gone."""
    functions = d_side.compiled / "sql" / "60_functions.sql"
    parts = functions.read_text(encoding="utf-8").split("\n  UNION ALL\n  ")
    kept = [p for p in parts if f"'{set_name}' AS set_name" not in p]
    assert len(parts) - len(kept) == (set_name != "no_such_set")
    (tmp_path / "sql").mkdir()
    (tmp_path / "sql" / functions.name).write_text("\n  UNION ALL\n  ".join(kept))
    with pytest.raises(ValueError, match=set_name):
        replace(d_side, compiled=tmp_path).reference(set_name, None)


def test_the_warehouse_sets_are_the_knowledge_s(ctx: BuildContext) -> None:
    assert sorted(WAREHOUSE_SETS) == sorted(w.name for w in ctx.kb.warehouse_sets)
