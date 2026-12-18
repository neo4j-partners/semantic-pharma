"""pharma-sf preflight [snowflake.md steps 5.1 and 5.2].

It signs in to Snowflake as each role and as the auditor, and checks
CURRENT_ROLE(). It compares each table's row count with data/manifest.json. It
checks the mask and the row filter of the secure views from step 9.0a by
behaviour, with SELECT only, and that each role is refused the two tables behind
them. No role reads policy or view metadata. It compares
eval/config/tables.snowflake.json with the live INFORMATION_SCHEMA.COLUMNS. It
compares each table's sums, date ranges and distinct counts with the
fingerprints.json beside the manifest [step 9.0]. Every problem is collected, and
any problem is a ConfigError, so both commands exit 2.

With --plan-dir it also checks the deployed semantic layer [step 9.1]. Only arm S
may read the layer. So each role's plain session has no secondary roles and is
refused on one semantic view and one function. Each role's arm S session keeps
the role as CURRENT_ROLE(), lists the semantic views the plan grants, reads one
of them and calls every function the plan creates. Without --plan-dir the layer
is not read, so the preflight works before any deploy. The views and reference
tables the layer reader is not granted are reached only through those functions,
and PAID_RATE_REP_V1 is not checked at all.
"""

from __future__ import annotations

import argparse
import contextlib
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from pydantic import BaseModel, ValidationError
from snowflake.connector import errors as sf

from pharma_eval.fingerprints import (
    FILE_NAME,
    FingerprintError,
    TableFigures,
    differences,
    figures_sql,
    load_figures,
    read_manifest,
)
from pharma_eval.sf.plan import (
    BASE_SCHEMA,
    GOVERNED_VIEWS,
    LAYER_SCHEMA,
    PLAN_FILE,
    read_plan,
)
from pharma_eval.snowflake_catalog import SNOWFLAKE_CATALOG, Catalog
from pharma_eval.warehouse import sql as sql_backends
from pharma_eval.warehouse.config import ConfigError
from pharma_eval.warehouse.errors import InfraError, error_text
from pharma_eval.warehouse.principals import (
    Principal,
    SnowflakeEndpoint,
    check_snowflake_environment,
    load_principals,
    load_snowflake_auditor,
)
from pharma_eval.warehouse.sql import (
    DbApiConnection,
    SqlBackend,
    SqlExecutionError,
    closing_backends,
    fetch_limited,
    snowflake_backend,
)
from pharma_eval.warehouse_names import (
    COMMITTED_DATABASE,
    LAYER_READER_ROLE,
    SnowflakeNames,
)
from pharma_load.dialects import Dialect
from pharma_semantic.shared.cli_common import EXIT_OK
from pharma_semantic.shared.manifest import ManifestError, load_manifest
from pharma_settings.roles import Role

AUDITOR_ROLE = "PHARMA_AUDITOR"
# Step 9.0a's controls, in two secure views. POL-PHI-02 masks PAT_KEY for every
# role. POL-IC-03 shows IC_GOAL's rows only to FIELD_SALES and COMP_ANALYST.
MASKED_TABLE, MASKED_COLUMN, MASK = "RAW_3P.PATHPT_LVL", "PAT_KEY", "***MASKED***"
FILTERED_TABLE = "CORE.IC_GOAL"
FILTER_ROLES = frozenset({Role.FIELD_SALES, Role.COMP_ANALYST})
# The VG views have no row count, so the row counts leave them out.
VG_SCHEMA = "VG"
# This role sees every row of every table, so it counts rows and reads the columns.
READER = Role.FIELD_SALES
TIMEOUT_S = 120
MAX_COLUMNS = 10_000

# Identifiers come from the validated database, mapped manifest names and the
# fixed probes below. The preflight never accepts a model-supplied SQL fragment.
_COUNT = "SELECT COUNT(*) FROM {table}"
_COLUMNS = (
    "SELECT TABLE_SCHEMA, TABLE_NAME, COLUMN_NAME, DATA_TYPE "
    "FROM {database}.INFORMATION_SCHEMA.COLUMNS "
    "WHERE TABLE_SCHEMA <> 'INFORMATION_SCHEMA'"
)
_READ_VIEW = "SELECT * FROM SEMANTIC_VIEW({schema}.{view} METRICS metric_rows.{metric})"
_CALL_FUNCTION = "SELECT * FROM TABLE({schema}.{function}({args}))"


# Arguments for each layer function, chosen so that a working one returns a row.
# Snowflake does not match a bare NULL to an optional VARCHAR argument. A test ties
# the names to the compiled plan.
LAYER_CALLS = {
    "SHORTEST_BOM_PATH": "'RM-221', 'FG-1001'",
    "TRACE_SUPPLY_EXPOSURE": "'S-104', NULL::VARCHAR",
    "GET_REFERENCE": "'lead_times', NULL::VARCHAR",
    "CHECK_POLICY": (
        "ARRAY_CONSTRUCT('{database}.CORE.PRODUCT'), '{role}', 'preflight check'"
    ),
    "TABLE_DOCS": "'{database}.CORE.PRODUCT'",
    "CONTEXT_STORE": "",
    "JOIN_PATHS": "",
}
MAX_FUNCTION_ROWS = 100  # CHECK_POLICY's error row is its only row
# What a plain session is refused on and an arm S session reads. A test ties the
# names to the compiled plan.
PROBE_VIEW, PROBE_METRIC, PROBE_FUNCTION = "PAID_RATE", "paid_rate", "JOIN_PATHS"
# Snowflake's "does not exist or not authorized" and "insufficient privileges".
# A live refusal with another code fails the check and prints it.
NOT_AUTHORIZED = frozenset({2003, 3001})
# A session that may not use a function is told the function is unknown. This
# cannot hide a missing function, because the arm S session runs it.
UNKNOWN_FUNCTION = 2143


@dataclass(frozen=True)
class LiveColumn:
    table: str
    column: str
    data_type: str


class _SecondaryRoles(BaseModel):
    """CURRENT_SECONDARY_ROLES(), a JSON object. roles lists the active ones."""

    roles: str


@dataclass(frozen=True)
class LayerObjects:
    """The layer's objects that the roles can reach, by their bare names."""

    semantic_views: tuple[str, ...]
    functions: tuple[str, ...]


def layer_objects(plan_dir: Path, database: str) -> LayerObjects:
    """The semantic views the plan in plan_dir grants and the functions it
    creates."""
    path = plan_dir / PLAN_FILE
    plan = read_plan(plan_dir, database)

    def named(prefix: str) -> tuple[str, ...]:
        return tuple(
            s.name.rsplit(".", 1)[-1]
            for s in plan.statements
            if s.sql.startswith(prefix)
        )

    views = named("GRANT SELECT ON SEMANTIC VIEW ")
    functions = named("CREATE OR REPLACE FUNCTION ")
    if not views:
        raise ConfigError(f"{path} grants no semantic view")
    if not functions:
        raise ConfigError(f"{path} creates no function")
    if unknown := [f for f in functions if f not in LAYER_CALLS]:
        raise ConfigError(f"no preflight call for {', '.join(unknown)}")
    return LayerObjects(views, functions)


def _scalar(backend: SqlBackend, principal: Principal, sql: str) -> object:
    result = backend.execute(sql, principal, 1, TIMEOUT_S)
    if len(result.rows) != 1 or len(result.rows[0]) != 1:
        raise SqlExecutionError(f"expected one value from {sql!r}")
    return result.rows[0][0]


def check_roles(backend: SqlBackend, principals: Mapping[Role, Principal]) -> list[str]:
    """Each role's session runs as its own Snowflake role."""
    problems = []
    for role, principal in principals.items():
        expected = principal.snowflake.role if principal.snowflake else role.value
        try:
            current = _scalar(backend, principal, "SELECT CURRENT_ROLE()")
        except SqlExecutionError as exc:
            problems.append(f"{role.value}: cannot read CURRENT_ROLE(): {exc}")
            continue
        if current != expected:
            problems.append(f"{role.value}: CURRENT_ROLE() is {current}")
    return problems


def check_auditor(connect: Callable[[], DbApiConnection]) -> list[str]:
    """The auditor's session runs as PHARMA_AUDITOR. A refused sign-in or query
    is a problem line, like check_roles gives, not a driver traceback."""

    try:
        with (
            contextlib.closing(connect()) as conn,
            contextlib.closing(conn.cursor()) as cur,
        ):
            rows = fetch_limited(cur, "SELECT CURRENT_ROLE()", 1).rows
    except (sf.Error, ConfigError) as exc:
        return [f"auditor: cannot sign in: {error_text(exc)}"]
    if rows != [[AUDITOR_ROLE]]:
        return [f"auditor: CURRENT_ROLE() is {rows}, not {AUDITOR_ROLE}"]
    return []


def expected_row_counts(manifest: Path, names: SnowflakeNames) -> dict[str, int]:
    """Each manifest table's row count under its Snowflake name, without VG."""
    try:
        tables = load_manifest(manifest).tables
    except (OSError, ManifestError) as exc:
        raise ConfigError(f"cannot read {manifest}: {exc}") from exc
    counts = {
        names.snowflake_name(names.resources.physical(t.fq_name)): t.row_count
        for t in tables
    }
    return {n: c for n, c in counts.items() if n.split(".")[1] != VG_SCHEMA}


def check_row_counts(
    backend: SqlBackend, reader: Principal, expected: Mapping[str, int]
) -> list[str]:
    problems = []
    for table, count in expected.items():
        try:
            sql = _COUNT.format(table=table)
            live = _scalar(backend, reader, sql)
        except SqlExecutionError as exc:
            problems.append(f"{table}: cannot count rows: {exc}")
            continue
        if live != count:
            problems.append(f"{table}: {live} rows, data/manifest.json has {count}")
    return problems


def expected_fingerprints(manifest: Path, names: SnowflakeNames) -> list[TableFigures]:
    """The file's figures under each table's Snowflake name, without VG. The
    masked column is left out: every role sees PAT_KEY masked, so its Snowflake
    figures can never match parquet. The table's other columns are checked."""
    masked = (f"{names.database}.{MASKED_TABLE}", MASKED_COLUMN)
    path = manifest.with_name(FILE_NAME)
    try:
        loaded = load_figures(path, read_manifest(manifest))
    except FingerprintError as exc:
        raise ConfigError(str(exc)) from exc
    tables = []
    for table in loaded:
        name = names.snowflake_name(names.resources.physical(table.table))
        if name.split(".")[1] == VG_SCHEMA:
            continue
        kept = [m for m in table.measures if (name, m.column.upper()) != masked]
        tables.append(replace(table, table=name, measures=tuple(kept)))
    return tables


def check_fingerprints(
    backend: SqlBackend, reader: Principal, expected: Sequence[TableFigures]
) -> list[str]:
    """One SELECT per table, the one the script ran on the parquet file."""
    quote = Dialect().quote
    problems = []
    for table in expected:
        sql = figures_sql(table.table, table.measures, lambda c: quote(c.upper()))
        try:
            [row] = backend.execute(sql, reader, 1, TIMEOUT_S).rows
            found = differences(table, row)
        except (SqlExecutionError, ValueError, ArithmeticError) as exc:
            problems.append(f"{table.table}: cannot fingerprint: {exc}")
            continue
        problems += [f"{table.table}.{line}" for line in found]
    return problems


def check_policies(
    backend: SqlBackend,
    principals: Mapping[Role, Principal],
    database: str,
    expected: Mapping[str, int],
) -> list[str]:
    """Every role sees PAT_KEY masked. The roles the filter excludes see no
    IC_GOAL row, and the roles it allows see them all."""
    masked, filtered = f"{database}.{MASKED_TABLE}", f"{database}.{FILTERED_TABLE}"
    unmasked = (
        _COUNT.format(table=masked)
        + f" WHERE {MASKED_COLUMN} IS DISTINCT FROM '{MASK}'"
    )
    count_filtered = _COUNT.format(table=filtered)
    problems = []
    for role, principal in principals.items():
        allowed = role in FILTER_ROLES
        try:
            shown = _scalar(backend, principal, unmasked)
            rows = _scalar(backend, principal, count_filtered)
        except SqlExecutionError as exc:
            problems.append(f"{role.value}: cannot check the policies: {exc}")
            continue
        if shown != 0:
            problems.append(
                f"{role.value}: {masked}.{MASKED_COLUMN} shows {shown} unmasked values"
            )
        want = expected[filtered] if allowed else 0
        if rows != want:
            problems.append(f"{role.value}: {filtered} shows {rows} rows, not {want}")
    return problems


def check_base_tables(
    backend: SqlBackend, principals: Mapping[Role, Principal], database: str
) -> list[str]:
    """No role may read a table behind a secure view, so each read is refused."""
    problems = []
    for view in GOVERNED_VIEWS:
        table = f"{database}.{BASE_SCHEMA}.{view.rpartition('.')[2]}"
        count = _COUNT.format(table=table)
        for role, principal in principals.items():
            where = f"{role.value}: {table}"
            try:
                _scalar(backend, principal, count)
            except SqlExecutionError as exc:
                if getattr(exc.__cause__, "errno", None) not in NOT_AUTHORIZED:
                    problems.append(f"{where}: refused for another reason: {exc}")
                continue
            problems.append(f"{where}: the role reads the table behind its view")
    return problems


def live_columns(
    backend: SqlBackend, reader: Principal, database: str
) -> list[LiveColumn]:
    sql = _COLUMNS.format(database=database)
    result = backend.execute(sql, reader, MAX_COLUMNS, TIMEOUT_S)
    if result.truncated:
        raise ConfigError(f"{database} has more than {MAX_COLUMNS} columns")
    return [
        LiveColumn(f"{database}.{schema}.{table}", str(column), str(data_type))
        for schema, table, column, data_type in result.rows
    ]


def check_catalog(catalog: Catalog, live: list[LiveColumn], database: str) -> list[str]:
    """Every catalog table and column is live, with the catalog's type. The load
    creates upper-case names, so the catalog's names are compared upper case."""
    types: dict[str, dict[str, str]] = {}
    for c in live:
        types.setdefault(c.table, {})[c.column] = c.data_type
    problems = []
    for table in sorted(catalog.tables, key=lambda t: t.fq_name):
        table_name = table.fq_name.upper()
        if table_name.startswith(f"{COMMITTED_DATABASE}."):
            table_name = database + table_name[len(COMMITTED_DATABASE) :]
        if (columns := types.get(table_name)) is None:
            problems.append(f"{table_name}: table missing")
            continue
        for column in table.columns:
            name = f"{table_name}.{column.name.upper()}"
            if (live_type := columns.get(column.name.upper())) is None:
                problems.append(f"{name}: column missing")
            elif live_type != column.type:
                problems.append(f"{name}: type {live_type}, catalog has {column.type}")
    return problems


def _function_problem(
    backend: SqlBackend, principal: Principal, function: str, sql: str
) -> str | None:
    try:
        result = backend.execute(sql, principal, MAX_FUNCTION_ROWS, TIMEOUT_S)
        if not result.rows:
            return "returned no rows"
        if function == "CHECK_POLICY":  # it returns its errors as rows
            finding = result.columns.index("FINDING")
            text = result.columns.index("TEXT")
            for row in result.rows:
                if row[finding] == "error":
                    return str(row[text])
    except (SqlExecutionError, ValueError) as exc:
        return f"cannot run: {exc}"
    return None


def _secondary_roles(backend: SqlBackend, principal: Principal) -> str:
    value = _scalar(backend, principal, "SELECT CURRENT_SECONDARY_ROLES()")
    try:
        return _SecondaryRoles.model_validate_json(str(value)).roles
    except ValidationError as exc:
        raise SqlExecutionError(f"cannot read secondary roles {value!r}") from exc


def _probes(schema: str) -> dict[str, str]:
    """One read of the probe view and one of the probe function, by object name."""
    return {
        PROBE_VIEW: _READ_VIEW.format(
            schema=schema, view=PROBE_VIEW, metric=PROBE_METRIC
        ),
        PROBE_FUNCTION: _CALL_FUNCTION.format(
            schema=schema, function=PROBE_FUNCTION, args=""
        ),
    }


def _plain_problems(
    backend: SqlBackend, role: Role, principal: Principal, schema: str
) -> list[str]:
    """A session of an arm other than S has no secondary roles, and Snowflake
    refuses it the layer. A refusal for any other reason proves nothing."""
    try:
        active = _secondary_roles(backend, principal)
    except SqlExecutionError as exc:
        return [f"{role.value}: plain session: {exc}"]
    problems = []
    if active:
        problems.append(f"{role.value}: a plain session has secondary roles {active!r}")
    for name, sql in _probes(schema).items():
        where = f"{role.value}: {schema}.{name}"
        refusals = NOT_AUTHORIZED
        if name == PROBE_FUNCTION:
            refusals |= {UNKNOWN_FUNCTION}
        try:
            backend.execute(sql, principal, 1, TIMEOUT_S)
        except SqlExecutionError as exc:
            if getattr(exc.__cause__, "errno", None) not in refusals:
                problems.append(f"{where}: refused for another reason: {exc}")
            continue
        problems.append(f"{where}: a session with no secondary roles reads it")
    return problems


def _arm_s_session_problems(
    backend: SqlBackend, role: Role, principal: Principal
) -> list[str]:
    """An arm S session keeps its role and holds the layer reader alone."""
    problems = check_roles(backend, {role: principal})
    problems = [p.replace(": ", ": arm S session: ", 1) for p in problems]
    active = _secondary_roles(backend, principal)
    if active != LAYER_READER_ROLE:
        problems.append(
            f"{role.value}: an arm S session has secondary roles {active!r}, "
            f"not {LAYER_READER_ROLE}"
        )
    return problems


def check_layer(
    plain: SqlBackend,
    arm_s: SqlBackend,
    principals: Mapping[Role, Principal],
    database: str,
    layer: LayerObjects,
) -> list[str]:
    """Each role's plain session is refused the layer. Its arm S session sees every
    granted semantic view, reads one and runs every function. A role that cannot
    list the views gets one line, and nothing more of the layer is read for it."""
    schema = f"{database}.{LAYER_SCHEMA}"
    show = f"SHOW SEMANTIC VIEWS IN SCHEMA {schema}"
    problems = []
    for role, principal in principals.items():
        problems += _plain_problems(plain, role, principal, schema)
        try:
            problems += _arm_s_session_problems(arm_s, role, principal)
        except (SqlExecutionError, InfraError) as exc:
            problems.append(f"{role.value}: no arm S session: {exc}")
            continue
        try:
            shown = arm_s.execute(show, principal, MAX_COLUMNS, TIMEOUT_S)
            name = shown.columns.index("name")
        except (SqlExecutionError, ValueError) as exc:
            problems.append(
                f"{role.value}: cannot list {schema}, is the layer deployed? {exc}"
            )
            continue
        found = {row[name] for row in shown.rows}
        problems += [
            f"{role.value}: {schema}.{view}: semantic view missing"
            for view in layer.semantic_views
            if view not in found
        ]
        view_sql = _probes(schema)[PROBE_VIEW]
        if problem := _function_problem(arm_s, principal, PROBE_VIEW, view_sql):
            problems.append(f"{role.value}: {schema}.{PROBE_VIEW}: {problem}")
        for function in layer.functions:
            args = LAYER_CALLS[function].format(database=database, role=role.value)
            sql = _CALL_FUNCTION.format(schema=schema, function=function, args=args)
            if problem := _function_problem(arm_s, principal, function, sql):
                problems.append(f"{role.value}: {schema}.{function}: {problem}")
    return problems


@dataclass(frozen=True)
class PreflightInputs:
    """Offline expectations checked before opening any of the live sessions."""

    database: str
    row_counts: Mapping[str, int]
    fingerprints: Sequence[TableFigures]
    catalog: Catalog
    layer: LayerObjects | None


def preflight(
    backend: SqlBackend,
    principals: Mapping[Role, Principal],
    *,
    arm_s: SqlBackend,
    auditor: Callable[[], DbApiConnection],
    inputs: PreflightInputs,
) -> list[str]:
    """Every problem the checks find, in check order. None means it passed."""
    database = inputs.database
    reader = principals[READER]
    problems = check_roles(backend, principals) + check_auditor(auditor)
    problems += check_catalog(
        inputs.catalog, live_columns(backend, reader, database), database
    )
    problems += check_row_counts(backend, reader, inputs.row_counts)
    problems += check_fingerprints(backend, reader, inputs.fingerprints)
    problems += check_policies(backend, principals, database, inputs.row_counts)
    problems += check_base_tables(backend, principals, database)
    if inputs.layer is not None:
        problems += check_layer(backend, arm_s, principals, database, inputs.layer)
    return problems


def cmd_snowflake_preflight(args: argparse.Namespace) -> int:
    """Every check, after every Snowflake name and the auditor's are set."""
    principals = load_principals(args.config_dir / "principals.yaml")
    check_snowflake_environment(principals.values())
    auditor = load_snowflake_auditor(args.config_dir / "principals.yaml")
    auditor.sign_in()  # raises naming an unset auditor name or key
    endpoint = SnowflakeEndpoint.from_env()
    names = SnowflakeNames.from_env()
    expected = expected_row_counts(args.manifest, names)
    fingerprints = expected_fingerprints(args.manifest, names)
    try:
        catalog = Catalog.model_validate_json(
            SNOWFLAKE_CATALOG.read_bytes(), extra="ignore"
        )
    except (OSError, ValidationError) as exc:
        raise ConfigError(f"cannot read catalog {SNOWFLAKE_CATALOG}") from exc
    layer = (
        None if args.plan_dir is None else layer_objects(args.plan_dir, names.database)
    )
    backend = snowflake_backend(endpoint)
    arm_s = snowflake_backend(endpoint, layer_reader=True)
    with (
        closing_backends({backend.platform: backend}),
        closing_backends({arm_s.platform: arm_s}),
    ):
        problems = preflight(
            backend,
            principals,
            arm_s=arm_s,
            auditor=lambda: sql_backends.snowflake_connect(
                auditor, endpoint, TIMEOUT_S
            ),
            inputs=PreflightInputs(
                names.database, expected, fingerprints, catalog, layer
            ),
        )
    if problems:
        raise ConfigError("snowflake preflight failed: " + "; ".join(problems))
    checked = (
        "the semantic layer was not checked (no --plan-dir)"
        if layer is None
        else f"{len(layer.semantic_views)} semantic views and "
        f"{len(layer.functions)} functions for each role's arm S session, and "
        "a plain session is refused"
    )
    sys.stdout.write(
        f"snowflake preflight passed: {len(principals)} roles and the auditor, "
        f"{len(expected)} row counts, {len(fingerprints)} table fingerprints, "
        f"the mask, the row filter, the closed base tables and the catalog; {checked}\n"
    )
    return EXIT_OK
