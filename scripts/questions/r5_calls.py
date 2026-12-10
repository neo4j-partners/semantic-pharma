"""Write the R5 equality calls, arms.md rule 10 [contract M2].

Usage: uv run python scripts/questions/r5_calls.py values runs-local/r5-values.yaml
       uv run python scripts/questions/r5_calls.py calls runs-local/r5-values.yaml OUT

It reads the shared metric specs and the certified query inputs only, and runs
nothing live. For each ratified metric it writes one P3 call with no
dimension, one with the first declared dimension and one with one declared
filter. The filter's column is the first dimension whose expression is not a
raw column, such as a month, else the first dimension [seq, revision 3.4
check]. It writes one call each for P5 and P6, with every certified input.

Each value comes from the values file [r5-inputs rule 1, seq M1], which
``values`` writes from seed 42 generated in a temporary folder, never data/:
a filter is ``=`` the first non-null value, sorted, of its column over the
metric's rows after its WHERE, a DATE_TRUNC month as its ISO date; P5 and P6
take the first sorted supplier_material pair and non-FG x FG material pair
whose query returns rows. The file records the manifest hash K's reference
index pins [seq E1]; no arm reads it. R5 counts equal as the same rows or the
same refusal on both sides [contract 3.3]. P3's required
``role`` is left out: R5 runs each call under each principal and adds the
principal's role. No call is written for G, which has genie_ask only, by the
user's ruling of 2026-12-06.
"""

from __future__ import annotations

import argparse
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import sqlglot
import yaml
from pydantic import BaseModel, ConfigDict, Field
from sqlglot import exp

from pharma_data.generate import generate
from pharma_semantic.shared.certified import CertifiedQuery, load_certified
from pharma_semantic.shared.manifest import load_manifest
from pharma_semantic.shared.metric_specs import SharedMetricSpec, load_metric_specs
from pharma_semantic.shared.tool_contract import TOOL_PAIRS

CERTIFIED_PAIRS = ("P5", "P6")
Value = str | int | float


class R5Values(BaseModel):
    """P3 filter values by metric and column; P5 and P6 inputs by pair."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    manifest_hash: str = Field(pattern="^[0-9a-f]{64}$")
    filters: dict[str, dict[str, Value]]
    certified: dict[str, dict[str, str]]


@dataclass(frozen=True)
class R5Call:
    id: str
    pair: str
    d_tool: str
    n_tool: str
    input: dict[str, Any]


def _call(call_id: str, pair: str, tool_input: dict[str, Any]) -> R5Call:
    tools = TOOL_PAIRS[pair]
    return R5Call(call_id, pair, tools.d_tool, tools.n_tool, tool_input)


def is_column(expr: str) -> bool:
    """Whether a dimension's expression is a bare column."""
    return isinstance(sqlglot.parse_one(expr, read="databricks"), exp.Column)


def filter_column(spec: SharedMetricSpec) -> str:
    first = spec.dimensions[0].name
    return next((d.name for d in spec.dimensions if not is_column(d.expr)), first)


def seeded(data_dir: Path) -> duckdb.DuckDBPyConnection:
    """The data set in DuckDB, each table a view under its lower-cased manifest
    and federated names."""
    con = duckdb.connect()
    for t in load_manifest(data_dir / "manifest.json").tables:
        cols = ", ".join(f"CAST({c.name} AS {c.type}) AS {c.name}" for c in t.columns)
        for name in sorted({n.lower() for n in (t.fq_name, t.federated_name) if n}):
            db, schema, _ = name.split(".")
            con.execute(f"ATTACH IF NOT EXISTS ':memory:' AS {db}")
            con.execute(f"CREATE SCHEMA IF NOT EXISTS {db}.{schema}")
            source = f"read_parquet('{data_dir / t.path}')"
            con.execute(f"CREATE VIEW {name} AS SELECT {cols} FROM {source}")
    return con


def _rows(con: duckdb.DuckDBPyConnection, sql: str, **params: str) -> list[Any]:
    [duck] = sqlglot.transpile(sql, read="databricks", write="duckdb")
    return con.execute(duck, params).fetchall()


def _value(v: object) -> Value:
    """A DuckDB value as file text: a DATE_TRUNC timestamp is its ISO date."""
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, str | int | float):
        return v
    raise TypeError(f"no file form for {type(v).__name__}")


def filter_value(con: duckdb.DuckDBPyConnection, spec: SharedMetricSpec) -> Value:
    expr = {d.name: d.expr for d in spec.dimensions}[filter_column(spec)]
    where = f" WHERE {spec.filter}" if spec.filter else ""
    sql = f"SELECT DISTINCT {expr} AS v FROM (\n{spec.source}\n) AS src{where}"
    rows = _rows(con, f"SELECT v FROM ({sql}) WHERE v IS NOT NULL ORDER BY v")
    return _value(rows[0][0])


def certified_values(
    con: duckdb.DuckDBPyConnection, queries: Mapping[str, CertifiedQuery]
) -> dict[str, dict[str, str]]:
    """The first sorted P5 and P6 inputs whose query returns rows."""
    links = "SELECT supplier_id, material_id FROM supply_demo.dbo.supplier_material"
    typed = "SELECT material_id FROM supply_demo.dbo.material WHERE material_typ"
    mats, fgs = (_rows(con, f"{typed} {op} 'FG' ORDER BY 1") for op in ("<>", "="))
    tries = {
        "P5": _rows(con, f"{links} ORDER BY 1, 2"),
        "P6": ((m, f) for (m,) in mats for (f,) in fgs),
    }
    out: dict[str, dict[str, str]] = {}
    for pair, pairs in tries.items():
        query = queries[TOOL_PAIRS[pair].n_tool]
        given = (dict(zip(query.inputs, p, strict=True)) for p in pairs)
        out[pair] = next(g for g in given if _rows(con, query.text, **g))
    return out


def pick_values(data_dir: Path) -> R5Values:
    manifest = load_manifest(data_dir / "manifest.json")
    con = seeded(data_dir)
    specs = load_metric_specs(manifest.as_of).values()
    filters = {
        s.name: {filter_column(s): filter_value(con, s)}
        for s in specs
        if s.status == "ratified" and s.dimensions
    }
    queries = {q.name: q for q in load_certified()}
    return R5Values(
        manifest_hash=manifest.manifest_hash,
        filters=filters,
        certified=certified_values(con, queries),
    )


def write_values(values: R5Values, out: Path) -> None:
    out.write_text(yaml.safe_dump(values.model_dump(), sort_keys=True), "utf-8")


def read_values(path: Path) -> R5Values:
    """The values file. A missing or malformed file raises."""
    return R5Values.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def metric_calls(spec: SharedMetricSpec, values: R5Values) -> list[R5Call]:
    name = spec.name
    calls = [_call(f"P3 {name}", "P3", {"metric": name})]
    if not spec.dimensions:
        return calls
    first = spec.dimensions[0].name
    by = {"metric": name, "dimensions": [first]}
    column = filter_column(spec)
    value = values.filters[name][column]
    where = {"metric": name, "filters": [{"column": column, "op": "=", "value": value}]}
    calls.append(_call(f"P3 {name} by {first}", "P3", by))
    calls.append(_call(f"P3 {name} where {column}", "P3", where))
    return calls


def r5_calls(
    specs: Mapping[str, SharedMetricSpec],
    certified: Sequence[CertifiedQuery],
    values: R5Values,
) -> list[R5Call]:
    calls = [
        c
        for s in specs.values()
        if s.status == "ratified"
        for c in metric_calls(s, values)
    ]
    queries = {q.name: q for q in certified}
    for pair in CERTIFIED_PAIRS:
        query = queries[TOOL_PAIRS[pair].n_tool]
        given = {k: values.certified[pair][k] for k in query.inputs}
        calls.append(_call(f"{pair} {query.name}", pair, given))
    return calls


def write(calls: Sequence[R5Call], out: Path) -> None:
    text = yaml.safe_dump({"calls": [asdict(c) for c in calls]}, sort_keys=False)
    out.write_text(text, encoding="utf-8")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", choices=("values", "calls"))
    parser.add_argument("paths", type=Path, nargs="+", help="[VALUES] OUT")
    args = parser.parse_args(argv)
    if args.step == "values":
        [values_out] = args.paths
        with tempfile.TemporaryDirectory() as tmp:
            generate(42, Path(tmp))
            write_values(pick_values(Path(tmp)), values_out)
        return 0
    values_file, out = args.paths
    # The calls read only names and dimensions, which no as-of date changes.
    specs = load_metric_specs(datetime.now(UTC).date().isoformat())
    calls = r5_calls(specs, load_certified(), read_values(values_file))
    write(calls, out)
    print(f"{len(calls)} R5 calls written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
