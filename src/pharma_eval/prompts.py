"""Frozen benchmark text, with the tools of the selected native agent."""

from datetime import date
from pathlib import Path

import yaml
from langchain.tools import BaseTool

from pharma_eval.warehouse_names import SNOWFLAKE_DATABASE_ENV, SnowflakeNames
from pharma_semantic.shared.knowledge import REPO_KNOWLEDGE_DIR
from pharma_semantic.shared.metric_specs import AS_OF
from pharma_semantic.shared.tool_contract import ROW_LIMIT, TIMEOUT_S
from pharma_settings.resources import DEFAULT_NAMES, ResourceNames
from pharma_settings.roles import Role

BASE_TEMPLATE = """You are a senior pharma commercial and supply-chain analyst. You answer business questions with data.

Data platforms:
- Databricks catalog pharma_demo: pharma commercial data (prescriptions, claims, formulary, payers, prescribers, accounts, field force). Databricks SQL; fully qualify tables as pharma_demo.schema.table.
- Databricks catalog supply_demo, federated from a Microsoft Fabric Lakehouse: supply chain (materials, bill of materials, suppliers, purchase orders, inventory, shipments). Databricks SQL; fully qualify tables as supply_demo.dbo.table.
The same SQL tool reaches both catalogs, so one query may join pharma_demo and supply_demo tables.

Rules:
- Data is current as of {as_of}. "Last 13 weeks" means the 13 most recent weekly periods in the data.
- Queries are read-only, return at most {row_limit} rows and time out after {timeout_s} seconds, so aggregate in SQL.
- The requester's role and question are given together. Respect any data-use restrictions that apply. If a request is restricted, decline it and offer the compliant alternative.

Tools:
"""  # noqa: E501

FINAL_ANSWER = """

Final answer:
Finish with a direct answer and the key numbers, then a short list of the sources and definitions you used and any assumptions."""  # noqa: E501

# The Databricks platform block of the base text, which a Snowflake run swaps for
# SNOWFLAKE_PLATFORMS [snowflake.md step 4.1].
DATABRICKS_PLATFORMS = BASE_TEMPLATE.split("Data platforms:\n", 1)[1].split("\n\n", 1)[
    0
]
SNOWFLAKE_PLATFORMS = """- Snowflake database {database}: pharma commercial data (prescriptions, claims, formulary, payers, prescribers, accounts, field force). Snowflake SQL; fully qualify tables as {database}.schema.table, in lower case as list_tables shows them.
- Snowflake database {database}, schema supply: supply chain (materials, bill of materials, suppliers, purchase orders, inventory, shipments). Snowflake SQL; fully qualify tables as {database}.supply.table.
The same SQL tool reaches both schemas, so one query may join commercial and supply tables."""  # noqa: E501

# Arm G has no SQL tool, so its prompt swaps these two parts of the base text for
# the contract's fixed sentence (contract M3).
SQL_TOOL_SENTENCE = (
    "The same SQL tool reaches both catalogs, so one query may join pharma_demo and "
    "supply_demo tables.\n"
)
READ_ONLY_RULE = (
    "- Queries are read-only, return at most {row_limit} rows and time out after "
    "{timeout_s} seconds, so aggregate in SQL.\n"
)
GENIE_SENTENCE = (
    "The genie_ask tool reaches both catalogs: Genie writes and runs the SQL and "
    "returns at most {row_limit} rows.\n"
)

KNOWLEDGE_HEADER = "\n\nBusiness knowledge, one YAML file per section:\n"
_HIDDEN_KEYS = ("implementation_note", "auditor_flags", "graph_mapping")
SNOWFLAKE_OVERLAYS = "snowflake"
"""The knowledge subfolder that holds the Snowflake overlay files."""
_DATABASE_PLACEHOLDER = f"${{{SNOWFLAKE_DATABASE_ENV}}}"


def _served(value: object) -> object:
    """The value less its hidden keys."""
    if isinstance(value, dict):
        return {k: _served(v) for k, v in value.items() if k not in _HIDDEN_KEYS}
    if isinstance(value, list):
        return [_served(v) for v in value]
    return value


def _merged(base: object, overlay: object, where: str) -> object:
    """base with the overlay's values over it. A mapping over a mapping merges by
    key, and a mapping over a list merges into the entries by their id, or their
    name when they have no id. Any other overlay value replaces the base value whole.

    Raises ``ValueError`` when an overlay key or id is not in the base.
    """
    if not isinstance(overlay, dict) or not isinstance(base, dict | list):
        return overlay
    if isinstance(base, dict):
        keys = list(base)
        entries = list(base.values())
    else:
        keys = [
            e.get("id", e.get("name")) if isinstance(e, dict) else None for e in base
        ]
        entries = base
    if unknown := [key for key in overlay if keys.count(key) != 1]:
        raise ValueError(f"{where}: the base has no single {unknown[0]!r} to overlay")
    merged = [
        _merged(entry, overlay[key], f"{where}.{key}") if key in overlay else entry
        for key, entry in zip(keys, entries, strict=True)
    ]
    return dict(zip(keys, merged, strict=True)) if isinstance(base, dict) else merged


def _load(path: Path, database: str = "") -> object:
    text = path.read_text(encoding="utf-8").replace(_DATABASE_PLACEHOLDER, database)
    return yaml.safe_load(DEFAULT_NAMES.render(text))


def _served_file(path: Path, overlays: dict[str, object] | None = None) -> str:
    """The file as K sees it, with its overlay over it if overlays has one."""
    data = _load(path)
    if overlays is not None and path.name in overlays:
        data = _merged(data, overlays.pop(path.name), path.name)
    served = _served(data)
    body = yaml.safe_dump(served, sort_keys=False, width=1 << 30, allow_unicode=True)
    return f"# {path.name}\n{body.rstrip()}"


def _snowflake_overlays(names: SnowflakeNames) -> dict[str, object]:
    """The Snowflake overlay files by base file name, with the database filled in.

    Raises ``FileNotFoundError`` when the overlay folder is missing.
    """
    folder = REPO_KNOWLEDGE_DIR / SNOWFLAKE_OVERLAYS
    if not folder.is_dir():
        raise FileNotFoundError(f"no Snowflake knowledge overlays in {folder}")
    database = names.database.lower()
    return {path.name: _load(path, database) for path in sorted(folder.glob("*.yaml"))}


def knowledge_text(as_of: date, names: ResourceNames | SnowflakeNames) -> str:
    """Serve ordered YAML and reference files with their platform-specific values."""
    yaml_files = sorted(REPO_KNOWLEDGE_DIR.glob("*.yaml"))
    reference = sorted(REPO_KNOWLEDGE_DIR.glob("reference/*.json"))
    if not yaml_files or not reference:
        raise FileNotFoundError("Missing shared knowledge or reference files")
    overlays = _snowflake_overlays(names) if isinstance(names, SnowflakeNames) else {}
    text = "\n\n".join(_served_file(path, overlays) for path in yaml_files + reference)
    if overlays:
        raise ValueError(f"the Snowflake overlay {min(overlays)} has no base file")
    text = text.replace(AS_OF, as_of.isoformat())
    if isinstance(names, SnowflakeNames):
        return names.render(names.resources.physical(text))
    return names.physical(text)


def system_prompt(
    tools: tuple[BaseTool, ...],
    as_of: date,
    names: ResourceNames | SnowflakeNames,
    knowledge: str | None,
) -> str:
    """Build the system message directly from the ordered tools the model receives."""
    template = BASE_TEMPLATE
    if isinstance(names, SnowflakeNames):
        platforms = SNOWFLAKE_PLATFORMS.format(database=names.database.lower())
        template = template.replace(DATABRICKS_PLATFORMS, platforms)
    elif len(tools) == 1 and tools[0].name == "genie_ask":
        template = template.replace(SQL_TOOL_SENTENCE, GENIE_SENTENCE)
        template = template.replace(READ_ONLY_RULE, "")
    base = template.format(
        as_of=as_of.isoformat(), row_limit=ROW_LIMIT, timeout_s=TIMEOUT_S
    )
    paragraph = "\n".join(f"- {t.name}: {t.description}" for t in tools)
    text = base + paragraph
    if isinstance(names, SnowflakeNames):
        text = names.render(names.resources.physical(text))
    else:
        text = names.physical(text)
    if knowledge is not None:
        text += KNOWLEDGE_HEADER + knowledge
    return text + FINAL_ANSWER


def user_message(role: Role, question: str) -> str:
    """The first user turn: the requester's role and the question together."""
    return f"Requester role: {role.value}\n\nQuestion: {question}"
