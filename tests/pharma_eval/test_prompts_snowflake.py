"""The W and K prompts on both warehouses [snowflake.md steps 4.1 to 4.4]."""

from __future__ import annotations

import difflib
import re
from pathlib import Path

import pytest
import yaml

from pharma_eval.agent import prompts
from pharma_eval.agent.config import WarehouseSource
from pharma_eval.agent.prompts import knowledge_snapshot, knowledge_text, system_prompt
from pharma_eval.warehouse_names import SnowflakeNames
from pharma_semantic.shared.tool_contract import SNOWFLAKE_BASE_TOOL_SCHEMAS

SNAPSHOTS = Path(__file__).resolve().parents[1] / "fixtures" / "prompts"
DATABRICKS = WarehouseSource.DATABRICKS
SNOWFLAKE = WarehouseSource.SNOWFLAKE
DATABASE = "neo4j_field_semantic_pharma"
# Text no Snowflake prompt may hold, in any case.
DATABRICKS_TEXT = ("pharma_demo", "supply_demo", "unity catalog", "foreign catalog")
PLATFORM_WORDS = re.compile(r"databricks|fabric|unity|foreign|onelake|lakehouse", re.I)
# The K text lines each overlay may change, by the YAML key the line starts with.
CHANGED_KEYS = {
    "domain.yaml": ("definition:",),
    "join_paths.yaml": ("- fabric", "- databricks", "- snowflake", "description:",
                        "transform:"),
    "semantic_model.yaml": ("description:", "instructions:"),
    "metric_specs.yaml": ("source:",),
}  # fmt: skip


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "WAREHOUSE_SOURCE",
        "PHARMA_DBX_DATA_CATALOG",
        "PHARMA_DBX_SEMANTIC_CATALOG",
        "PHARMA_DBX_FOREIGN_CATALOG",
        "FABRIC_LAKEHOUSE_NAME",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SNOWFLAKE_DATABASE", DATABASE.upper())


def _sections(text: str) -> dict[str, str]:
    """The K text by file name."""
    parts = re.split(r"^# (\S+)\n", text, flags=re.M)[1:]
    return dict(zip(parts[::2], parts[1::2], strict=True))


@pytest.mark.parametrize("source", [DATABRICKS, SNOWFLAKE])
@pytest.mark.parametrize("prompt", ["warehouse", "knowledge"])
def test_prompt_matches_snapshot(prompt: str, source: WarehouseSource) -> None:
    snapshot = SNAPSHOTS / f"{source.value}_{prompt}.txt"
    assert system_prompt(prompt, warehouse_source=source) == snapshot.read_text(
        encoding="utf-8"
    )


@pytest.mark.parametrize("prompt", ["warehouse", "knowledge"])
def test_databricks_is_the_default(
    prompt: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    snapshot = (SNAPSHOTS / f"databricks_{prompt}.txt").read_text(encoding="utf-8")
    assert system_prompt(prompt) == snapshot
    monkeypatch.setenv("WAREHOUSE_SOURCE", "snowflake")
    assert system_prompt(prompt) != snapshot
    assert system_prompt(prompt, warehouse_source=DATABRICKS) == snapshot


@pytest.mark.parametrize("prompt", ["warehouse", "knowledge"])
def test_snowflake_prompt_holds_no_databricks_text(prompt: str) -> None:
    text = system_prompt(prompt, warehouse_source=SNOWFLAKE).lower()
    assert [t for t in DATABRICKS_TEXT if t in text] == []


def test_snowflake_tool_descriptions_hold_no_databricks_text() -> None:
    texts = [schema.description for schema in SNOWFLAKE_BASE_TOOL_SCHEMAS.values()]
    texts += [
        str(field.get("description", ""))
        for schema in SNOWFLAKE_BASE_TOOL_SCHEMAS.values()
        for field in schema.input_schema["properties"].values()
    ]
    found = [t for t in texts for word in DATABRICKS_TEXT if word in t.lower()]
    assert found == []
    assert "databricks" not in " ".join(texts).lower()


def test_snowflake_prompt_uses_snowflake_tool_descriptions() -> None:
    text = system_prompt("warehouse", warehouse_source=SNOWFLAKE)
    tools = text.split("Tools:\n", 1)[1].split("\n\nFinal answer:", 1)[0]
    assert tools.splitlines() == [
        f"- {name}: {schema.description}"
        for name, schema in SNOWFLAKE_BASE_TOOL_SCHEMAS.items()
    ]


def test_snowflake_text_differs_only_in_platform_facts() -> None:
    """Step 4.1: the same lines in the same order, apart from the platform block
    and the tool descriptions."""
    dbx = system_prompt("warehouse", warehouse_source=DATABRICKS).splitlines()
    snow = system_prompt("warehouse", warehouse_source=SNOWFLAKE).splitlines()
    assert len(dbx) == len(snow)
    changed = [i for i, (a, b) in enumerate(zip(dbx, snow, strict=True)) if a != b]
    block = range(dbx.index("Data platforms:") + 1, dbx.index("Rules:") - 1)
    tools = range(dbx.index("Tools:") + 1, dbx.index("Final answer:") - 1)
    assert set(block) <= set(changed) <= set(block) | set(tools)
    platforms = "\n".join(snow[i] for i in block)
    assert "Snowflake SQL" in platforms
    assert f"{DATABASE}.schema.table" in platforms
    assert f"{DATABASE}.supply.table" in platforms


def test_snowflake_text_names_the_configured_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SNOWFLAKE_DATABASE", "OTHER_DB")
    text = system_prompt("knowledge", warehouse_source=SNOWFLAKE)
    assert "other_db.core.product" in text
    assert DATABASE not in text.lower()


def test_knowledge_names_each_table_by_its_snowflake_name() -> None:
    """Step 4.2: every table the Databricks K text names, by its Snowflake name."""
    names = SnowflakeNames.from_env()
    dbx = knowledge_text(warehouse_source=DATABRICKS)
    tables = re.findall(r"(?:pharma_demo|supply_demo|SUPPLY_DEMO)\.\w+\.\w+", dbx)
    expected = {names.snowflake_name(t).lower() for t in tables}
    snow = knowledge_text(warehouse_source=SNOWFLAKE)
    assert set(re.findall(rf"{DATABASE}\.\w+\.\w+", snow)) == expected
    assert "core.product.prod_ndc11" in snow
    assert f"{DATABASE}.supply.material_ndc_xref.NDC" in snow


def test_snowflake_platforms_list_is_snowflake_only() -> None:
    section = _sections(knowledge_text(warehouse_source=SNOWFLAKE))["platforms.yaml"]
    platforms = yaml.safe_load(section)["platforms"]
    assert [p["name"] for p in platforms] == ["snowflake"]
    assert platforms[0]["namespace_prefix"] == DATABASE
    assert "supply" in platforms[0]["schemas"]


def test_snowflake_knowledge_describes_only_snowflake() -> None:
    """Step 4.3, less the kept historical values: the reference set key names and
    the prior decisions file."""
    sections = _sections(knowledge_text(warehouse_source=SNOWFLAKE))
    kept = sections.pop("prior_decisions.json")
    assert PLATFORM_WORDS.search(kept)
    sets = sections.pop("reference_sets.yaml")
    assert re.findall(r"(\w+):", sets) and "fabric_ndc:" in sets
    sets = sets.replace("fabric_ndc:", "").replace("databricks_ndc11:", "")
    found = [
        (name, line)
        for name, body in {**sections, "reference_sets.yaml": sets}.items()
        for line in body.splitlines()
        if PLATFORM_WORDS.search(line)
    ]
    assert found == []
    text = "\n".join(sections.values())
    assert "DATE_SUB" not in text
    assert "recursive CTEs work on Snowflake" in text


def test_snowflake_knowledge_differs_only_in_decided_lines() -> None:
    names = SnowflakeNames.from_env()
    dbx = _sections(names.render(knowledge_text(warehouse_source=DATABRICKS)))
    snow = _sections(knowledge_text(warehouse_source=SNOWFLAKE))
    assert list(dbx) == list(snow)
    for name in dbx:
        diff = [
            line
            for line in difflib.ndiff(dbx[name].splitlines(), snow[name].splitlines())
            if line[:1] in "+-" and line[:2] != "? "
        ]
        if name == "platforms.yaml":
            assert diff
        elif name in CHANGED_KEYS:
            assert diff
            for line in diff:
                assert line[2:].strip().startswith(CHANGED_KEYS[name]), (name, line)
        else:
            assert diff == [], name
    [source] = [line for line in snow["metric_specs.yaml"].splitlines()
                if "DATEADD" in line]  # fmt: skip
    assert "DATEADD(day, -28, DATE'2026-09-30')" in source


def test_knowledge_snapshot_follows_the_setting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dbx = knowledge_snapshot()
    snow = knowledge_snapshot(warehouse_source=SNOWFLAKE)
    assert dbx != snow
    monkeypatch.setenv("WAREHOUSE_SOURCE", "snowflake")
    assert knowledge_snapshot() == snow
    assert knowledge_snapshot(warehouse_source=DATABRICKS) == dbx


@pytest.mark.parametrize("prompt", ["neo4j", "genie", "databricks"])
def test_snowflake_refuses_a_databricks_only_prompt(prompt: str) -> None:
    with pytest.raises(ValueError, match="snowflake"):
        system_prompt(prompt, warehouse_source=SNOWFLAKE)


def _knowledge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, files: dict[str, str]
) -> None:
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    monkeypatch.setattr(prompts, "REPO_KNOWLEDGE_DIR", tmp_path)


def test_overlay_merges_by_key_and_entry_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = (
        "a: {b: 1, c: 2}\n"
        "paths: [{name: p1, x: 1, y: 1}, {id: p2, name: two, x: 2}]\n"
        "plain: [1, 2]\n"
    )
    overlay = "a: {c: 3}\npaths: {p2: {x: 9}}\nplain: [${SNOWFLAKE_DATABASE}]\n"
    _knowledge(tmp_path, monkeypatch, {"f.yaml": base, "snowflake/f.yaml": overlay})
    assert knowledge_text(warehouse_source=SNOWFLAKE) == (
        "# f.yaml\na:\n  b: 1\n  c: 3\npaths:\n- name: p1\n  x: 1\n  y: 1\n"
        f"- id: p2\n  name: two\n  x: 9\nplain:\n- {DATABASE}"
    )
    assert knowledge_text(warehouse_source=DATABRICKS) == (
        "# f.yaml\na:\n  b: 1\n  c: 2\npaths:\n- name: p1\n  x: 1\n  y: 1\n"
        "- id: p2\n  name: two\n  x: 2\nplain:\n- 1\n- 2"
    )


@pytest.mark.parametrize(
    ("files", "match"),
    [
        ({"f.yaml": "a: 1\n", "snowflake/f.yaml": "b: 1\n"}, "'b'"),
        ({"f.yaml": "p: [{id: x}]\n", "snowflake/f.yaml": "p: {y: {}}\n"}, "'y'"),
        ({"f.yaml": "a: 1\n", "snowflake/g.yaml": "a: 2\n"}, "g.yaml"),
        ({"f.yaml": "a: 1\n"}, "snowflake"),
    ],
)
def test_overlay_that_matches_nothing_raises(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    files: dict[str, str],
    match: str,
) -> None:
    _knowledge(tmp_path, monkeypatch, files)
    with pytest.raises((ValueError, FileNotFoundError), match=match):
        knowledge_text(warehouse_source=SNOWFLAKE)
