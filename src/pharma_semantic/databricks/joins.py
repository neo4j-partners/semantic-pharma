"""Join edges compiled from the semantic model relationships and the join paths.

The edges and the join path mapping live in ``pharma_semantic.shared.reference_sql``,
so N builds the same reference SQL [contract 3.8]. Here each edge gains the UC
table properties D's compile uses, and every column is checked against the
manifest.
"""

from __future__ import annotations

from dataclasses import dataclass

from pharma_semantic.databricks.common import CompileError, is_delta, uc_column
from pharma_semantic.shared import reference_sql
from pharma_semantic.shared.knowledge import KnowledgeBase
from pharma_semantic.shared.manifest import Catalog
from pharma_semantic.shared.reference_sql import MANY_TO_MANY as MANY_TO_MANY
from pharma_semantic.shared.reference_sql import MANY_TO_ONE as MANY_TO_ONE
from pharma_semantic.shared.reference_sql import PRODUCT as PRODUCT


@dataclass(frozen=True)
class JoinEdge(reference_sql.JoinEdge):
    """One equality join between two contract columns, with its UC tables."""

    @classmethod
    def of(cls, edge: reference_sql.JoinEdge) -> JoinEdge:
        return cls(
            edge.left,
            edge.right,
            edge.cardinality,
            edge.source,
            edge.left_expr,
            edge.note,
            edge.right_alias,
        )

    @property
    def left_table(self) -> str:
        return uc_column(self.left)[0]

    @property
    def right_table(self) -> str:
        return uc_column(self.right)[0]

    @property
    def declares_fk(self) -> bool:
        """True when UC can hold the edge as an informational FOREIGN KEY."""
        return (
            self.cardinality == MANY_TO_ONE
            and self.left_expr is None
            and is_delta(self.left_table)
            and is_delta(self.right_table)
            and self.left_table != self.right_table
        )


JOIN_PATH_EDGES: dict[str, tuple[JoinEdge, ...]] = {
    name: tuple(map(JoinEdge.of, edges))
    for name, edges in reference_sql.JOIN_PATH_EDGES.items()
}


def join_edges(kb: KnowledgeBase, catalog: Catalog) -> list[JoinEdge]:
    """Every join edge, deduplicated on its two columns and left expression.

    Raises ``CompileError`` for a join path without a mapping and for any column
    that does not resolve against the manifest.
    """
    edges = list(map(JoinEdge.of, reference_sql.join_edges(kb)))
    for edge in edges:
        for ref in (edge.left, edge.right):
            resolved = catalog.resolve(ref)
            if resolved is None or resolved.column is None:
                raise CompileError(
                    f"{edge.source}: column {ref} is not in the manifest"
                )
    return edges
