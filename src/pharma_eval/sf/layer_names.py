"""Snowflake names and SQL text for the compiled layer.

The neutral knowledge files name tables as Databricks and Fabric do. Every value
that reaches the output goes through ``Layer.native``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cached_property

from pharma_eval.agent.sf_plan import LAYER_SCHEMA
from pharma_eval.warehouse_names import LAYER_READER_ROLE, SnowflakeNames
from pharma_settings.resources import ResourceNames

SCHEMA = LAYER_SCHEMA
READER_ROLE = LAYER_READER_ROLE
DATA_READER_ROLE = "PHARMA_DATA_READER"  # the role every persona holds
_COLUMN = re.compile(r"[A-Za-z_]\w*")


@dataclass(frozen=True)
class Layer:
    database: str

    @cached_property
    def names(self) -> SnowflakeNames:
        # The default resource names, so a compile does not depend on a .env file.
        return SnowflakeNames(ResourceNames(), self.database)

    def own(self, name: str) -> str:
        return f"{self.database}.{SCHEMA}.{name.upper()}"

    def native(self, text: str) -> str:
        """A table name, a column name or prose, as Snowflake names its tables."""
        if self.names.knows(text):
            return self.names.snowflake_name(text)
        table, _, column = text.rpartition(".")
        if self.names.knows(table) and _COLUMN.fullmatch(column):
            return f"{self.names.snowflake_name(table)}.{column.upper()}"
        return re.sub(
            rf"\b{self.database}(\.\w+){{2,3}}",
            lambda m: m[0].upper(),
            self.names.render(text),
            flags=re.IGNORECASE,
        )

    def deep(self, value: object) -> object:
        """``native`` on every string of a JSON value."""
        match value:
            case str():
                return self.native(value)
            case {"platform": "databricks" | "fabric", **rest}:
                # A prior decision's SQL ran on one of these. Here both are one.
                return {"platform": "snowflake"} | {
                    k: self.deep(v) for k, v in rest.items()
                }
            case dict():
                return {self.native(k): self.deep(v) for k, v in value.items()}
            case list() | tuple():
                return [self.deep(v) for v in value]
        return value
