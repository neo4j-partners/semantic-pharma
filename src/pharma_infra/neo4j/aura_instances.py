"""The two Aura instances, and the setting names of each.

Instance 1 is ``scored``. Its names are the plain ones: ``AURA_INSTANCE_ID``,
``NEO4J_URI`` and so on. Instance 2 is ``dev``. Its names carry the ``TWO_``
prefix, the same prefix ``pharma_semantic.neo4j.config`` reads for the dev
selector, so ``TWO_NEO4J_URI`` is the URI the dev selector connects to.
"""

from __future__ import annotations

from dataclasses import dataclass

from pharma_semantic.neo4j.config import DEV_PREFIX
from pharma_settings.neo4j_instance import Neo4jInstance

NEO4J_NAMES = ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD")


@dataclass(frozen=True)
class AuraInstance:
    """One Aura instance and the names of its settings."""

    role: Neo4jInstance
    prefix: str
    default_name: str
    default_credential: str
    dbid_file: str

    def key(self, name: str) -> str:
        """``name`` as this instance spells it, such as ``TWO_NEO4J_URI``."""
        return f"{self.prefix}{name}"

    @property
    def id_key(self) -> str:
        return self.key("AURA_INSTANCE_ID")

    @property
    def neo4j_keys(self) -> tuple[str, ...]:
        return tuple(self.key(name) for name in NEO4J_NAMES)

    @property
    def label(self) -> str:
        return self.role.value


SCORED = AuraInstance(
    Neo4jInstance.SCORED,
    "",
    "semantic-pharma",
    "semantic-pharma-aura",
    "aura-1.dbid",
)
DEV = AuraInstance(
    Neo4jInstance.DEV,
    DEV_PREFIX,
    "semantic-pharma-dev",
    "semantic-pharma-dev-aura",
    "aura-2.dbid",
)
BOTH = (SCORED, DEV)


def select(only: Neo4jInstance | None) -> tuple[AuraInstance, ...]:
    """The instances an action acts on: both, or the one ``--only`` names."""
    return BOTH if only is None else tuple(i for i in BOTH if i.role is only)
