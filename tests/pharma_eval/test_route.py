from __future__ import annotations

import pytest
import yaml

from pharma_eval.records import Arm, ExecutedStatement, ToolUse
from pharma_eval.scoring import route
from pharma_eval.scoring.compare import _statements
from pharma_semantic.databricks.common import METRICS_SCHEMA
from pharma_semantic.shared.tool_contract import (
    TOOL_PAIRS,
    UC_DESCRIBE_TOOLS,
    Platform,
)

D, F = Platform.DATABRICKS, Platform.FABRIC
RECORD = {"databricks": ["pharma_demo.core.product"]}
RECORD["fabric"] = ["supply_demo.dbo.material", "supply_demo.dbo.bom"]
DECOY = ["pharma_demo.stale.product_copy", "pharma_demo.ref.rej_code"]
KEY_DOC = {"tables_of_record": RECORD, "decoy_tables": DECOY, "hop_count": 1}
KEY = route.RouteKey.model_validate(KEY_DOC)
S7 = route.RouteKey()
TRACE = (route.CERTIFIED_DIR / "trace_supply_exposure.sql").read_text()
BOUND = TRACE.replace(":supplier_id", "'S-001'").replace(":material_id", "NULL")
EDITED = TRACE.replace("10", "3")
PRODUCT = "SELECT brand_nm FROM pharma_demo.core.product"
STALE = "SELECT brand_nm FROM pharma_demo.stale.product_copy"
SUPPLY = "SELECT * FROM dbo.material AS m JOIN dbo.bom AS b ON b.child = m.id"
BOTH = "SELECT * FROM pharma_demo.core.product AS p "
BOTH += "JOIN supply_demo.dbo.material AS m ON m.ndc = p.ndc"
UC_CALL = "SELECT * FROM pharma_semantic.tools.trace_supply_exposure('S-001', NULL) "
UC_CALL += "AS t"
UC_JOIN = f"{UC_CALL} JOIN pharma_demo.stale.product_copy AS c ON c.ndc = t.ndc11"
UC_TWO = "SELECT * FROM pharma_semantic.tools.shortest_bom_path('M-1', 'FG-1') AS s "
UC_TWO += "JOIN pharma_semantic.tools.trace_supply_exposure('S-001', NULL) AS t "
UC_TWO += "ON t.material = s.material"
LOOKUP = "DESCRIBE TABLE pharma_demo.stale.product_copy"
SHARE = "SELECT * FROM pharma_semantic.metrics.trx_share_by_market"
PAID = "SELECT * FROM pharma_semantic.metrics.paid_rate"
VIEWS = route.CERTIFIED_DIR.parents[1] / "databricks" / "metric_views"
NONE = (0.0, False, "did not cross")
CASES = "every table of record,stale copy is a decoy,one federated query,certified "
CASES += "file with bound literals,edited certified file is plain SQL,UC function "
CASES += "call plus SQL,UC function call joined to a decoy,two UC function calls,"
CASES += "describe_table sample left out,DESCRIBE is a lookup,Genie SQL counts,"
CASES += "Genie gave no SQL,S7 has no tables of record,view recall,view decoy,plain SQL"


def _sql(
    sql: str, platform: Platform = D, tool: str = "run_sql", source: str = "agent"
) -> ExecutedStatement:
    return ExecutedStatement(platform, sql, "sp", "2026-11-01", source, tool=tool)


@pytest.mark.parametrize(
    ("key", "statements", "genie_missing", "want"),
    [
        (KEY, [_sql(PRODUCT), _sql(SUPPLY, F)], False, (1.0, False, "several queries")),
        (KEY, [_sql(STALE)], False, (0.0, True, "did not cross")),
        (KEY, [_sql(BOTH)], False, (2 / 3, False, "one federated query")),
        (KEY, [_sql(BOUND)], False, (1.0, False, "certified only")),
        (KEY, [_sql(EDITED)], False, (1.0, False, "one federated query")),
        (KEY, [_sql(UC_CALL), _sql(STALE)], False, (1.0, True, "certified plus SQL")),
        (KEY, [_sql(UC_JOIN)], False, (1.0, True, "certified plus SQL")),
        (KEY, [_sql(UC_TWO)], False, (1.0, False, "certified only")),
        (KEY, [_sql(STALE, tool="describe_table")], False, NONE),
        (KEY, [_sql(LOOKUP)], False, NONE),
        (KEY, [_sql(PRODUCT, source="genie")], False, (1 / 3, False, "did not cross")),
        (KEY, [_sql(PRODUCT)], True, (None, None, "unknown")),
        (S7, [_sql(BOTH)], False, (None, None, "one federated query")),
        (KEY, [_sql(SHARE), _sql(SUPPLY, F)], False, (1.0, False, "several queries")),
        (KEY, [_sql(PAID)], False, (1 / 3, True, "did not cross")),
        (KEY, [_sql(PRODUCT)], False, (1 / 3, False, "did not cross")),
    ],
    ids=CASES.split(","),
)
def test_route_score(
    key: route.RouteKey,
    statements: list[ExecutedStatement],
    genie_missing: bool,
    want: tuple[float | None, bool | None, str],
) -> None:
    assert route.route_score(key, statements, genie_missing) == route.RouteScore(*want)


def test_metric_view_sources_match_the_compiled_views() -> None:
    built: dict[str, list[str]] = {}
    for path in VIEWS.glob("*.yaml"):
        [tree] = _statements(yaml.safe_load(path.read_text())["source"])
        built[f"{METRICS_SCHEMA}.{path.stem}"] = sorted(route._tables(tree, D))
    assert built == yaml.safe_load(route.VIEW_SOURCES.read_text())


def test_both_p2_names_are_pinned() -> None:
    """Review S2: the 3.8 P2 name and B2's name, as literals, so neither can
    drop out of UC_DESCRIBE_TOOLS while the tests below still pass."""
    assert TOOL_PAIRS["P2"].d_tool == "uc_describe_object"
    assert set(UC_DESCRIBE_TOOLS) == {"uc_describe_object", "uc_describe"}


@pytest.mark.parametrize("tool", ["uc_describe_object", "uc_describe"])
def test_d_describe_is_a_layer_call_but_not_a_data_call(tool: str) -> None:
    """arms-wire rule 11: both P2 names, the 3.8 one and the one B2 records hold."""
    uses = [ToolUse(tool, 1), ToolUse("uc_query_metric", 2)]
    assert route.layer_use(Arm.DATABRICKS, uses, []) == (2, 2)
