"""The B3 arms T and K: ids, K's knowledge text and fence, per-arm setup, dry run."""

from __future__ import annotations

import dataclasses
import json
from dataclasses import fields
from hashlib import sha256
from pathlib import Path

import jsonschema
import pytest
import yaml

from pharma_eval.agent.base_tools import BaseTools
from pharma_eval.agent.cli import _registries, run_needs
from pharma_eval.agent.cli import main as eval_main
from pharma_eval.agent.config import (
    Service,
    WarehouseSource,
    load_arms_config,
    load_harness_config,
)
from pharma_eval.agent.fakes import DryRunLLM, FakeSqlBackend, dry_run_catalog
from pharma_eval.agent.prompts import (
    FINAL_ANSWER,
    knowledge_snapshot,
    knowledge_text,
    system_prompt,
)
from pharma_eval.agent.registry import ToolContext, ToolRegistry
from pharma_eval.agent.runner import Runner, RunSpec
from pharma_eval.questions import load_questions
from pharma_eval.records import Arm, read_runs
from pharma_eval.warehouse.principals import load_principals
from pharma_semantic.shared.cli_common import DEFAULT_DEV_QUESTIONS
from pharma_semantic.shared.knowledge import REPO_KNOWLEDGE_DIR, load_knowledge
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.roles import Role

from .conftest import ROOT

SCHEMA = json.loads((ROOT / "contracts/results.schema.json").read_text())
PARITY = ROOT / "tests/pharma_semantic_databricks/knowledge_parity/item_parity.yaml"
ARMS_YAML = ROOT / "eval/config/arms.yaml"
SEMANTIC_SQL = "SELECT pharma_semantic.tools.check_policy('MARKET_ACCESS', 'x')"
D_LAYER = "sha256:d-layer"
KEYS = ("id", "name", "table")


def test_the_results_schema_names_every_arm() -> None:
    arm = SCHEMA["properties"]["arm"]
    assert arm["enum"] == [a.value for a in Arm] == ["W", "D", "N", "K", "G", "S"]
    assert all(f"{a.value} " in arm["description"] for a in Arm)


def _scalars(value: object) -> list[str]:
    """Every key and scalar in parsed YAML, as text."""
    if isinstance(value, dict):
        return [s for k, v in value.items() for s in (str(k), *_scalars(v))]
    if isinstance(value, list):
        return [s for v in value for s in _scalars(v)]
    return [str(value)]


def test_k_prompt_holds_only_the_served_knowledge() -> None:
    prompt, kb = system_prompt("knowledge"), load_knowledge(REPO_KNOWLEDGE_DIR)
    w_head = system_prompt("warehouse").removesuffix(FINAL_ANSWER)
    assert prompt.startswith(w_head) and prompt.endswith(FINAL_ANSWER)
    [note] = [p.implementation_note for p in kb.policies if p.implementation_note]
    assert all(s not in prompt for s in (note, "implementation_note", "auditor_flags"))
    files = knowledge_text().split("\n\n# ")
    hay = "\n".join(_scalars([yaml.safe_load(f.partition("\n")[2]) for f in files]))
    assert knowledge_text() in prompt
    main_text = yaml.safe_load(PARITY.read_text())["main_text"]
    kinds = [f.name for f in fields(kb) if f.name != "root"]
    items = [(k, i) for k in kinds for i in getattr(kb, k)]
    assert len(items) > 100
    for kind, item in items:
        key = [getattr(item, a) for a in KEYS if hasattr(item, a)][:1]
        text = getattr(item, main_text[kind])
        assert all(str(v) in hay for v in (*key, text) if v), (kind, key)
    digest = sha256(knowledge_text().encode()).hexdigest()
    assert knowledge_snapshot() == knowledge_snapshot() == f"sha256:{digest}"


def test_k_text_renders_the_metric_specs_as_of_date() -> None:
    """The metric specs' ${AS_OF} becomes the run's as-of date in K's text."""
    window = "DATE_SUB(DATE'2025-12-31', 28)"
    prompt = system_prompt("knowledge", "2025-12-31")
    assert "${AS_OF}" not in prompt and window in prompt
    assert window in knowledge_text("2025-12-31") and window not in knowledge_text()
    digest = sha256(knowledge_text("2025-12-31").encode()).hexdigest()
    assert knowledge_snapshot("2025-12-31") == f"sha256:{digest}"


@pytest.mark.parametrize("as_of", ["", "30/09/2026", "2026-13-01"])
def test_k_text_refuses_a_missing_or_non_iso_as_of_date(as_of: str) -> None:
    with pytest.raises(ValueError):
        knowledge_text(as_of)
    with pytest.raises(ValueError):
        knowledge_snapshot(as_of)


@pytest.mark.parametrize(
    "path", sorted(REPO_KNOWLEDGE_DIR.glob("reference/*.json")), ids=lambda p: p.name
)
def test_every_reference_file_reaches_k_after_the_yaml(path: Path) -> None:
    """Its header follows the last YAML file's, and its section is the whole file."""
    text, last_yaml = knowledge_text(), max(REPO_KNOWLEDGE_DIR.glob("*.yaml"))
    head, _, rest = text.partition(f"\n\n# {path.name}\n")
    assert f"# {last_yaml.name}\n" in head and text in system_prompt("knowledge")
    data = yaml.safe_load(rest.split("\n\n# ")[0])
    assert data == json.loads(path.read_text())


def test_k_run_sql_refuses_the_semantic_catalog(ctx: ToolContext) -> None:
    base = BaseTools(dry_run_catalog(), FakeSqlBackend(Platform.DATABRICKS))
    arms = load_arms_config(ARMS_YAML)
    registry = _registries(arms, [Arm.KNOWLEDGE], base, None)[Arm.KNOWLEDGE]
    out = registry.dispatch("run_sql", {"sql": SEMANTIC_SQL}, ctx)
    assert out.error == "permission denied: this agent cannot use pharma_semantic"


def test_per_arm_needs_and_layer_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SNOWFLAKE_DATABASE", "NEO4J_FIELD_SEMANTIC_PHARMA")
    arms = load_arms_config(ARMS_YAML)
    question = load_questions(ROOT / DEFAULT_DEV_QUESTIONS).questions[0]
    runner = Runner(
        results_dir=tmp_path,
        harness=load_harness_config(ROOT / "eval/config/harness.yaml"),
        arm_prompts={a: c.prompt for a, c in arms.items()},
        registries=dict.fromkeys(Arm, ToolRegistry()),
        principals=load_principals(ROOT / "eval/config/principals.yaml"),
        llm=DryRunLLM(),
        as_of="2025-12-31",  # not the default, so K must hash its own date
        layer_snapshot=D_LAYER,
    )
    one, every = frozenset({question.role}), frozenset(Role)
    sql, genie, neo = Service.DATABRICKS_SQL, Service.GENIE, Service.NEO4J
    expected = {
        Arm.WAREHOUSE: ({sql: every}, "none"),
        Arm.DATABRICKS: ({sql: every}, D_LAYER),
        Arm.NEO4J: ({sql: every, neo: one}, "none"),
        Arm.GENIE: ({sql: every, genie: one}, "none"),
        Arm.KNOWLEDGE: ({sql: every}, knowledge_snapshot("2025-12-31")),
        Arm.SNOWFLAKE: ({Service.SNOWFLAKE: one}, D_LAYER),
    }
    got = {}
    for arm in Arm:
        source = WarehouseSource.DATABRICKS
        if arm is Arm.SNOWFLAKE:
            source = WarehouseSource.SNOWFLAKE
        on_source = dataclasses.replace(runner, warehouse_source=source)
        got[arm] = (
            run_needs(arms, [arm], [question.role], source),
            on_source.run_one(RunSpec("b", arm, question, 1)).layer_snapshot,
        )
    gateway = {Service.AI_GATEWAY: frozenset[Role]()}
    assert got == {a: (gateway | n, s) for a, (n, s) in expected.items()}


@pytest.mark.parametrize(
    "harness", ["eval/config/harness.yaml", "eval/config/sonnet/harness.yaml"]
)
def test_dry_run_writes_a_valid_record_per_arm_and_model(
    harness: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(ROOT)
    argv = ["dry-run", "--results-dir", str(tmp_path), "--harness", harness]
    arms = [a for a in Arm if a is not Arm.SNOWFLAKE]  # the dry run is Databricks
    assert eval_main([*argv, "--arms", *arms]) == 0
    runs = tmp_path / "runs.jsonl"
    validator = jsonschema.Draft202012Validator(SCHEMA)
    for line in runs.read_text().splitlines():
        validator.validate(json.loads(line))
    model = load_harness_config(ROOT / harness).model
    assert [(r.arm, r.model) for r in read_runs(runs)] == [(a, model) for a in arms]
