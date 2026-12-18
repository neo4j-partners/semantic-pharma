"""Arm N policy evaluation, inputs and graph error handling."""

from __future__ import annotations

from typing import Any

import pytest
from neo4j.exceptions import ClientError

from pharma_semantic.neo4j.tools import (
    NeoTools,
    evaluate_policies,
    normalize_table_name,
    purpose_categories,
)

from ..conftest import AS_OF, FakeGraph
from .conftest import (
    MASK_KEYS,
    POLICIES,
    POLICY_KEYS,
    ROLES,
    VIOLATION_KEYS,
    ok,
)

CHECKED = {
    "pharma_demo.raw_3p.pathpt_lvl": None,
    "pharma_demo.sandbox.old_sales": "deprecated",
    "pharma_demo.contracts.rebate": None,
}


def test_policy_effects() -> None:
    violations, masking = evaluate_policies(
        POLICIES, CHECKED, "COMP_ANALYST", ["compensation", "export"]
    )
    assert [(v["policy"], v["table"]) for v in violations] == [
        ("POL-DUA-01", "pharma_demo.raw_3p.pathpt_lvl"),
        ("POL-GOV-04", "pharma_demo.sandbox.old_sales"),
        ("POL-ACC-05", "pharma_demo.contracts.rebate"),
        ("POL-EXP-06", None),
    ]
    assert all(set(v) == VIOLATION_KEYS for v in violations)
    assert masking == [
        {
            "policy": "POL-PHI-02",
            "table": "pharma_demo.raw_3p.pathpt_lvl",
            "columns": ["pat_id"],
            "text": "Mask patient ids.",
        }
    ]
    assert all(set(m) == MASK_KEYS for m in masking)


def test_policy_respects_role_and_permits() -> None:
    violations, masking = evaluate_policies(POLICIES, CHECKED, "MARKET_ACCESS", [])
    assert [v["policy"] for v in violations] == ["POL-GOV-04"]
    assert [m["policy"] for m in masking] == ["POL-PHI-02"]
    violations, masking = evaluate_policies(
        POLICIES, CHECKED, "SUPPLY_PLANNER", ["export"]
    )
    assert violations == []
    assert masking == []


def test_purpose_categories() -> None:
    assert purpose_categories(
        "rank reps by patient starts for the incentive payout"
    ) == [
        "compensation",
        "rep_ranking",
    ]
    assert purpose_categories("rank payers by volume") == []
    assert purpose_categories("rank territories by NRx") == ["rep_ranking"]
    assert purpose_categories("coach territory performance") == ["rep_performance"]
    assert purpose_categories("export the claims to a file") == ["export"]


def test_check_policy_shape() -> None:
    graph = FakeGraph(
        {
            "policy_tables": [
                {
                    "position": 0,
                    "requested": "raw_3p.pathpt_lvl",
                    "table": "pharma_demo.raw_3p.pathpt_lvl",
                    "status": None,
                },
                {"position": 1, "requested": "nope", "table": None, "status": None},
            ],
            "policy_rules": POLICIES,
            "policy_roles": ROLES,
        }
    )
    result = ok(NeoTools(graph).check_policy(
        {
            "tables": ["raw_3p.pathpt_lvl", "nope"],
            "role": "COMP_ANALYST",
            "purpose": "incentive payout",
        }
    ))  # fmt: skip
    assert set(result) == POLICY_KEYS
    assert result["decision"] == "deny"
    assert result["tables_checked"] == ["pharma_demo.raw_3p.pathpt_lvl"]
    assert result["unknown_tables"] == ["nope"]
    assert result["purpose_categories"] == ["compensation"]
    assert graph.called("policy_tables")[0] == {"names": ["raw_3p.pathpt_lvl", "nope"]}


def test_normalize_table_name() -> None:
    assert normalize_table_name(" `raw_3p`.`pathpt_lvl` ") == "raw_3p.pathpt_lvl"
    assert normalize_table_name('"SUPPLY_DEMO"."dbo"."BOM"') == "supply_demo.dbo.bom"
    assert normalize_table_name("[dbo].[SUPPLIER]") == "dbo.supplier"
    assert normalize_table_name("raw_3p . pathpt_lvl") == "raw_3p.pathpt_lvl"
    assert normalize_table_name("raw_3p\t.\r\npathpt_lvl\n") == "raw_3p.pathpt_lvl"


def test_normalize_table_name_trims_only_the_input_whitespace() -> None:
    """The SQL arms trim only these characters, so other spaces stay in the name."""
    for space in ("\u00a0", "\u2003", "\u3000", "\x0b", "\x0c"):
        name = f"{space}raw_3p.pathpt_lvl{space}"
        assert normalize_table_name(name) == name


def test_check_policy_normalizes_names_and_reports_unknown() -> None:
    def resolve(params: dict[str, Any]) -> list[dict[str, Any]]:
        known = {"raw_3p.pathpt_lvl": "pharma_demo.raw_3p.pathpt_lvl"}
        return [
            {"position": i, "requested": n, "table": known.get(n), "status": None}
            for i, n in enumerate(params["names"])
        ]

    graph = FakeGraph(
        {"policy_tables": resolve, "policy_rules": POLICIES, "policy_roles": ROLES}
    )
    result = ok(NeoTools(graph).check_policy(
        {
            "tables": [" `RAW_3P`.`pathpt_lvl` ", "[dbo].[NOPE]"],
            "role": "market_access",
            "purpose": "plan access strategy",
        }
    ))  # fmt: skip
    assert graph.called("policy_tables")[0] == {
        "names": ["raw_3p.pathpt_lvl", "dbo.nope"]
    }
    assert result["tables_checked"] == ["pharma_demo.raw_3p.pathpt_lvl"]
    assert result["unknown_tables"] == ["[dbo].[NOPE]"]
    assert result["role"] == "MARKET_ACCESS"
    # No violation, but a table the check could not resolve is not an allow.
    assert result["decision"] == "unknown"


def test_check_policy_unknown_role_is_an_error() -> None:
    graph = FakeGraph({"policy_rules": POLICIES, "policy_roles": ROLES})
    out = NeoTools(graph).check_policy({"tables": [], "role": "CEO", "purpose": "p"})
    assert out.result is None
    assert out.error == (
        "unknown role CEO; known roles: COMMERCIAL_ANALYST, COMP_ANALYST, "
        "MARKET_ACCESS, SUPPLY_PLANNER"
    )


def test_check_policy_allow_and_bad_input() -> None:
    graph = FakeGraph({"policy_rules": POLICIES, "policy_roles": ROLES})
    result = ok(NeoTools(graph).check_policy(
        {"tables": [], "role": "SUPPLY_PLANNER", "purpose": "plan supply"}
    ))  # fmt: skip
    assert result["decision"] == "allow"
    assert graph.called("policy_tables") == []
    out = NeoTools(graph).check_policy({"tables": "x", "role": "R", "purpose": "p"})
    assert out.error == "input 'tables' must be a list of strings"


def test_graph_errors_become_tool_errors() -> None:
    def fail(_: dict[str, Any]) -> list[dict[str, Any]]:
        raise ClientError("boom")

    graph = FakeGraph({"reference_imported": fail})
    out = NeoTools(graph).get_reference({"set_name": "lead_times"})
    assert out.result is None
    assert out.error is not None
    assert "boom" in out.error
    assert out.meta.latency_s is not None


def test_read_timeout_becomes_a_tool_error() -> None:
    def timed_out(_: dict[str, Any]) -> list[dict[str, Any]]:
        raise ClientError(
            "The transaction has been terminated. Retry your operation in a new "
            "transaction, and you should see a successful result. The transaction "
            "has not completed within the timeout specified at its start by the "
            "client."
        )

    out = NeoTools(FakeGraph({"context_terms": timed_out})).get_context(
        {"question": "q", "role": "R"}
    )
    assert out.result is None
    assert out.error is not None and "timeout" in out.error
    assert "error" in out.to_dict()


@pytest.mark.parametrize("tool", ["get_context", "get_reference", "check_policy"])
def test_non_object_input_is_an_error(tool: str) -> None:
    handler = NeoTools(FakeGraph(), as_of=AS_OF).registry()[tool]
    out = handler(["not", "an", "object"])  # type: ignore[arg-type]
    assert out.error == "tool input must be a JSON object"
