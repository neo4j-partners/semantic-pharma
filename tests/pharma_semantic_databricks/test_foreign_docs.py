"""Docs for foreign catalog tables, which Unity Catalog will not comment.

The Fabric tables reach Databricks through a read-only OneLake foreign catalog.
COMMENT ON fails there with PERMISSION_DENIED, while SET TAG works. Their docs go
to ref.table_docs, behind an owner-rights function, and to the Genie space as
table and column descriptions. P2 takes its text from the shared knowledge
(dbx-layer-11).
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

import pytest

from pharma_semantic.databricks import functions, reference_load, uc_metadata
from pharma_semantic.databricks.common import (
    TABLE_DOCS,
    TABLE_DOCS_FUNCTION,
    CompileError,
    uc_table,
)
from pharma_semantic.databricks.context import BuildContext
from pharma_semantic.databricks.reference_load import sql_literal
from pharma_semantic.shared.manifest import TableEntry
from pharma_semantic.shared.tool_contract import Platform


def _foreign(ctx: BuildContext) -> list[TableEntry]:
    return [t for t in ctx.ratified_tables() if ctx.is_foreign(t)]


def _docs(ctx: BuildContext) -> dict[str, uc_metadata.TableDoc]:
    _, docs = uc_metadata.comment_statements(ctx)
    return {d.uc_name: d for d in docs}


def test_foreign_tables_come_from_the_platform_spec(ctx: BuildContext) -> None:
    for entry in ctx.tables():
        assert ctx.is_foreign(entry) is (entry.platform is Platform.FABRIC)
    assert _foreign(ctx)


def test_a_platform_without_a_federated_namespace_is_not_foreign(
    ctx: BuildContext,
) -> None:
    platforms = tuple(replace(p, federated_namespace=None) for p in ctx.kb.platforms)
    local = replace(ctx, kb=replace(ctx.kb, platforms=platforms))
    assert not any(local.is_foreign(t) for t in local.tables())
    statements, _ = uc_metadata.comment_statements(local)
    assert any("supply_demo.dbo." in s.sql for s in statements)


def test_a_platform_missing_from_the_specs_is_an_error(ctx: BuildContext) -> None:
    local = replace(ctx, kb=replace(ctx.kb, platforms=()))
    with pytest.raises(CompileError, match=r"platforms\.yaml"):
        local.is_foreign(ctx.tables()[0])


def test_no_comment_on_targets_a_foreign_table(
    ctx: BuildContext, plan: dict[str, Any]
) -> None:
    foreign = {uc_table(t.fq_name) for t in _foreign(ctx)}
    target = re.compile(
        r"COMMENT ON (?:TABLE|COLUMN) ([A-Za-z0-9_]+\.[A-Za-z0-9_]+\.\w+)"
    )
    commented = {
        m.group(1)
        for step in plan["steps"]
        if step["kind"] == "sql"
        for m in target.finditer(step["sql"])
    }
    assert commented
    assert not commented & foreign


def test_foreign_tables_keep_their_tags(
    ctx: BuildContext, plan: dict[str, Any]
) -> None:
    tagged = {
        m.group(1)
        for step in plan["steps"]
        if step["kind"] == "sql"
        for m in re.finditer(r"SET TAG ON TABLE (\S+)", step["sql"])
    }
    certified = set(uc_metadata.certification(ctx))
    foreign = {uc_table(t.fq_name) for t in _foreign(ctx)} & certified
    assert foreign
    assert foreign <= tagged


def test_managed_tables_keep_their_comments(ctx: BuildContext) -> None:
    statements, _ = uc_metadata.comment_statements(ctx)
    for entry in ctx.ratified_tables():
        if ctx.is_foreign(entry):
            continue
        doc = _docs(ctx)[uc_table(entry.fq_name)]
        if doc.comment:
            assert any(
                s.sql.startswith(f"COMMENT ON TABLE {doc.uc_name} IS")
                for s in statements
            )


def test_table_docs_cover_every_foreign_table_and_documented_column(
    ctx: BuildContext,
) -> None:
    rows = {(r[0], r[1]): r[2] for r in uc_metadata.doc_rows(ctx)}
    docs = _docs(ctx)
    columns = 0
    for entry in _foreign(ctx):
        doc = docs[uc_table(entry.fq_name)]
        assert doc.comment
        assert rows[(doc.uc_name, None)] == doc.comment
        for col, text in doc.columns.items():
            assert rows[(doc.uc_name, col.lower())] == text
            columns += 1
    assert columns


def test_table_docs_are_loaded_in_reference_load(ctx: BuildContext) -> None:
    loads = reference_load.load_statements(ctx)
    create = [
        s for s in loads if s.sql.startswith(f"CREATE OR REPLACE TABLE {TABLE_DOCS} ")
    ]
    insert = [s for s in loads if s.sql.startswith(f"INSERT INTO {TABLE_DOCS} ")]
    assert len(create) == len(insert) == 1
    assert {s.section for s in create + insert} == {"reference_load"}
    for row in uc_metadata.doc_rows(ctx):
        values = "(" + ", ".join(sql_literal(v) for v in row) + ")"
        assert values in insert[0].sql


def test_docs_function_reads_the_table_docs_as_its_owner(all_sql: str) -> None:
    fn = functions.docs_function()
    assert fn.fq_name == TABLE_DOCS_FUNCTION
    assert f"FROM {TABLE_DOCS} AS d" in fn.body
    assert fn.create_sql() in all_sql


def test_roles_get_no_select_on_the_table_docs(space: dict[str, Any]) -> None:
    # pharma-infra databricks grants gives SELECT on the pharma_semantic tables
    # that the Genie space lists.
    # The docs stay behind the function, which runs with its owner's rights.
    assert TABLE_DOCS not in {t["identifier"] for t in space["data_sources"]["tables"]}


def test_genie_space_carries_the_table_and_column_descriptions(
    ctx: BuildContext, space: dict[str, Any]
) -> None:
    tables = {t["identifier"]: t for t in space["data_sources"]["tables"]}
    docs = _docs(ctx)
    entries = {uc_table(t.fq_name): t for t in ctx.tables()}
    foreign = {uc_table(t.fq_name) for t in _foreign(ctx)}
    assert foreign & set(tables)
    for name, source in tables.items():
        if name not in docs:
            continue
        doc = docs[name]
        assert source["description"] == [doc.comment]
        configs = {c["column_name"]: c for c in source["column_configs"]}
        for col, text in doc.columns.items():
            uc_col = col.lower() if name in foreign else col
            assert configs[uc_col]["description"] == [text], f"{name}.{uc_col}"
        assert set(configs) <= {
            (c.name.lower() if name in foreign else c.name)
            for c in entries[name].columns
        }
