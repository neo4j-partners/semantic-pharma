"""Compile the Snowflake semantic layer [snowflake.md step 7.1].

The inputs are the manifest, the native table catalog, the native knowledge and
the neutral knowledge under it. The output is SQL files for the schema
PHARMA_SEMANTIC and a deploy plan. Two compiles of the same inputs write the same
bytes. Nothing here connects to Snowflake, and none of the SQL has run there.
"""

# ruff: noqa: S608  (the SQL is built from committed names and knowledge)

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from pharma_eval.agent.sf_plan import (
    PHASES,
    PLAN_FILE,
    SNAPSHOT_FILE,
    DeployPlan,
    Statement,
)
from pharma_eval.sf.layer_functions import Function, functions
from pharma_eval.sf.layer_names import DATA_READER_ROLE, READER_ROLE, SCHEMA, Layer
from pharma_eval.sf.layer_tables import (
    metadata_statements,
    reference_tables,
    table_statements,
)
from pharma_semantic.databricks.context import BuildContext
from pharma_semantic.shared.knowledge import load_knowledge
from pharma_semantic.shared.manifest import Manifest, load_manifest
from pharma_semantic.shared.metric_specs import SharedMetricSpec
from pharma_semantic.shared.native import (
    NativeKnowledge,
    load_native,
    native_manifest,
)
from pharma_semantic.shared.reference import load_imported
from pharma_semantic.shared.reference_sql import sql_str
from pharma_settings import REPO_DIR

COMPILED_DIR = REPO_DIR / "semantic" / "snowflake" / "compiled"
_HEADER = "-- Written by pharma-sf compile. Do not edit. UNTESTED on Snowflake.\n"


class CompileError(Exception):
    """The inputs cannot make a layer."""


@dataclass(frozen=True)
class CompiledLayer:
    files: Mapping[str, str]  # file name to content
    plan: DeployPlan


class _Column(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    name: str


class _Table(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    namespace: str
    name: str
    columns: tuple[_Column, ...]


class _Catalog(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    tables: tuple[_Table, ...]


def _check_catalog(manifest: Manifest, path: Path, database: str) -> None:
    """Every table and column the layer can name exists in the catalog."""
    try:
        catalog = _Catalog.model_validate_json(path.read_bytes())
    except (OSError, ValidationError) as error:
        raise CompileError(f"cannot read the catalog {path}: {error}") from error
    # The catalog names the committed database, so match on schema and table.
    live = {
        f"{t.namespace.rpartition('.')[2]}.{t.name}": {c.name for c in t.columns}
        for t in catalog.tables
    }
    problems = []
    for table in native_manifest(manifest, database).tables:
        key = f"{table.namespace.rpartition('.')[2]}.{table.name}"
        if key not in live:
            problems.append(f"{key}: not in the catalog")
        elif missing := sorted({c.name for c in table.columns} - live[key]):
            problems.append(f"{key}: the catalog lacks {', '.join(missing)}")
    if problems:
        raise CompileError("; ".join(problems))


def _one_line(text: str) -> str:
    return sql_str(" ".join(text.split()))


def _with(display: str | None, synonyms: tuple[str, ...], comment: str) -> str:
    words = [w for w in (display, *synonyms) if w]
    named = f" WITH SYNONYMS = ({', '.join(map(sql_str, words))})" if words else ""
    return f"{named} COMMENT = {_one_line(comment)}"


def _metric(
    layer: Layer, native: NativeKnowledge, name: str, spec: SharedMetricSpec
) -> list[Statement]:
    """A view of the metric's source rows and the semantic view over it."""
    kb = native.knowledge
    link = next(m for m in kb.metric_links if m.name == name)
    parts = [kb.metrics()[name].description.strip()]
    status = "Ratified" if link.status == "ratified" else "Unratified"
    parts.append(f"{status} by {link.ratified_by}.")  # as arm D words it
    if link.variant_of:
        parts.append(f"Variant of {link.variant_of}.")
    comment = layer.native(" ".join([*parts, spec.usage or ""]).strip())

    rows, view = layer.own(f"{name}_rows"), layer.own(name)
    source = spec.source.strip().rstrip(";")
    if spec.filter:
        source = f"SELECT * FROM (\n{source}\n) AS s\nWHERE {spec.filter}"
    dimensions = ",\n".join(
        f"  metric_rows.{d.name} AS {d.expr}"
        + _with(
            d.display_name, tuple(d.synonyms), d.comment or d.display_name or d.name
        )
        for d in spec.dimensions
    )
    metric = f"  metric_rows.{name} AS {spec.measure}" + _with(
        spec.display_name, tuple(spec.synonyms), comment
    )
    semantic = (
        f"CREATE OR REPLACE SEMANTIC VIEW {view}\n"
        f"TABLES (metric_rows AS {rows})\n"
        f"DIMENSIONS (\n{dimensions}\n)\n"
        f"METRICS (\n{metric}\n)\n"
        f"COMMENT = {_one_line(comment)}"
    )
    file = f"20_metric_{name}.sql"
    base = f"CREATE OR REPLACE VIEW {rows} COMMENT = {_one_line(comment)}\nAS\n{source}"
    return [
        Statement(phase="build", file=file, name=rows, sql=base),
        Statement(phase="build", file=file, name=view, sql=semantic),
    ]


def _grants(
    layer: Layer, native: NativeKnowledge, served: list[Function]
) -> list[Statement]:
    """What the layer reader needs. The unratified metric gets no grant.

    An earlier deploy granted the schema to the personas' data role, and that
    grant outlives a redeploy, so the plan takes it back first. Without USAGE on
    the schema, nothing in it is reachable. UNTESTED: no Snowflake access yet.
    """
    schema = f"{layer.database}.{SCHEMA}"
    grants = [(schema, f"USAGE ON SCHEMA {schema}")]
    ratified = {m.name for m in native.knowledge.metric_links if m.status == "ratified"}
    grants += [
        (view, f"SELECT ON SEMANTIC VIEW {view}")
        for view in (layer.own(n) for n in sorted(ratified & set(native.metrics)))
    ]
    grants += [
        (
            layer.own(f.name),
            f"USAGE ON FUNCTION {layer.own(f.name)}({f.signature()})",
        )
        for f in served
    ]
    revoke = f"REVOKE USAGE ON SCHEMA {schema} FROM ROLE {DATA_READER_ROLE}"
    statements = [(schema, revoke)]
    statements += [
        (name, f"GRANT {grant} TO ROLE {READER_ROLE}") for name, grant in grants
    ]
    return [
        Statement(phase="governance", file="50_grants.sql", name=name, sql=sql)
        for name, sql in statements
    ]


def compile_layer(
    manifest_path: Path, catalog_path: Path, database: str
) -> CompiledLayer:
    manifest = load_manifest(manifest_path)
    _check_catalog(manifest, catalog_path, database)
    native = load_native(database, manifest.as_of)
    neutral = load_knowledge()
    # The native definitions name no other platform, so comments use them.
    definitions = {c.id: c.definition for c in native.knowledge.concepts}
    concepts = tuple(replace(c, definition=definitions[c.id]) for c in neutral.concepts)
    ctx = BuildContext(
        replace(neutral, concepts=concepts), manifest, load_imported(neutral)
    )
    layer = Layer(database)

    schema = f"{database}.{SCHEMA}"
    statements = [
        Statement(
            phase="build",
            file="00_schema.sql",
            name=schema,
            sql=f"CREATE SCHEMA IF NOT EXISTS {schema} COMMENT = "
            f"{sql_str('The compiled Snowflake semantic layer.')}",
        )
    ]
    for table in reference_tables(layer, ctx, native):
        statements += table_statements(layer, table)
    for name, spec in sorted(native.metrics.items()):
        statements += _metric(layer, native, name, spec)
    served = functions(layer, ctx, native)
    statements += [
        Statement(
            phase="build",
            file="30_functions.sql",
            name=layer.own(f.name),
            sql=f.create_sql(layer),
        )
        for f in served
    ]
    statements += metadata_statements(layer, ctx)
    statements += _grants(layer, native, served)
    statements.sort(key=lambda s: PHASES.index(s.phase))  # stable within a phase

    files: dict[str, str] = {}
    for statement in statements:
        files[statement.file] = (
            files.get(statement.file, _HEADER) + f"\n{statement.sql};\n"
        )
    plan = DeployPlan(
        database=database, as_of=manifest.as_of, statements=tuple(statements)
    )
    files[PLAN_FILE] = plan.model_dump_json(indent=1) + "\n"
    return CompiledLayer(files, plan)


def write_layer(layer: CompiledLayer, out: Path) -> None:
    """Write the files, and remove the SQL files of an older compile and the
    snapshot.json of its deploy."""
    out.mkdir(parents=True, exist_ok=True)
    (out / SNAPSHOT_FILE).unlink(missing_ok=True)
    for stale in out.glob("*.sql"):
        if stale.name not in layer.files:
            stale.unlink()
    for name, text in layer.files.items():
        (out / name).write_text(text, encoding="utf-8")
