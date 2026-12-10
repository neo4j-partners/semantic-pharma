"""arms-wire-2 rules 1 and 3 (arms.md rule 10, contract M2): r5_calls.py writes
the R5 equality calls from the shared metric specs and the certified query
inputs only, and writes no G call, since G has genie_ask only. r5-inputs rule 1
[seq M1]: each value comes from the values file the seed-42 rule writes."""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Any, Protocol

import jsonschema
import pytest
import yaml

from pharma_eval.agent.prompts import knowledge_text
from pharma_semantic.shared.certified import CertifiedQuery, load_certified
from pharma_semantic.shared.knowledge_schema import REPO_KNOWLEDGE_DIR
from pharma_semantic.shared.manifest import load_manifest
from pharma_semantic.shared.metric_specs import (
    MetricFormat,
    SharedDimension,
    SharedMetricSpec,
    load_metric_specs,
)
from pharma_semantic.shared.tool_contract import TOOL_PAIRS

from ..pharma_data.conftest import data_dir  # noqa: F401

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts/questions/r5_calls.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("b2_r5_calls", _SCRIPT)
    if spec is None or spec.loader is None:
        raise ImportError(_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


r5 = _load()


class Values(Protocol):
    """The script's R5Values, which mypy cannot see in a loaded script."""

    manifest_hash: str
    filters: dict[str, dict[str, str | int | float]]
    certified: dict[str, dict[str, str]]


class Call(Protocol):
    id: str
    pair: str
    d_tool: str
    n_tool: str
    input: dict[str, Any]


QUARTER = "CONCAT(YEAR(d), 'Q', QUARTER(d))"


def _spec(name: str, status: str, dims: dict[str, str]) -> SharedMetricSpec:
    dimensions = tuple(SharedDimension(n, e, n) for n, e in dims.items())
    return SharedMetricSpec(
        name, "SELECT 1", dimensions, name, (), MetricFormat.COUNT, "COUNT(*)", status
    )


def _query(name: str, *inputs: str) -> CertifiedQuery:
    return CertifiedQuery(name, "", "SELECT 1", inputs, ())


SPECS = {
    "share": _spec("share", "ratified", {"brand": "brand_nm", "quarter": QUARTER}),
    "total": _spec("total", "ratified", {}),
    "draft": _spec("draft", "unratified", {"brand": "brand_nm"}),
}
CERTIFIED = [
    _query("shortest_bom_path", "material_id", "finished_good"),
    _query("trace_supply_exposure", "supplier_id", "material_id"),
]
P5_IN = {"supplier_id": "s1", "material_id": "m1"}
P6_IN = {"material_id": "m2", "finished_good": "f1"}
VALUES = r5.R5Values(
    manifest_hash="0" * 64,
    filters={"share": {"quarter": "2026Q1"}, "only": {"brand": "b1"}},
    certified={"P5": P5_IN, "P6": P6_IN},
)


@pytest.fixture(scope="session")
def values(data_dir: Path) -> Values:  # noqa: F811
    """The rule 1 values of the seed-42 data set [r5-inputs rule 1]."""
    picked: Values = r5.pick_values(data_dir)
    return picked


def test_the_calls_on_fixture_specs(tmp_path: Path) -> None:
    out = tmp_path / "r5.yaml"
    r5.write(r5.r5_calls(SPECS, CERTIFIED, VALUES), out)
    calls = yaml.safe_load(out.read_text())["calls"]
    got = [(c["pair"], c["n_tool"], c["d_tool"], c["input"]) for c in calls]
    p3 = ("P3", "query_metric", "uc_query_metric")
    where = {"column": "quarter", "op": "=", "value": "2026Q1"}
    assert got == [
        (*p3, {"metric": "share"}),
        (*p3, {"metric": "share", "dimensions": ["brand"]}),
        (*p3, {"metric": "share", "filters": [where]}),
        (*p3, {"metric": "total"}),
        ("P5", "trace_supply_exposure", "uc_trace_supply_exposure", P5_IN),
        ("P6", "shortest_bom_path", "uc_shortest_bom_path", P6_IN),
    ]
    assert len({c["id"] for c in calls}) == len(calls)
    for c in calls:
        schema = TOOL_PAIRS[c["pair"]].n.input_schema
        role = {"role": "SUPPLY_PLANNER"} if c["pair"] == "P3" else {}
        jsonschema.validate(c["input"] | role, schema)
    assert "genie_ask" not in out.read_text()


def test_a_raw_column_filter_is_the_fallback() -> None:
    raw = {"only": _spec("only", "ratified", {"brand": "brand_nm"})}
    [_, _, filtered] = r5.r5_calls(raw, CERTIFIED, VALUES)[:3]
    assert filtered.input["filters"] == [{"column": "brand", "op": "=", "value": "b1"}]


def test_the_values_are_of_the_pinned_seed42_data(
    values: Values,
    data_dir: Path,  # noqa: F811
) -> None:
    """seq E1: the rule's data has the manifest hash that K's reference index
    pins, and that index is in the knowledge text whose snapshot check_manifest
    checks live."""
    index = REPO_KNOWLEDGE_DIR / "reference" / "index.json"
    pinned = json.loads(index.read_text())["manifest_hash"]
    manifest = json.loads((data_dir / "manifest.json").read_text())
    assert values.manifest_hash == manifest["manifest_hash"] == pinned
    assert f"manifest_hash: {pinned}" in knowledge_text()


def test_the_six_month_filters_take_iso_dates(values: Values) -> None:
    """Rule 1: a DATE_TRUNC dimension's value is the first month as a date."""
    specs = load_metric_specs("2031-01-15")
    months = [
        v
        for m, cols in values.filters.items()
        for c, v in cols.items()
        if {d.name: d.expr for d in specs[m].dimensions}[c].startswith("DATE_TRUNC")
    ]
    assert len(months) == 6
    assert all(date.fromisoformat(str(v)).day == 1 for v in months)


def test_each_value_is_the_first_in_sort_order(
    values: Values,
    data_dir: Path,  # noqa: F811
) -> None:
    """Review SHOULD 1 [r5-inputs rule 1]: a P3 value is the MIN of its column
    over the metric's rows after its WHERE, and every P5 or P6 candidate sorted
    before the picked one returns no rows. No data value is pinned in git."""
    con = r5.seeded(data_dir)
    specs = load_metric_specs(load_manifest(data_dir / "manifest.json").as_of)
    for name, cols in values.filters.items():
        [(column, value)] = cols.items()
        spec = specs[name]
        expr = {d.name: d.expr for d in spec.dimensions}[column]
        where = f" WHERE {spec.filter}" if spec.filter else ""
        source = f"(\n{spec.source}\n) AS src{where}"
        [(low,)] = r5._rows(con, f"SELECT MIN({expr}) FROM {source}")  # noqa: S608 - spec text
        assert value == r5._value(low), name
    ids = "SELECT material_id FROM supply_demo.dbo.material WHERE material_typ"
    links = "SELECT supplier_id, material_id FROM supply_demo.dbo.supplier_material"
    fg = (f"{ids} {op} 'FG'" for op in ("<>", "="))
    mats, fgs = (sorted(con.execute(sql).fetchall()) for sql in fg)
    tries = {
        "P5": sorted(con.execute(links).fetchall()),
        "P6": [(m, f) for (m,) in mats for (f,) in fgs],
    }
    queries = {q.name: q for q in load_certified()}
    for pair, candidates in tries.items():
        query = queries[TOOL_PAIRS[pair].n_tool]
        picked = values.certified[pair]
        before = candidates[: candidates.index(tuple(picked[k] for k in query.inputs))]
        given = (dict(zip(query.inputs, c, strict=True)) for c in before)
        assert r5._rows(con, query.text, **picked), pair
        assert not any(r5._rows(con, query.text, **g) for g in given), pair


def test_a_second_run_writes_the_same_bytes(values: Values, tmp_path: Path) -> None:
    """seq M1: the script runs the rule again on its own fresh seed-42 data,
    never data/, and writes byte-identical values."""
    first, second = tmp_path / "a.yaml", tmp_path / "b.yaml"
    r5.write_values(values, first)
    assert r5.main(["values", str(second)]) == 0
    assert first.read_bytes() == second.read_bytes()


def test_a_call_without_its_value_raises() -> None:
    """A failed read raises: no empty value stands in [r5-inputs rule 1]."""
    other = {"other": _spec("other", "ratified", {"b": "b"})}
    with pytest.raises(KeyError):
        r5.r5_calls(other, CERTIFIED, VALUES)


def test_main_writes_the_real_calls(tmp_path: Path, values: Values) -> None:
    """Offline over the repository's specs: 3 P3 calls per ratified metric and one
    each for P5 and P6, with at least one filter on a dimension that is not a raw
    column [seq, revision 3.4 check; review N3]. Each value is the values file's,
    and no empty string or ``!=`` filter is left [r5-inputs rule 1]."""
    out, values_file = tmp_path / "r5.yaml", tmp_path / "r5-values.yaml"
    r5.write_values(values, values_file)
    assert r5.main(["calls", str(values_file), str(out)]) == 0
    calls = yaml.safe_load(out.read_text())["calls"]
    read = r5.read_values(values_file)
    for c in calls:
        if c["pair"] != "P3":
            assert c["input"] == read.certified[c["pair"]] != {}
        for f in c["input"].get("filters", []):
            assert f == {"column": f["column"], "op": "=", "value": f["value"]}
            assert f["value"] == read.filters[c["input"]["metric"]][f["column"]] != ""
    assert "''" not in out.read_text()
    assert "!=" not in out.read_text()
    pairs = [c["pair"] for c in calls]
    assert (pairs.count("P5"), pairs.count("P6")) == (1, 1)
    assert set(pairs) == {"P3", "P5", "P6"}
    specs = load_metric_specs("2031-01-15")
    ratified = [n for n, s in specs.items() if s.status == "ratified"]
    p3 = sorted(c["input"]["metric"] for c in calls if c["pair"] == "P3")
    assert ratified and p3 == sorted(ratified * 3)
    exprs = [
        {d.name: d.expr for d in specs[c["input"]["metric"]].dimensions}[f["column"]]
        for c in calls
        for f in c["input"].get("filters", [])
    ]
    assert exprs
    assert any(not r5.is_column(e) for e in exprs)
