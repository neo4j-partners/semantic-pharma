"""Map Databricks table names to Snowflake names and back [snowflake.md step 3.1].

The map starts from the physical names after ``ResourceNames.physical``, so
environment renames keep working. ``<catalog>.<schema>.<table>`` becomes
``<DATABASE>.<SCHEMA>.<TABLE>``. A Fabric supply table, in its lakehouse form
``SUPPLY_DEMO.dbo.<TABLE>`` or its federated form ``supply_demo.dbo.<table>``,
becomes ``<DATABASE>.SUPPLY.<TABLE>``. Two-part ``schema.table`` names map too.
The tables come from ``contracts/tables.json``. An unknown name raises.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property
from typing import Literal

from pydantic import BaseModel, ConfigDict

from pharma_semantic.shared.contracts import FROZEN_TABLES_PATH
from pharma_settings import EnvFileError
from pharma_settings.resources import DEFAULT_NAMES, ResourceNames

SNOWFLAKE_DATABASE_ENV = "SNOWFLAKE_DATABASE"
COMMITTED_DATABASE = "NEO4J_FIELD_SEMANTIC_PHARMA"
SUPPLY_SCHEMA = "SUPPLY"
LAYER_SCHEMA = "PHARMA_SEMANTIC"
# The role that reads the layer, held by the benchmark's service user alone, and
# the one statement by which arm S's session turns it on. The audit takes this
# text and no other.
LAYER_READER_ROLE = "PHARMA_LAYER_READER"  # infra/snowflake/snowflake_roles.sql
USE_LAYER_READER = f"USE SECONDARY ROLES {LAYER_READER_ROLE}"
TABLES_CONTRACT = FROZEN_TABLES_PATH

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*")


class UnknownTableError(LookupError):
    """The name map has no table of this name."""


class _ContractTable(BaseModel):
    """The fields of one contracts/tables.json record that name the table."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    fq_name: str
    platform: Literal["databricks", "fabric"]
    federated_name: str | None


class _Contract(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    tables: tuple[_ContractTable, ...]


@dataclass(frozen=True)
class _Table:
    snowflake: str
    databricks: str


@dataclass(frozen=True)
class SnowflakeNames:
    """The name map for one deployment and one Snowflake database."""

    resources: ResourceNames
    database: str

    def __post_init__(self) -> None:
        if (
            not _IDENT.fullmatch(self.database)
            or self.database != self.database.upper()
        ):
            raise ValueError(
                f"The Snowflake database must be an upper-case identifier: "
                f"{self.database!r}"
            )

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> SnowflakeNames:
        database = env.get(SNOWFLAKE_DATABASE_ENV)
        if not database:
            raise EnvFileError(f"{SNOWFLAKE_DATABASE_ENV} is not set.")
        if not _IDENT.fullmatch(database):
            raise EnvFileError(f"{SNOWFLAKE_DATABASE_ENV} must be a SQL identifier.")
        return cls(ResourceNames.from_env(env), database.upper())

    def snowflake_name(self, fq: str) -> str:
        """The upper-case Snowflake name of a two- or three-part name."""
        return self._find(fq).snowflake

    def databricks_name(self, fq: str) -> str:
        """The lower-case physical Databricks name, federated for a supply table."""
        return self._find(fq).databricks

    def knows(self, fq: str) -> bool:
        return fq.lower() in self._index

    def render(self, text: str) -> str:
        """Write each three- or four-part name under a Databricks catalog, the
        federated catalog or the Fabric lakehouse as its lower-case Snowflake
        name. A four-part name keeps its column as written."""

        def rewrite(match: re.Match[str]) -> str:
            table = self.resources.physical(match["table"])
            return self.snowflake_name(table).lower() + (match["column"] or "")

        return self._names_in_text.sub(rewrite, text)

    def _find(self, fq: str) -> _Table:
        try:
            return self._index[fq.lower()]
        except KeyError:
            raise UnknownTableError(f"No Snowflake table is mapped to {fq!r}") from None

    @cached_property
    def _index(self) -> dict[str, _Table]:
        contract = _Contract.model_validate_json(TABLES_CONTRACT.read_bytes())
        index: dict[str, _Table] = {}
        for record in contract.tables:
            name = self.resources.physical(record.fq_name)
            _, schema, table = name.split(".")
            aliases = [name, f"{schema}.{table}"]
            if record.federated_name is not None:
                schema = SUPPLY_SCHEMA
                name = self.resources.physical(record.federated_name)
                aliases += [name, f"{name.split('.')[1]}.{table}"]
            entry = _Table(
                snowflake=f"{self.database}.{schema}.{table}".upper(),
                databricks=name.lower(),
            )
            snowflake = entry.snowflake.split(".", 1)
            for alias in (*aliases, entry.snowflake, snowflake[1]):
                if index.setdefault(alias.lower(), entry) != entry:
                    raise ValueError(f"{alias!r} names two tables")
        return index

    @cached_property
    def _names_in_text(self) -> re.Pattern[str]:
        catalogs = {
            name.lower()
            for names in (DEFAULT_NAMES, self.resources)
            for name in names.catalog_settings().values()
        }
        first = "|".join(map(re.escape, sorted(catalogs)))
        return re.compile(
            rf"(?<![\w.])(?P<table>(?:{first})\.\w+\.\w+)(?P<column>\.\w+)?(?!\w)",
            re.IGNORECASE,
        )
