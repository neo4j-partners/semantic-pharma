"""Exercise native S tools against the hand-written, unverified Snowflake rows."""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any
from unittest.mock import Mock

import pytest
from langchain.tools import BaseTool, ToolRuntime
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from snowflake.connector.errors import OperationalError, ProgrammingError

from pharma_eval.arms import compose_arm
from pharma_eval.tool_context import AttemptContext, PublicToolResult, ToolInfraError
from pharma_eval.tools.snowflake import snowflake_tools
from pharma_eval.tools.warehouse import TableCatalog
from pharma_eval.warehouse import sql as driver
from pharma_eval.warehouse.errors import InfraError
from pharma_eval.warehouse.principals import (
    Principal,
    SnowflakeCredentials,
    SnowflakeEndpoint,
)
from pharma_eval.warehouse.sql import (
    QueryResult,
    SqlExecutionError,
    SqlTimeoutError,
    positional,
)
from pharma_eval.warehouse.sql_guard import ReadOnlyViolationError, check_read_only
from pharma_eval.warehouse_names import (
    COMMITTED_DATABASE,
    USE_LAYER_READER,
    SnowflakeNames,
)
from pharma_semantic.shared.tool_contract import (
    ROW_LIMIT,
    TIMEOUT_S,
    TOOL_PAIRS,
    Platform,
)
from pharma_settings import REPO_DIR
from pharma_settings.resources import DEFAULT_NAMES
from pharma_settings.roles import Role

NAMES = SnowflakeNames(DEFAULT_NAMES, COMMITTED_DATABASE)
LAYER = f"{NAMES.database}.PHARMA_SEMANTIC"
USER = Principal(Role.FIELD_SALES, "private-persona")
CTX = AttemptContext(
    "r1",
    USER.role.value,
    ("analysis",),
    "snowflake",
    USER.name,
    "a1",
    arm="S",
    question_id="Q1",
)
FIXTURE = REPO_DIR / "tests/fixtures/snowflake/arm_s/results.json"
POLICY = {
    "tables": ["zz.b", "aa.a", "core.hcp", "core.hcp"],
    "role": "FIELD_SALES",
    "purpose": "targeting",
}
CASES: tuple[tuple[str, dict[str, Any], str, str], ...] = (
    (
        "sf_get_context",
        {"question": "paid rate", "role": "FIELD_SALES"},
        "context",
        "CONTEXT_STORE()",
    ),
    (
        "sf_describe_object",
        {"object": f"{LAYER}.PAID_RATE"},
        "exists",
        "INFORMATION_SCHEMA.SEMANTIC_VIEWS",
    ),
    (
        "sf_query_metric",
        {"metric": "paid_rate", "role": "FIELD_SALES", "dimensions": ["brand"]},
        "metric",
        "SEMANTIC_VIEW(",
    ),
    ("sf_join_path", {"from": "Claim", "to": "Product"}, "join_paths", "JOIN_PATHS()"),
    (
        "sf_trace_supply_exposure",
        {"supplier_id": "SUP-001"},
        "trace",
        "TRACE_SUPPLY_EXPOSURE(",
    ),
    (
        "sf_shortest_bom_path",
        {"material_id": "MAT-001", "finished_good": "FG-001"},
        "bom",
        "SHORTEST_BOM_PATH(",
    ),
    ("sf_get_reference", {"set_name": "channels"}, "reference", "GET_REFERENCE("),
    ("sf_check_policy", POLICY, "policy", "CHECK_POLICY("),
)
MARKER = "synthetic' :role ? %s"
RESULT_FIELDS = (
    "platforms organization concepts data_products tables prior_decisions "
    "certified_queries policies knowledge_keys",
    "object type comment warehouse_comment tags columns constraints definition "
    "parameters found truncated",
    "metric sql columns rows row_count truncated",
    "from to chained paths",
    "certified_query sql columns rows row_count truncated",
    "certified_query sql columns rows row_count truncated",
    "function columns rows row_count truncated",
    "decision role purpose purpose_categories tables_checked violations masking "
    "unknown_tables",
)


def rows(name: str) -> QueryResult:
    fixture = json.loads(FIXTURE.read_text("utf-8"))
    assert fixture["fixture_status"] == "UNTESTED"
    return QueryResult(**fixture["results"][name], statement_id="private-stmt")


@dataclass
class Reader:
    answer: QueryResult | Exception = field(default_factory=lambda: QueryResult([], []))
    platform: Platform = Platform.SNOWFLAKE
    layer_reader: bool = True
    calls: list[tuple[str, Principal, Mapping[str, object] | None]] = field(
        default_factory=list
    )

    def execute(
        self,
        sql: str,
        principal: Principal,
        max_rows: int,
        timeout_s: int,
        *,
        parameters: Mapping[str, object] | None = None,
    ) -> QueryResult:
        check_read_only(sql)
        assert (max_rows, timeout_s) == (ROW_LIMIT, TIMEOUT_S)
        self.calls.append((sql, principal, parameters))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def invoke(
    tool: BaseTool, args: dict[str, Any], context: AttemptContext = CTX
) -> ToolMessage:
    runtime: ToolRuntime[AttemptContext] = ToolRuntime(
        state={},
        context=context,
        config={},
        stream_writer=lambda _: None,
        tool_call_id="t1",
        store=None,
    )
    msg = tool.invoke({"runtime": runtime, **args})
    assert isinstance(msg, ToolMessage) and msg.tool_call_id == "t1"
    assert isinstance(msg.content, str)
    assert "private-" not in msg.content
    PublicToolResult.model_validate_json(msg.content)
    return msg


def run(index: int, reader: Reader, args: dict[str, Any] | None = None) -> ToolMessage:
    tools = snowflake_tools(reader, USER, names=NAMES)
    return invoke(tools[index], CASES[index][1] if args is None else args)


@pytest.mark.parametrize("index", range(8), ids=[c[0] for c in CASES])
def test_native_contract(index: int) -> None:
    name, args, fixture, fragment = CASES[index]
    reader = Reader(rows(fixture))
    tools = snowflake_tools(reader, USER, names=NAMES)
    assert isinstance(tools, tuple) and len(tools) == 8
    tool = tools[index]
    pair = TOOL_PAIRS[f"P{index + 1}"]
    assert tool.name == name == f"sf_{pair.n_tool}"
    assert tool.args_schema == pair.n.input_schema
    if index == 1:
        assert (
            "Snowflake object" in tool.description and "graph" not in tool.description
        )
    else:
        assert tool.description == pair.n.description
    msg = invoke(tool, args)
    assert msg.status == "success", msg.content
    [(sql, principal, params)] = reader.calls
    assert principal is USER and fragment in sql
    assert isinstance(msg.content, str)
    public = json.loads(msg.content)
    assert set(public) == {"result", "meta"}
    assert list(public["result"]) == RESULT_FIELDS[index].split()
    assert public["meta"] == {"truncated": False, "sql": [{"sql": sql}]}
    audit = msg.artifact
    assert audit["principal"] == USER.name and audit["attempt_id"] == CTX.attempt_id
    assert audit["tool_call_id"] == "t1" and audit["role"] == USER.role.value
    [statement] = audit["statements"]
    assert statement["sql"] == sql and statement["statement_id"] == "private-stmt"
    assert statement["submitted_sql"] == (positional(sql, params)[0] if params else sql)
    assert statement["rows_returned"] == len(rows(fixture).rows)
    assert statement["started_at"] and statement["status"] == "success"


@pytest.mark.parametrize("index", range(8))
def test_unexpected_arguments_do_not_dispatch(index: int) -> None:
    reader = Reader()
    msg = run(index, reader, CASES[index][1] | {"principal": "someone-else"})
    assert msg.status == "error" and not reader.calls


@pytest.mark.parametrize("index", [0, 2, 7])
def test_role_argument_cannot_select_credentials(index: int) -> None:
    reader = Reader(rows(CASES[index][2]))
    run(index, reader, CASES[index][1] | {"role": "COMMERCIAL_ANALYST"})
    assert [call[1] for call in reader.calls] == [USER]


@pytest.mark.parametrize(
    "index,args,values",
    [
        (
            2,
            {
                "metric": "paid_rate",
                "role": "FIELD_SALES",
                "filters": [{"column": "brand", "op": "=", "value": MARKER}],
            },
            [MARKER],
        ),
        (4, {"supplier_id": MARKER}, [MARKER, None]),
        (5, {"material_id": MARKER, "finished_good": MARKER}, [MARKER, MARKER]),
        (6, {"set_name": "channels", "key": MARKER}, ["channels", MARKER]),
        (
            7,
            {"tables": [MARKER], "role": MARKER, "purpose": MARKER},
            [json.dumps([MARKER]), MARKER, MARKER],
        ),
    ],
)
def test_bound_values_never_enter_statement_evidence(
    index: int, args: dict[str, Any], values: list[object]
) -> None:
    reader = Reader(rows(CASES[index][2]))
    msg = run(index, reader, args)
    [(sql, _, params)] = reader.calls
    assert params and positional(sql, params)[1] == values
    assert MARKER not in sql and MARKER not in json.dumps(msg.artifact)
    assert MARKER not in str(msg.content)


@pytest.mark.parametrize(
    "reader", [Reader(layer_reader=False), Reader(platform=Platform.DATABRICKS)]
)
def test_only_snowflake_reader(reader: Reader) -> None:
    with pytest.raises(ValueError):
        snowflake_tools(reader, USER, names=NAMES)
    assert not reader.calls


@pytest.mark.parametrize(
    "ctx",
    [
        replace(CTX, role="other"),
        replace(CTX, principal="other"),
        replace(CTX, warehouse="databricks"),
        replace(CTX, arm="W"),
        replace(CTX, arm="K"),
        replace(CTX, arm="N"),
        replace(CTX, purposes=("",)),
    ],
)
def test_invalid_context_cannot_dispatch(ctx: AttemptContext) -> None:
    reader = Reader()
    with pytest.raises(ValueError):
        invoke(snowflake_tools(reader, USER, names=NAMES)[6], CASES[6][1], ctx)
    assert not reader.calls


@pytest.mark.parametrize("error", [SqlExecutionError, SqlTimeoutError])
def test_failed_statement_keeps_only_safe_error_and_restricted_id(
    error: type[SqlExecutionError],
) -> None:
    reader = Reader(error("private-description", statement_id="private-failed"))
    msg = run(6, reader)
    assert msg.status == "error"
    [statement] = msg.artifact["statements"]
    assert (
        statement["status"] == "failed"
        and statement["statement_id"] == "private-failed"
    )
    assert "private-description" not in json.dumps(msg.artifact)


@pytest.mark.parametrize("statement_id", [None, "private-id"])
def test_infra_is_retryable_by_caller(statement_id: str | None) -> None:
    reader = Reader(InfraError("private-diagnostic", statement_id=statement_id))
    with pytest.raises(ToolInfraError) as raised:
        run(6, reader)
    evidence = raised.value.evidence
    assert len(reader.calls) == 1 and evidence["status"] == "failed"
    assert raised.value.__suppress_context__ and raised.value.__cause__ is None
    [statement] = evidence["statements"]
    assert statement["sql"] == reader.calls[0][0]
    assert statement["status"] == "failed" and statement["statement_id"] == statement_id
    assert statement["error"] == "InfraError"
    assert "private-diagnostic" not in json.dumps(evidence)
    assert "private-diagnostic" not in str(raised.value)


def test_tool_node_injects_context_and_call_id() -> None:
    reader = Reader(rows("join_paths"))
    bound = snowflake_tools(reader, USER, names=NAMES)
    graph = StateGraph(MessagesState, context_schema=AttemptContext)
    graph.add_node("tools", ToolNode(bound))
    graph.add_edge(START, "tools")
    name, args, _, _ = CASES[3]
    message = AIMessage(
        content="", tool_calls=[{"name": name, "id": "call-3", "args": args}]
    )
    result = graph.compile().invoke({"messages": [message]}, context=CTX)
    msg = result["messages"][-1]
    assert isinstance(msg, ToolMessage) and msg.status == "success"
    assert msg.tool_call_id == "call-3" and msg.artifact["principal"] == USER.name
    assert msg.artifact["question_id"] == CTX.question_id
    assert len(reader.calls) == 1


def result(index: int) -> dict[str, Any]:
    msg = run(index, Reader(rows(CASES[index][2])))
    assert isinstance(msg.content, str)
    payload = json.loads(msg.content)["result"]
    assert isinstance(payload, dict)
    return payload


def test_public_shapes_and_values() -> None:
    assert result(0)["organization"] == {"teams": [], "roles": []}
    assert result(1)["object"] == f"{LAYER}.PAID_RATE"
    metric = result(2)
    assert metric["columns"] == ["brand", "paid_rate"]
    assert metric["rows"] == [{"brand": "Cardiozan", "paid_rate": 0.5}]
    [path] = result(3)["paths"]
    assert path["steps"] == [
        "claim.ndc11 = product.ndc11",
        "product.brand = brand.name",
    ]
    trace = result(4)
    assert [r["example_path"] for r in trace["rows"]] == [["MAT-001", "FG-001"], None]
    assert "pharma_demo." not in trace["sql"]
    assert result(5)["certified_query"] == "shortest_bom_path"
    assert result(6)["rows"] == [
        {
            "set_name": "channels",
            "key_value": "RETAIL",
            "row_json": '{"channel":"RETAIL"}',
        }
    ]
    policy = result(7)
    assert policy["decision"] == "deny" and policy["tables_checked"] == ["core.hcp"]
    assert policy["unknown_tables"] == ["zz.b", "aa.a"]
    assert [v["policy"] for v in policy["violations"]] == ["POL-A"]
    assert [v["columns"] for v in policy["masking"]] == [["npi"]]


@pytest.mark.parametrize(
    "args",
    [
        {"metric": "paid_rate_rep_v1"},
        {"metric": "no_such_metric"},
        {"dimensions": ["no_such"]},
        {"filters": [{"column": "brand", "op": "unrecognized", "value": 42}]},
        {"filters": [{"column": "brand", "op": "=", "value": False}]},
        {"role": "unknown"},
    ],
)
def test_invalid_metric_is_blocked(args: dict[str, Any]) -> None:
    reader = Reader()
    msg = run(2, reader, CASES[2][1] | args)
    assert not reader.calls and msg.status == "error"
    assert msg.artifact["status"] == "blocked" and msg.artifact["statements"] == []


def test_unknown_object_does_not_dispatch() -> None:
    reader = Reader()
    msg = run(1, reader, {"object": "no.such.object"})
    assert not reader.calls and msg.status == "success"
    assert (
        isinstance(msg.content, str) and not json.loads(msg.content)["result"]["found"]
    )


@pytest.mark.parametrize("index", [0, 3, 7])
def test_truncated_lookup_fails_after_recorded_read(index: int) -> None:
    answer = replace(rows(CASES[index][2]), truncated=True)
    msg = run(index, Reader(answer))
    assert msg.status == "error" and msg.artifact["truncated"]
    assert msg.artifact["statements"][0]["status"] == "success"


def test_policy_errors_never_echo_bound_role_or_raw_diagnostic() -> None:
    answer = rows("policy_error")
    for diagnostic in ("unknown role private-role", "private-diagnostic"):
        answer.rows[0][answer.columns.index("TEXT")] = diagnostic
        msg = run(7, Reader(answer), POLICY | {"role": "private-role"})
        assert msg.status == "error" and msg.artifact["status"] == "failed"
        assert "private-role" not in json.dumps(msg.artifact)
    msg = run(7, Reader(QueryResult(["SECRET"], [["private-diagnostic"]])))
    assert msg.status == "error"


ENDPOINT = SnowflakeEndpoint("demo", "demo", NAMES.database)


def persona(role: Role) -> Principal:
    return Principal(
        role,
        f"private-{role.value}",
        snowflake=SnowflakeCredentials(
            user="TEST_USER", private_key_path="TEST_PATH", role=role.value
        ),
    )


def connection() -> Mock:
    conn = Mock()
    cursor = conn.cursor.return_value
    cursor.description = [("TOTAL",)]
    cursor.fetchmany.return_value = [(42,)]
    cursor.sfqid = "private-stmt"
    return conn


@pytest.mark.parametrize("role", list(Role))
def test_composed_s_uses_its_own_pool_for_samples_sql_and_semantics(
    monkeypatch: pytest.MonkeyPatch, role: Role
) -> None:
    principal = persona(role)
    ctx = replace(CTX, role=role.value, principal=principal.name)
    ordinary, reader = connection(), connection()
    connect = Mock(side_effect=[ordinary, reader])
    monkeypatch.setattr(driver, "snowflake_connect", connect)
    monkeypatch.setenv("SNOWFLAKE_DATABASE", NAMES.database)
    catalog = TableCatalog.load(
        REPO_DIR / "eval/config/tables.snowflake.json",
        {"SNOWFLAKE_DATABASE": NAMES.database},
    )
    base = driver.snowflake_backend(ENDPOINT)
    layer = driver.snowflake_backend(ENDPOINT, layer_reader=True)
    assert not base.layer_reader and layer.layer_reader
    day = date(2025, 1, 1)
    arms = compose_arm(
        "S",
        backend=base,
        layer_backend=layer,
        principal=principal,
        catalog=catalog,
        as_of=day,
    )
    listing, describe, run_sql, *semantic = arms.tools
    assert invoke(listing, {}, ctx).artifact["statements"] == []
    assert invoke(run_sql, {"sql": "DELETE FROM x"}, ctx).status == "error"
    connect.assert_not_called()
    for arm in ("W", "K"):
        normal = compose_arm(
            arm, backend=base, principal=principal, catalog=catalog, as_of=day
        )
        assert (
            invoke(normal.tools[2], {"sql": "SELECT 42"}, replace(ctx, arm=arm)).status
            == "success"
        )
    invoke(describe, {"table": catalog.tables[0].name}, ctx)
    invoke(run_sql, {"sql": "SELECT * FROM PHARMA_SEMANTIC.PAID_RATE_ROWS"}, ctx)
    invoke(semantic[6], CASES[6][1], ctx)
    assert [c.args for c in connect.call_args_list] == [
        (principal.snowflake, ENDPOINT, TIMEOUT_S)
    ] * 2
    assert [c.args[0] for c in ordinary.cursor.return_value.execute.call_args_list] == [
        "SELECT 42",
        "SELECT 42",
    ]
    enable, sample, query, reference = reader.cursor.return_value.execute.call_args_list
    assert enable.args == (USE_LAYER_READER,)
    assert catalog.tables[0].name in sample.args[0] and "LIMIT 3" in sample.args[0]
    assert query.args == ("SELECT * FROM PHARMA_SEMANTIC.PAID_RATE_ROWS",)
    assert "GET_REFERENCE(?, ?)" in reference.args[0] and reference.args[1] == [
        "channels",
        None,
    ]
    for pool in (base, layer):
        pool.close()
    for session in (ordinary, reader):
        session.close.assert_called_once()


@pytest.mark.parametrize(
    "driver_id,cursor_id,expected",
    [
        ("private-driver", "private-cursor", "private-driver"),
        (None, "private-cursor", "private-cursor"),
        (None, None, None),
    ],
)
def test_driver_fault_drops_reader_and_next_attempt_reenables_role(
    monkeypatch: pytest.MonkeyPatch,
    driver_id: str | None,
    cursor_id: str | None,
    expected: str | None,
) -> None:
    first, second = connection(), connection()
    cursor = first.cursor.return_value
    cursor.sfqid = cursor_id
    cursor.execute.side_effect = [
        None,
        OperationalError("private-failure", sfqid=driver_id),
    ]
    connect = Mock(side_effect=[first, second])
    monkeypatch.setattr(driver, "snowflake_connect", connect)
    principal = persona(USER.role)
    ctx = replace(CTX, principal=principal.name)
    reader = driver.snowflake_backend(ENDPOINT, layer_reader=True)
    lookup = snowflake_tools(reader, principal, names=NAMES)[6]
    with pytest.raises(ToolInfraError) as raised:
        invoke(lookup, CASES[6][1], ctx)
    assert raised.value.evidence["statements"][0]["statement_id"] == expected
    assert "private-failure" not in json.dumps(raised.value.evidence)
    first.close.assert_called_once()
    connect.assert_called_once()
    msg = invoke(lookup, CASES[6][1], replace(ctx, attempt_id="a2"))
    assert msg.artifact["attempt_id"] == "a2" and msg.status == "success"
    for conn in (first, second):
        enable, call = conn.cursor.return_value.execute.call_args_list
        assert enable.args == (USE_LAYER_READER,) and "GET_REFERENCE" in call.args[0]
    reader.close()


def test_reader_setup_failure_closes_session_without_query(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = connection()
    cursor = conn.cursor.return_value
    cursor.execute.side_effect = ProgrammingError("private-denial")
    monkeypatch.setattr(driver, "snowflake_connect", Mock(return_value=conn))
    principal = persona(USER.role)
    reader = driver.snowflake_backend(ENDPOINT, layer_reader=True)
    with pytest.raises(ToolInfraError):
        invoke(
            snowflake_tools(reader, principal, names=NAMES)[6],
            CASES[6][1],
            replace(CTX, principal=principal.name),
        )
    cursor.execute.assert_called_once_with(USE_LAYER_READER)
    conn.close.assert_called_once()


def test_wrong_primary_role_and_changed_reader_fail_before_access() -> None:
    reader = Reader()
    wrong_role = replace(persona(Role.SUPPLY_PLANNER), role=USER.role)
    with pytest.raises(ValueError, match="persona"):
        snowflake_tools(reader, wrong_role, names=NAMES)
    lookup = snowflake_tools(reader, USER, names=NAMES)[6]
    reader.layer_reader = False
    with pytest.raises(ValueError, match="reader"):
        invoke(lookup, CASES[6][1])
    assert not reader.calls


def test_read_only_rejection_preserves_unsubmitted_template(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Simulate a guard refusal of a future generated template.
    guard = Mock(side_effect=ReadOnlyViolationError("private-diagnostic"))
    monkeypatch.setattr("pharma_eval.tools.snowflake.check_read_only", guard)
    reader = Reader()
    msg = run(6, reader)
    guard.assert_called_once()
    assert not reader.calls and msg.artifact["status"] == "blocked"
    [stamp] = msg.artifact["statements"]
    assert stamp["status"] == "blocked" and stamp["sql"] == guard.call_args.args[0]
    assert stamp["statement_id"] is None and "submitted_sql" not in stamp


def test_repeated_templates_preserve_separate_ids_and_missing_id() -> None:
    reader = Reader()
    lookup = snowflake_tools(reader, USER, names=NAMES)[6]
    stamps = []
    for sid in ("private-a", None, "private-b"):
        reader.answer = replace(rows("reference"), statement_id=sid)
        msg = invoke(lookup, CASES[6][1])
        stamps.extend(msg.artifact["statements"])
    assert [s["statement_id"] for s in stamps] == ["private-a", None, "private-b"]
    assert len({s["sql"] for s in stamps}) == 1 and len(reader.calls) == 3


@pytest.mark.parametrize(
    "index,field_name",
    [
        (0, "focus"),
        (2, "dimensions"),
        (2, "filters"),
        (4, "material_id"),
        (6, "key"),
    ],
)
def test_optional_input_permits_omission_but_not_null(
    index: int, field_name: str
) -> None:
    _, args, fixture, _ = CASES[index]
    reader = Reader(rows(fixture))
    omitted = {k: v for k, v in args.items() if k != field_name}
    tool = snowflake_tools(reader, USER, names=NAMES)[index]
    rejected = invoke(tool, omitted | {field_name: None})
    assert rejected.status == "error" and rejected.artifact["status"] == "blocked"
    assert rejected.artifact["statements"] == [] and not reader.calls
    assert isinstance(rejected.content, str)
    assert json.loads(rejected.content)["error"] == "Invalid tool arguments."
    assert invoke(tool, omitted).status == "success" and len(reader.calls) == 1


def test_reference_set_enum_is_checked_before_dispatch() -> None:
    reader = Reader()
    msg = run(6, reader, {"set_name": "no_such_set"})
    assert msg.status == "error" and not reader.calls
    assert isinstance(msg.content, str)
    assert json.loads(msg.content)["error"] == "Invalid tool arguments."
