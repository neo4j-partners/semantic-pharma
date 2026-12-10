"""Arm N context lookup, ranking and tool registration."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import pytest

from pharma_semantic.neo4j.tools import NeoTools, context_policies
from pharma_semantic.shared.concept_match import ConceptTerms, match_concepts

from ..conftest import AS_OF, FakeGraph
from .conftest import (
    CONTEXT_KEYS,
    CONTEXT_POLICY_KEYS,
    DECISION_KEYS,
    OLD_SALES,
    POLICIES,
    concept,
    ok,
    term,
)


def test_get_context_shape_and_ranking() -> None:
    graph = FakeGraph(
        {
            "context_terms": [
                term("Supplier", tables=["SUPPLIER"]),
                term("Material"),
                term("Payer"),
            ],
            "context_concepts": lambda p: [
                concept(n, maps_to=[{"table": f"SUPPLY_DEMO.dbo.{n.upper()}"}])
                for n in p["names"]
            ],
            "context_products": [
                {
                    "id": "DP-SUP",
                    "name": "Supply Network",
                    "owner": "Supply",
                    "status": "certified",
                    "description": "d",
                    "realizes": ["Supplier"],
                    "tables": ["SUPPLY_DEMO.dbo.BOM"],
                    "reports": [],
                }
            ],
            "context_tables": lambda p: [
                {"table": t, "status": None, "columns": []} for t in p["tables"]
            ],
        }
    )
    out = NeoTools(graph, as_of=AS_OF).get_context(
        {"question": "Which suppliers feed this material?", "role": "SUPPLY_PLANNER"}
    )
    result = ok(out)
    assert set(result) == CONTEXT_KEYS
    # The shared matcher returns its concepts sorted by name.
    assert [c["name"] for c in result["concepts"]] == ["Material", "Supplier"]
    # Every metric comes back, ratified or not, so no status filter is passed.
    assert graph.called("context_concepts")[0] == {"names": ["Material", "Supplier"]}
    assert graph.called("context_tables")[0] == {
        "tables": [
            "SUPPLY_DEMO.dbo.BOM",
            "SUPPLY_DEMO.dbo.MATERIAL",
            "SUPPLY_DEMO.dbo.SUPPLIER",
        ],
        # Only a ratified table lists its columns' ratified metrics.
        "ratified": "ratified",
    }


def test_get_context_focus_is_a_list_of_strings() -> None:
    rows = {"context_terms": [term("Payer")]}
    graph = FakeGraph(rows)
    out = NeoTools(graph).get_context(
        {"question": "q", "role": "R", "focus": ["payer"]}
    )
    assert ok(out)["concepts"] == []
    assert graph.called("context_concepts")[0]["names"] == ["Payer"]
    for bad in ("payer", 3, ["payer", 3]):
        out = NeoTools(FakeGraph(rows)).get_context(
            {"question": "q", "role": "R", "focus": bad}
        )
        assert out.result is None
        assert out.error == "input 'focus' must be a list of strings"


def test_get_context_with_no_match_skips_detail_reads() -> None:
    graph = FakeGraph()
    out = NeoTools(graph).get_context({"question": "hello", "role": "R"})
    empty: dict[str, Any] = {"organization": {"teams": [], "roles": []}}
    assert ok(out) == {key: [] for key in CONTEXT_KEYS} | empty
    assert [n for n, _ in graph.calls] == [
        "context_terms",
        "context_platforms",
        "context_teams",
        "context_roles",
        "policy_rules",
    ]


def test_get_context_with_no_match_lists_policies_on_no_table() -> None:
    graph = FakeGraph({"policy_rules": POLICIES})
    result = ok(NeoTools(graph).get_context({"question": "hello", "role": "R"}))
    # POL-EXP-06 names no table, column or table status, so it always holds.
    gov, policy = result["policies"]
    assert gov["status_tables"] == POLICIES[2]["status_tables"]
    assert set(policy) == CONTEXT_POLICY_KEYS
    assert policy["policy"] == "POL-EXP-06"
    assert policy["tables"] == []
    assert policy["columns"] == []
    assert policy["applies_to_role"] is False
    assert result["concepts"] == result["tables"] == []
    assert result["knowledge_keys"] == ["policies:POL-EXP-06", "policies:POL-GOV-04"]


Q1 = (
    "What is Lacrivia's market share by payer channel over the last 13 weeks, "
    "and how is it trending?"
)
Q12 = (
    "If S-104's next RM-221 shipment ships two weeks late, when will DC-EAST run "
    "out of Lacrivia, when will supply recover there, and which customers get "
    "supply first under our allocation rules?"
)
Q14 = (
    "What did we conclude last time about exposure to supplier S-104, and has its "
    "next ship date changed since?"
)
DOMAIN_TERMS = [
    term("Account", synonyms=["customer", "health system", "IDN"]),
    term("Channel", synonyms=["line of business"]),
    term("DistributionCenter", synonyms=["DC"], id_prefixes=["DC"]),
    term("InventorySnapshot", synonyms=["inventory", "run out"]),
    term("Material", synonyms=["raw material"], id_prefixes=["RM", "FG", "CMP"]),
    term("MedicinalProduct", synonyms=["brand", "Lacrivia"]),
    term("Payer", synonyms=["PBM"]),
    term("Plant", id_prefixes=["PL"]),
    term("Prescriber", synonyms=["HCP"]),
    term("PurchaseOrder", synonyms=["PO", "ship date"]),
    term("Shipment"),
    term("Supplier", id_prefixes=["S"]),
    term(
        "TherapeuticMarket",
        synonyms=["market share", "market"],
        metrics=["trx_share_by_market"],
    ),
]


def _terms(rows: list[dict[str, Any]]) -> list[ConceptTerms]:
    return [
        ConceptTerms(r["concept"], *(tuple(r[k]) for k in list(r)[1:])) for r in rows
    ]


@pytest.mark.parametrize(
    ("question", "focus"),
    [(Q1, []), (Q12, []), ("which customers", []), ("hello there", []), ("q", ["PO"])],
)
def test_get_context_picks_concepts_with_the_shared_matcher(
    question: str, focus: list[str]
) -> None:
    """Rule 1: N's concepts are lane A's shared matcher's pick over the
    graph's context_terms rows, in the matcher's order."""
    graph = FakeGraph(
        {
            "context_terms": DOMAIN_TERMS,
            "context_concepts": lambda p: [concept(n) for n in p["names"]],
        }
    )
    args = {"question": question, "role": "R", "focus": focus}
    result = ok(NeoTools(graph).get_context(args))
    want = match_concepts(_terms(DOMAIN_TERMS), question, "R", focus)
    assert [c["name"] for c in result["concepts"]] == list(want)
    assert bool(want) == bool(graph.called("context_concepts"))
    assert question != Q12 or {"Material", "Supplier"} <= set(want)


PAT_ID_COLUMN = {
    "column": "pat_id",
    "metrics": [],
    "policies": [{"id": "POL-PHI-02", "effect": "mask"}],
}


def test_get_context_policies_name_the_roles_they_permit() -> None:
    graph = FakeGraph(
        {
            "context_terms": [term("Contract", tables=["rebate"])],
            "context_concepts": [concept("Contract")],
            "context_tables": [
                {"table": "pharma_demo.contracts.rebate", "status": "ratified"}
            ],
            "policy_rules": POLICIES,
        }
    )
    result = ok(NeoTools(graph).get_context({"question": "contract", "role": "R"}))
    policies = {p["policy"]: p for p in result["policies"]}
    assert policies["POL-ACC-05"]["permits"] == ["MARKET_ACCESS"]
    assert policies["POL-ACC-05"]["tables"] == ["pharma_demo.contracts.rebate"]
    assert policies["POL-EXP-06"]["permits"] == []


def test_context_policies_list_only_the_context_tables_columns() -> None:
    pathpt = {"table": "pharma_demo.raw_3p.pathpt_lvl", "column": "pat_id"}
    rebate = {"table": "pharma_demo.contracts.rebate", "column": "acct_id"}
    mask = {**POLICIES[1], "columns": [pathpt, rebate]}
    tables = [{"table": "pharma_demo.contracts.rebate", "status": "ratified"}]
    (policy,) = context_policies([mask], tables, "R")
    assert policy["tables"] == ["pharma_demo.contracts.rebate"]
    assert policy["columns"] == [rebate]


@pytest.mark.parametrize(
    ("policy", "tables", "listed"),
    [
        (POLICIES[2], [OLD_SALES], [([OLD_SALES["table"]], [OLD_SALES])]),
        (POLICIES[2], [], [([], [OLD_SALES])]),
        (POLICIES[3], [], []),
        (POLICIES[4], [], [([], [])]),
    ],
)
def test_context_policies_always_list_status_scoped_policies(
    policy: dict[str, Any], tables: list[dict[str, str]], listed: list[Any]
) -> None:
    out = context_policies([policy], tables, "R")
    assert [(p["tables"], p["status_tables"]) for p in out] == listed


def test_get_context_returns_policies_and_unratified_metrics() -> None:
    paid_rate_rep = {
        "name": "paid_rate_rep_v1",
        "description": "d",
        "expression": "e",
        "status": "unratified",
        "ratified_by": "Field Operations",
        "variant_of": ["paid_rate"],
        "reported_in": ["Rep Report"],
    }
    graph = FakeGraph(
        {
            "context_terms": [term("Patient", reports=["Rep Report"])],
            "context_concepts": [
                concept(
                    "Patient",
                    metrics=[paid_rate_rep],
                    maps_to=[{"table": "pharma_demo.raw_3p.pathpt_lvl"}],
                )
            ],
            "context_tables": [
                {
                    "table": "pharma_demo.raw_3p.pathpt_lvl",
                    "status": "ratified",
                    "columns": [PAT_ID_COLUMN],
                },
                {
                    "table": "pharma_demo.sandbox.old_sales",
                    "status": "deprecated",
                    "columns": [],
                },
            ],
            "policy_rules": POLICIES,
        }
    )
    result = ok(
        NeoTools(graph).get_context(
            {"question": "Rank reps by patient abandonment", "role": "FIELD_SALES"}
        )
    )
    # Revision 3.5, steps.md "Unratified description ruling" (NIT 2): the entry
    # keeps its knowledge description, with no expression or other spec.
    assert result["concepts"][0]["metrics"] == [
        {
            "name": "paid_rate_rep_v1",
            "description": "d",
            "status": "unratified",
            "ratified_by": "Field Operations",
            "variant_of": ["paid_rate"],
            "guidance": "Refuse to report it. Use paid_rate instead.",
            "key": "metrics:paid_rate_rep_v1",
        }
    ]
    tables = {t["table"]: t for t in result["tables"]}
    assert tables["pharma_demo.raw_3p.pathpt_lvl"]["columns"] == [PAT_ID_COLUMN]
    policies = {p["policy"]: p for p in result["policies"]}
    # POL-ACC-05 restricts no context table. POL-EXP-06 restricts no table.
    assert set(policies) == {"POL-DUA-01", "POL-PHI-02", "POL-GOV-04", "POL-EXP-06"}
    assert policies["POL-PHI-02"]["columns"] == [
        {"table": "pharma_demo.raw_3p.pathpt_lvl", "column": "pat_id"}
    ]
    assert policies["POL-DUA-01"]["columns"] == []
    assert policies["POL-EXP-06"]["tables"] == []
    assert policies["POL-DUA-01"]["name"] == "Patient-level data use"
    assert policies["POL-DUA-01"]["applies_to"] == ["COMP_ANALYST", "FIELD_SALES"]
    assert policies["POL-DUA-01"]["tables"] == ["pharma_demo.raw_3p.pathpt_lvl"]
    assert policies["POL-DUA-01"]["applies_to_role"] is True
    assert policies["POL-PHI-02"]["applies_to_role"] is False
    assert policies["POL-GOV-04"]["tables"] == ["pharma_demo.sandbox.old_sales"]


def test_get_context_gives_each_metric_its_semantic_model() -> None:
    share = {
        "name": "trx_share_by_market",
        "description": "d",
        "expression": "e",
        "status": "ratified",
        "ratified_by": "Brand Analytics",
        "variant_of": [],
        "reported_in": [],
        "model": "commercial",
        "instructions": "Market share divides by the brand's market definition.",
    }
    row = concept("Payer", metrics=[share])
    graph = FakeGraph({"context_terms": [term("Payer")], "context_concepts": [row]})
    result = ok(NeoTools(graph).get_context({"question": "payer", "role": "R"}))
    key = "metrics:trx_share_by_market"
    assert result["concepts"][0]["metrics"] == [{**share, "guidance": None, "key": key}]


PATH = {
    "name": "supplier_material",
    "description": "Suppliers to the materials they supply.",
    "transform": None,
    "steps": ["SUPPLY_DEMO.dbo.BOM.supplier_id"],
    "platforms": ["fabric"],
    "max_depth": 1,
}
WRITTEN_BY = "Prescription WRITTEN_BY Prescriber"
CALL_ON = "Call ON Prescriber"
RELATIONSHIPS = [WRITTEN_BY.split(), CALL_ON.split()]


@pytest.mark.parametrize(
    ("name", "join_paths", "relationships"),
    [
        ("Supplier", [PATH], []),
        ("Material", [PATH], []),
        ("Prescription", [], [WRITTEN_BY]),
        ("Prescriber", [], [CALL_ON, WRITTEN_BY]),
        ("Payer", [], []),
    ],
)
def test_get_context_concepts_carry_join_paths_and_relationships(
    name: str, join_paths: list[Any], relationships: list[str]
) -> None:
    """Each relationship at a concept's ends becomes one sorted string."""
    graph = FakeGraph(
        {
            "context_terms": [term(name)],
            "context_concepts": lambda p: [
                concept(
                    n,
                    join_paths=[PATH] if n in ("Supplier", "Material") else [],
                    relationships=[r for r in RELATIONSHIPS if n in r[::2]],
                )
                for n in p["names"]
            ],
        }
    )
    result = ok(NeoTools(graph).get_context({"question": name, "role": "R"}))
    (found,) = result["concepts"]
    keyed = [{**j, "key": f"join_paths:{j['name']}"} for j in join_paths]
    assert (found["join_paths"], found["relationships"]) == (keyed, relationships)


DECISION = {
    "id": "DEC-0001",
    "question": "Which customers are exposed if supplier S-104 misses its next "
    "ship date?",
    "answer": "Three accounts.",
    "role": "SUPPLY_PLANNER",
    "when": date(2026, 9, 1),
    "used": ["Account", "SUPPLY_DEMO.dbo.SUPPLIER", "Supplier"],
    "sql": [{"platform": "fabric", "sql": "SELECT 1"}],
}
OTHER_DECISION = {
    "id": "DEC-0002",
    "question": "Which payers reject the most claims?",
    "answer": "a",
    "role": "MARKET_ACCESS",
    "when": "2026-08-01",
    "used": ["Payer"],
    "sql": [],
}


def test_get_context_returns_related_prior_decisions() -> None:
    graph = FakeGraph(
        {
            "context_terms": DOMAIN_TERMS,
            "context_concepts": lambda p: [concept(n) for n in p["names"]],
            "context_decisions": [DECISION, OTHER_DECISION],
        }
    )
    result = ok(
        NeoTools(graph).get_context({"question": Q14, "role": "SUPPLY_PLANNER"})
    )
    (found,) = result["prior_decisions"]
    assert set(found) == DECISION_KEYS
    assert found["id"] == "DEC-0001"
    assert found["when"] == "2026-09-01"
    assert found["shared_artifacts"] == ["Supplier"]
    assert found["sql"] == DECISION["sql"]
    # No shared term and no shared artifact.
    result = ok(
        NeoTools(graph).get_context(
            {"question": "Which plants make the eye drops?", "role": "R"}
        )
    )
    assert result["prior_decisions"] == []


TABLE_TEXT_ROWS: list[dict[str, str | None]] = [
    {
        "table": "SUPPLY_DEMO.dbo.BOM",
        "description": "Curated: the current bill of materials.",
        "comment": "BOM table",
    },
    {
        "table": "SUPPLY_DEMO.dbo.SUPPLIER",
        "description": None,
        "comment": "Supplier master",
    },
]


def test_get_context_tables_prefer_description_over_comment() -> None:
    """R2 item 25: coalesce(t.description, t.comment), the rule arm D uses."""
    graph = FakeGraph(
        {
            "context_terms": [term("Supplier")],
            "context_concepts": [
                concept(
                    "Supplier",
                    maps_to=[
                        {"table": "SUPPLY_DEMO.dbo.BOM"},
                        {"table": "SUPPLY_DEMO.dbo.SUPPLIER"},
                    ],
                )
            ],
            "context_tables": [{**row, "status": None} for row in TABLE_TEXT_ROWS],
        }
    )
    out = NeoTools(graph).get_context({"question": "supplier", "role": "R"})
    tables = {t["table"]: t for t in ok(out)["tables"]}
    both = tables["SUPPLY_DEMO.dbo.BOM"]
    assert both["description"] == "Curated: the current bill of materials."
    only_comment = tables["SUPPLY_DEMO.dbo.SUPPLIER"]
    assert only_comment["description"] == "Supplier master"
    assert all("comment" not in t for t in tables.values())


def test_table_descriptions_prefer_description_over_comment() -> None:
    graph = FakeGraph({"table_descriptions": TABLE_TEXT_ROWS})
    assert NeoTools(graph).table_descriptions() == {
        "SUPPLY_DEMO.dbo.BOM": "Curated: the current bill of materials.",
        "SUPPLY_DEMO.dbo.SUPPLIER": "Supplier master",
    }


FHIR = {"standard": "FHIR", "name": "HL7 FHIR R5", "uri": "u", "term": "Organization"}
PLATFORMS = [
    {
        "name": "databricks",
        "description": "Names are pharma_demo.<schema>.<table>.",
        "physical_names": ["pharma_demo.core"],
    },
    {
        "name": "fabric",
        "description": "f",
        "physical_names": ["SUPPLY_DEMO.dbo", "supply_demo.dbo"],
    },
]
TEAMS = [{"name": "Supply Chain", "description": "Plans supply."}]
ROLES = [{"name": "SUPPLY_PLANNER", "team": "Supply Chain", "description": "Plans."}]
KEYED_GRAPH = {
    "context_terms": [term("Supplier")],
    "context_concepts": [
        concept(
            "Supplier",
            business_rules=[{"id": "BR-SUP-01", "name": "n", "text": "t"}],
            metrics=[
                {"name": "late_ship_rate", "status": "ratified", "variant_of": []}
            ],
            maps_to=[{"table": "SUPPLY_DEMO.dbo.BOM"}],
            join_paths=[PATH],
            relationships=[["Supplier", "SUPPLIES", "Material"]],
            aligned_with=[FHIR],
        )
    ],
    "context_products": [{"id": "DP-SUP", "name": "Supply", "tables": []}],
    "context_tables": [
        {"table": "SUPPLY_DEMO.dbo.BOM", "status": "ratified", "description": "c"}
        | {"status_listed": True},
        {"table": "SUPPLY_DEMO.dbo.OLD", "status": "deprecated", "description": None}
        | {"status_listed": True},
        {"table": "SUPPLY_DEMO.dbo.NEW", "status": "ratified", "description": None}
        | {"status_listed": False},
    ],
    "context_decisions": [DECISION],
    "context_certified": [{"name": "trace_supply_exposure"}],
    "context_platforms": PLATFORMS,
    "context_teams": TEAMS,
    "context_roles": ROLES,
}


def test_get_context_gives_each_item_its_knowledge_key() -> None:
    """Revision 3.3 "P1 knowledge keys" and the steps.md "P1 key list": each
    item carries its ``<field>:<key>``, and ``knowledge_keys`` lists them all."""
    question = {"question": "supplier S-104 ship date", "role": "SUPPLY_PLANNER"}
    result = ok(NeoTools(FakeGraph(KEYED_GRAPH)).get_context(question))
    (found,) = result["concepts"]
    assert found["key"] == "concepts:C-Supplier"
    assert found["aligned_with"] == [FHIR | {"key": "standards:HL7 FHIR R5"}]
    # steps.md "Lane C round 3 merged", NIT 2: a table with an entry in the
    # status knowledge carries its table_status key, whatever the status says.
    assert [t["keys"] for t in result["tables"]] == [
        ["table_descriptions:SUPPLY_DEMO.dbo.BOM", "table_status:SUPPLY_DEMO.dbo.BOM"],
        ["table_status:SUPPLY_DEMO.dbo.OLD"],
        [],
    ]
    assert result["knowledge_keys"] == [
        "business_rules:BR-SUP-01",
        "certified_queries:trace_supply_exposure",
        "concept_relationships:Supplier SUPPLIES Material",
        "concepts:C-Supplier",
        "data_products:DP-SUP",
        "join_paths:supplier_material",
        "metrics:late_ship_rate",
        "platforms:databricks",
        "platforms:fabric",
        "prior_decisions:DEC-0001",
        "roles:SUPPLY_PLANNER",
        "standards:HL7 FHIR R5",
        "table_descriptions:SUPPLY_DEMO.dbo.BOM",
        "table_status:SUPPLY_DEMO.dbo.BOM",
        "table_status:SUPPLY_DEMO.dbo.OLD",
        "teams:Supply Chain",
    ]


def test_status_listed_stays_internal() -> None:
    """neo-layer-5 rule 5 (neo-layer-4 recheck NIT 4): the graph's
    status_listed flag feeds the key and reaches no served table, listed or not."""
    question = {"question": "supplier S-104 ship date", "role": "SUPPLY_PLANNER"}
    result = ok(NeoTools(FakeGraph(KEYED_GRAPH)).get_context(question))
    assert len(result["tables"]) == 3
    assert "status_listed" not in json.dumps(result, default=str)


@pytest.mark.parametrize("question", ["supplier", "hello"])
def test_every_result_has_the_platforms_and_the_organization(
    question: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule 6 and revision 3: every P1 result lists each platform, with its
    physical names mapped through ResourceNames [seq S2], and every team and
    role, whether or not a concept matched."""
    monkeypatch.setenv("PHARMA_DBX_DATA_CATALOG", "bench_data")
    monkeypatch.setenv("PHARMA_DBX_FOREIGN_CATALOG", "bench_supply")
    monkeypatch.setenv("FABRIC_LAKEHOUSE_NAME", "BENCH_LAKE")
    args = {"question": question, "role": "R"}
    result = ok(NeoTools(FakeGraph(KEYED_GRAPH)).get_context(args))
    assert result["platforms"] == [
        {
            "name": "databricks",
            "description": "Names are bench_data.<schema>.<table>.",
            "physical_names": ["bench_data.core"],
            "key": "platforms:databricks",
        },
        {
            "name": "fabric",
            "description": "f",
            "physical_names": ["BENCH_LAKE.dbo", "bench_supply.dbo"],
            "key": "platforms:fabric",
        },
    ]
    assert result["organization"] == {
        "teams": [TEAMS[0] | {"key": "teams:Supply Chain"}],
        "roles": [ROLES[0] | {"key": "roles:SUPPLY_PLANNER"}],
    }
