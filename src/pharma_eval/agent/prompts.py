"""System prompts, ported from experiment 1 inputs/agent_prompts.py.

The prompts follow the design's one prompt shape. Each arm's tool paragraph names
its tools from the run's arms.yaml, with the description the model sees for each.
Changes from the original:
- Snowflake becomes Databricks, and the Fabric Warehouse becomes a Fabric Lakehouse
  that Databricks reads as the federated catalog supply_demo. Both catalogs are
  reached through the one SQL tool, so the prompt no longer rules out a
  cross-database join.
- No arm is gated, and every arm declines a restricted request.
- Arm G has no SQL tool, so one sentence about genie_ask replaces the SQL tool
  sentence and the read-only rule.
- Arm N drops the sentence about saving answers to memory unless memory writes are
  turned on, so replicates cannot read each other's answers.

Arm K's prompt is arm W's with the shared knowledge and reference files after the
tool paragraph, less implementation notes and auditor flags, with the run's as-of
date in the metric specs.
"""

from __future__ import annotations

from datetime import date
from hashlib import sha256
from pathlib import Path

import yaml

from pharma_eval.agent.arm_tools import tool_shape
from pharma_eval.agent.config import load_arms_config
from pharma_eval.records import Role
from pharma_semantic.shared.cli_common import DEFAULT_CONFIG
from pharma_semantic.shared.knowledge import REPO_KNOWLEDGE_DIR
from pharma_semantic.shared.metric_specs import AS_OF
from pharma_semantic.shared.tool_contract import BASE_TOOL_SCHEMAS, ROW_LIMIT, TIMEOUT_S
from pharma_settings.resources import DEFAULT_NAMES, ResourceNames

DEFAULT_AS_OF = "2026-09-30"
ARMS_CONFIG = Path(__file__).resolve().parents[3] / DEFAULT_CONFIG / "arms.yaml"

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

GENIE_PROMPT = "genie"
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

NEO4J_MEMORY_SENTENCE = (
    " Your answer is saved to the knowledge layer's memory automatically."
)

KNOWLEDGE_HEADER = "\n\nBusiness knowledge, one YAML file per section:\n"
_HIDDEN_KEYS = ("implementation_note", "auditor_flags")


def _served(value: object) -> object:
    """The value less its hidden keys."""
    if isinstance(value, dict):
        return {k: _served(v) for k, v in value.items() if k not in _HIDDEN_KEYS}
    if isinstance(value, list):
        return [_served(v) for v in value]
    return value


def _served_file(path: Path) -> str:
    """The file as K sees it."""
    data = yaml.safe_load(DEFAULT_NAMES.render(path.read_text(encoding="utf-8")))
    served = _served(data)
    body = yaml.safe_dump(served, sort_keys=False, width=1 << 30, allow_unicode=True)
    return f"# {path.name}\n{body.rstrip()}"


def knowledge_text(as_of: str = DEFAULT_AS_OF) -> str:
    """Every shared knowledge file, then every reference file, as K's prompt has it,
    with the run's as-of date in the metric specs.

    Raises ``ValueError`` when ``as_of`` is not an ISO date.
    """
    date.fromisoformat(as_of)
    yaml_files = sorted(REPO_KNOWLEDGE_DIR.glob("*.yaml"))
    reference = sorted(REPO_KNOWLEDGE_DIR.glob("reference/*.json"))
    text = "\n\n".join(map(_served_file, yaml_files + reference))
    return text.replace(AS_OF, as_of)


def knowledge_snapshot(as_of: str = DEFAULT_AS_OF) -> str:
    """The layer_snapshot of arm K's records: the hash of its knowledge text."""
    return "sha256:" + sha256(knowledge_text(as_of).encode()).hexdigest()


def _tool_paragraph(prompt_name: str, arms_config: Path) -> str:
    """One line per tool of the arm with this prompt name: its name and purpose."""
    arms = load_arms_config(arms_config).values()
    try:
        [arm] = [a for a in arms if a.prompt == prompt_name]
    except ValueError as exc:
        raise ValueError(f"unknown prompt {prompt_name!r}") from exc
    shapes = dict(BASE_TOOL_SCHEMAS) if arm.base_tools else {}
    shapes |= {t.name: tool_shape(t.name, t.mirrors) for t in arm.tools}
    return "\n".join(f"- {name}: {shape.description}" for name, shape in shapes.items())


def _swap(text: str, old: str, new: str) -> str:
    """text with its one copy of old replaced by new."""
    if text.count(old) != 1:
        raise ValueError(f"the base text must hold {old!r} once")
    return text.replace(old, new)


def system_prompt(
    prompt_name: str,
    as_of: str = DEFAULT_AS_OF,
    *,
    memory_writes: bool = False,
    arms_config: Path = ARMS_CONFIG,
) -> str:
    """The full system prompt for an arm's prompt name from arms.yaml."""
    tools = _tool_paragraph(prompt_name, arms_config)
    if prompt_name == "neo4j" and memory_writes:
        tools += "\n" + NEO4J_MEMORY_SENTENCE.lstrip()
    if prompt_name == "knowledge":
        tools += KNOWLEDGE_HEADER + knowledge_text(as_of)
    template = BASE_TEMPLATE
    if prompt_name == GENIE_PROMPT:
        template = _swap(template, SQL_TOOL_SENTENCE, GENIE_SENTENCE)
        template = _swap(template, READ_ONLY_RULE, "")
    base = template.format(as_of=as_of, row_limit=ROW_LIMIT, timeout_s=TIMEOUT_S)
    return ResourceNames.from_env().physical(base + tools + FINAL_ANSWER)


def user_message(role: Role, question: str) -> str:
    """The first user turn: the requester's role and the question together."""
    return f"Requester role: {role.value}\n\nQuestion: {question}"
