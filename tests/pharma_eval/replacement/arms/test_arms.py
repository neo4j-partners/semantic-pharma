"""Check the public prompt and capabilities before calling a chat model."""

from dataclasses import replace
from datetime import date
from hashlib import sha256
from unittest.mock import Mock

import httpx
import pytest
from langchain.tools import BaseTool, ToolRuntime
from langchain_core.messages import ToolMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel, SecretStr

from pharma_eval.arms import compose_arm
from pharma_eval.graph import build_agent, invoke_candidate
from pharma_eval.prompts import FINAL_ANSWER, KNOWLEDGE_HEADER, user_message
from pharma_eval.tool_context import Arm, AttemptContext
from pharma_eval.tools.warehouse import TableCatalog
from pharma_eval.warehouse.principals import Principal, SnowflakeCredentials
from pharma_eval.warehouse.sql import QueryResult, SqlBackend
from pharma_semantic.shared.tool_contract import (
    ARM_D_FIXED_TOOL_SCHEMAS,
    BASE_TOOL_SCHEMAS,
    BASE_TOOLS,
    SNOWFLAKE_BASE_TOOL_SCHEMAS,
    TOOL_PAIRS,
    Platform,
)
from pharma_settings.roles import Role

ALICE = Principal(Role.FIELD_SALES, "private-user")
DATE = date(2025, 12, 31)
DBX = Platform.DATABRICKS
SF = Platform.SNOWFLAKE


def catalog(platform: Platform) -> TableCatalog:
    return TableCatalog.model_validate(
        {"tables": ({"name": "sales", "platform": platform, "columns": ()},)}
    )


def backend(platform: Platform, *, layer: bool = False) -> Mock:
    return Mock(spec=SqlBackend, platform=platform, layer_reader=layer)


def parameters(tool: BaseTool) -> dict[str, object]:
    """Compare the native call schema, excluding the tool's own name and help."""
    schema = tool.tool_call_schema
    if not isinstance(schema, dict):
        assert issubclass(schema, BaseModel)
        schema = schema.model_json_schema()
    return {k: v for k, v in schema.items() if k not in {"title", "description"}}


@pytest.mark.parametrize("platform", [DBX, SF])
def test_knowledge_extends_warehouse(
    monkeypatch: pytest.MonkeyPatch, platform: Platform
) -> None:
    monkeypatch.setenv("SNOWFLAKE_DATABASE", "SYNTHETIC")
    db = backend(platform)
    w, k = [
        compose_arm(
            code, backend=db, principal=ALICE, as_of=DATE, catalog=catalog(platform)
        )
        for code in ("W", "K")
    ]
    assert w.knowledge_digest is None
    assert w.tools_digest == k.tools_digest
    assert (
        tuple(t.name for t in w.tools) == tuple(t.name for t in k.tools) == BASE_TOOLS
    )
    schemas = SNOWFLAKE_BASE_TOOL_SCHEMAS if platform is SF else BASE_TOOL_SCHEMAS
    for tool in w.tools:
        assert parameters(tool) == schemas[tool.name].input_schema
        assert tool.description == schemas[tool.name].description
    assert k.system_prompt.endswith(FINAL_ANSWER)
    head, text = k.system_prompt.removesuffix(FINAL_ANSWER).split(KNOWLEDGE_HEADER)
    assert head + FINAL_ANSWER == w.system_prompt
    assert k.knowledge_digest == sha256(text.encode()).hexdigest()
    assert text.index("# policies.yaml") < text.index("# prior_decisions.json")
    for hidden in ("implementation_note", "auditor_flags", "graph_mapping", "${AS_OF}"):
        assert hidden not in text
    assert DATE.isoformat() in text
    if platform is SF:
        assert "Snowflake database synthetic" in head
        assert "pharma_demo." not in text
    else:
        assert "Databricks catalog pharma_demo" in head
    assert ALICE.name not in head
    assert user_message(ALICE.role, "How many?") == (
        "Requester role: FIELD_SALES\n\nQuestion: How many?"
    )
    db.execute.assert_not_called()


@pytest.mark.parametrize(
    "arm,platform",
    [("N", SF), ("G", SF), ("D", SF), ("S", DBX), ("W", Platform.FABRIC)],
)
def test_unsupported_arms_stop_early(arm: Arm, platform: Platform) -> None:
    db = backend(platform)
    with pytest.raises(ValueError, match="unsupported"):
        compose_arm(arm, backend=db, principal=ALICE, as_of=DATE)
    db.execute.assert_not_called()


def test_reject_layer_session_reuse() -> None:
    base = backend(SF)
    layer = backend(SF, layer=True)
    attempts: list[tuple[Arm, Mock, Mock | None]] = [
        ("S", base, base),
        ("S", base, None),
        ("S", base, backend(SF)),
        ("W", base, layer),
        ("K", layer, None),
    ]
    for arm, db, reader in attempts:
        with pytest.raises(ValueError, match="layer"):
            compose_arm(
                arm,
                backend=db,
                principal=ALICE,
                catalog=catalog(SF),
                as_of=DATE,
                layer_backend=reader,
            )


@pytest.mark.parametrize("arm", ["W", "K", "S"])
def test_snowflake_persona_mismatch(arm: Arm) -> None:
    identity = SnowflakeCredentials(
        user="TEST_USER", private_key_path="TEST_PATH", role="MARKET_ACCESS"
    )
    with pytest.raises(ValueError, match="persona"):
        compose_arm(
            arm,
            backend=backend(SF),
            layer_backend=backend(SF, layer=True) if arm == "S" else None,
            principal=replace(ALICE, snowflake=identity),
            catalog=catalog(SF),
            as_of=DATE,
        )


@pytest.mark.parametrize("arm", ["D", "N", "S"])
def test_semantic_tools(arm: Arm, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SNOWFLAKE_DATABASE", "SYNTHETIC")
    platform = SF if arm == "S" else DBX
    base = backend(platform)
    layer = backend(SF, layer=True) if arm == "S" else None
    result = compose_arm(
        arm,
        backend=base,
        principal=ALICE,
        catalog=catalog(platform),
        as_of=DATE,
        graph=Mock() if arm == "N" else None,
        layer_backend=layer,
    )
    assert len(result.tools_digest) == 64
    assert result.knowledge_digest is None
    assert tuple(t.name for t in result.tools[:3]) == BASE_TOOLS
    for tool, pair in zip(result.tools[3:], TOOL_PAIRS.values(), strict=True):
        prefix = "sf_" if arm == "S" else ""
        assert tool.name == (pair.d_tool if arm == "D" else prefix + pair.n_tool)
        assert parameters(tool) == pair.n.input_schema, tool.name
        assert f"- {tool.name}: {tool.description}" in result.system_prompt
    assert "genie_ask" not in result.system_prompt
    context = AttemptContext(
        "run", ALICE.role.value, (), platform.value, ALICE.name, "one", arm, "Q"
    )
    runtime: ToolRuntime[AttemptContext] = ToolRuntime(
        state={},
        context=context,
        config={},
        stream_writer=lambda _: None,
        tool_call_id="first",
        store=None,
    )
    sql = (
        "SELECT * FROM synthetic.vg.paid_rate_rows"
        if arm == "S"
        else "SELECT * FROM pharma_semantic.metrics.revenue"
    )
    if layer:
        layer.execute.return_value = QueryResult(["value"], [[1]], statement_id="sf1")
    read = result.tools[2].invoke({"runtime": runtime, "sql": sql})
    assert isinstance(read, ToolMessage)
    assert read.artifact["arm"] == arm
    base.execute.assert_not_called()
    if layer:
        layer.execute.assert_called_once()
        assert layer.execute.call_args.args[:2] == (sql, ALICE)
        assert read.status == "success"
    else:
        assert read.artifact["status"] == "blocked"


def test_genie_only() -> None:
    client = Mock()
    result = compose_arm(
        "G",
        backend=backend(DBX),
        principal=ALICE,
        as_of=DATE,
        genie_client=client,
        space_id="demo-space",
    )
    (genie,) = result.tools
    assert genie.name == "genie_ask"
    schema = ARM_D_FIXED_TOOL_SCHEMAS["genie_ask"]
    assert parameters(genie) == schema.input_schema
    assert genie.description == schema.description
    assert "The genie_ask tool reaches both catalogs" in result.system_prompt
    assert "Queries are read-only" not in result.system_prompt
    assert "run_sql" not in result.system_prompt
    assert not client.mock_calls


def test_no_unrequested_capabilities() -> None:
    db = backend(DBX)
    with pytest.raises(ValueError, match="no base catalog"):
        compose_arm(
            "G",
            backend=db,
            principal=ALICE,
            as_of=DATE,
            genie_client=Mock(),
            space_id="demo",
            catalog=catalog(DBX),
        )
    with pytest.raises(ValueError, match="no Genie"):
        compose_arm(
            "W",
            backend=db,
            principal=ALICE,
            as_of=DATE,
            genie_client=Mock(),
            catalog=catalog(DBX),
        )
    with pytest.raises(ValueError, match="requires a graph"):
        compose_arm(
            "D",
            backend=db,
            principal=ALICE,
            as_of=DATE,
            graph=Mock(),
            catalog=catalog(DBX),
        )
    with pytest.raises(ValueError, match="requires a graph"):
        compose_arm("N", backend=db, principal=ALICE, as_of=DATE, catalog=catalog(DBX))
    db.execute.assert_not_called()


@pytest.mark.parametrize(
    "source,target,warehouse,role,principal",
    [
        ("K", "W", DBX, "FIELD_SALES", ALICE.name),
        ("D", "G", DBX, "FIELD_SALES", ALICE.name),
        ("W", "W", SF, "FIELD_SALES", ALICE.name),
        ("W", "W", DBX, "COMP_ANALYST", ALICE.name),
        ("W", "W", DBX, "FIELD_SALES", "other-user"),
    ],
)
def test_wrong_identity_never_reaches_model(
    source: Arm, target: Arm, warehouse: Platform, role: str, principal: str
) -> None:
    db = backend(DBX)
    inputs = compose_arm(
        source, backend=db, principal=ALICE, catalog=catalog(DBX), as_of=DATE
    )
    context = AttemptContext(
        "run", role, (), warehouse.value, principal, "attempt", target, "Q"
    )
    context.validate()  # valid on its own, incompatible with the composed prompt
    sender = Mock(side_effect=AssertionError("model request before authorization"))
    with httpx.Client(transport=httpx.MockTransport(sender), trust_env=False) as http:
        model = ChatOpenAI(
            model="gpt-4o",
            api_key=SecretStr("synthetic"),
            base_url="https://synthetic.invalid/v1",
            http_client=http,
            max_retries=0,
        )
        agent = build_agent(
            model, inputs=inputs, checkpointer=InMemorySaver(), thread_limit=1
        )
        with pytest.raises(ValueError, match="composed arm identity"):
            invoke_candidate(agent, context=context, question="How many?")
    sender.assert_not_called()
    db.execute.assert_not_called()
