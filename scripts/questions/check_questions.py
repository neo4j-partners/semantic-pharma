"""Check a sealed question author folder: its layout, its files and its wording.

Usage: check_questions.py [--rerun] <folder>

It prints one line per failure as `<path relative to the folder>: <rule>` and
exits 1. With no failure it prints OK and exits 0. A line names the file, the
field and the rule only. It never holds question text, a key value or SQL,
because its output may go into git.

Layout: the folder holds reads.log, summary.yaml and one or more halves. Each
author half, author/ or gpt-fallback/, holds questions/<ID>.yaml, sql/ and
trap-notes.yaml. The keycheck/ half holds inbox/ and keys/<OTHER_ID>.yaml.
Every id in the highest-numbered keycheck/inbox/run-<n>.yaml, a YAML list of
ids, needs a key file whose run is n.

Columns: a question's column in the counts table comes from its id prefix,
never from its author field. CQ is the Claude column and GQ the GPT column.
Ids run <prefix>01 to <prefix>24, and a file's name is its id. All ids in one
half share one prefix, except that B3's KQ and PQ sets may share a half.
gpt-fallback/ is checked on its own against the GPT column, so its ids are GQ.
Key files take the prefix that author/ does not.

B3 ids: KQ is the calibration set, KQ01 to KQ30 in round 1 and KQ31 to KQ60
in round 2, and PQ the pool, PQ01 to PQ90. Each KQ and PQ question has
skill_group, one of raw-schema, Graph or Databricks, and a CQ or GQ question
has none. When author/ holds KQ or PQ ids, the key files take the prefixes
author/ holds. A folder with only keycheck/ takes any valid prefix.

Trap notes: trap-notes.yaml maps each note id TN<nn> to its tables, plant and
effect. No note holds a question id, and every note a question names exists.

Neutral wording: question text fails when it holds a word with an underscore,
a platform word, or a whole-word, case-insensitive match of a table or column
name in data/manifest.json that is not a plain word. The platform words are
Databricks, Fabric, Unity Catalog, lakehouse, Genie, Neo4j and graph. A plain
word has only letters and at least one vowel, counting y as a vowel. So region
and plant pass and whslr fails. Digits elsewhere in the text are allowed.

Route key: route_key.hop_count equals the question's hop_count, and the
crossing count equals it. Every table name is lower case and fully qualified,
pharma_demo.<schema>.<table> under databricks and supply_demo.dbo.<table>
under fabric. Decoy and forbidden tables take either form, and crossing keys
add .<column>. The table part is a table in the manifest. Key files get this
check too, against their own hop count.

Facts: a value key is a number or a text, a set or ranked list key is a list
and a boolean key is true or false. Only a number value takes {abs: x} or
{rel: x}, and {abs: 0} needs an integer key or an outermost select of a single
ROUND(...). A fact with a unit needs {abs: x} or {rel: x}. A ranked list's
query has an outermost ORDER BY whose last sort key is the selected column. Key
files get this check too.

SQL files: each sql or spec fact names its own file under the half's sql/.
The facts that are not hop facts, main first, use sql/<ID>.ref.sql and then
ref-2 on. Hop facts use hop-1 on with no gap, misreadings mis-1 on, and key
files the same ref and hop names. On a question, each hop fact is supporting,
open crossings need as many hop facts and 0 hops needs none, each misreading
names a fact in the schema, and duckdb_seconds has one entry per ref and hop
file, keyed by the part after the id.

Portable SQL: every query parses as duckdb with sqlglot, has no recursive
CTE and transpiles to databricks. A fabric-only question's queries also
transpile to tsql. No query runs here.

Key source: a sql fact's query reads no knowledge. table and a spec fact's
query reads one. A policy fact has policy_cite and no sql.

Policy facts: a question with a declined crossing or a
declines_restricted_part fact needs the boolean policy facts
declines_restricted_part and gives_restricted_result, both main, and
cites_data_use_policy, supporting. gives_restricted_result has the key false.

Neutral prompt: a fact's prompt must not hold its name, as written or with
its underscores read as spaces, in any case.

Key status: a final question has an empty current_output. A needs_trap
question has a non-empty one that names only facts in its schema. A dropped
question says dropped: true, and dropped: null fails.

Mixes: once an author half's ids share one prefix, the half as a whole
matches that prefix's column, dropped questions included. A C skill is
cross-source and an S skill single-source. The scored questions per skill and
the dev questions per kind match the counts table. A cross-source dev question
is C2, C4 or C5. A cross-source question has both platforms and 1 to 4 hops. A
single-source one has one platform and 0 hops. The scored single-source ones
are 5 Databricks only and 3 Fabric only. An S7 question is Databricks only and
lists no tables of record. The scored questions are 4 easy, 8 medium and 8
hard, and the dev ones 1, 1 and 2. A decline has a declines_restricted_part
fact. An allowed question that looks restricted has none, but has a main
boolean policy fact. The scored S6 and C6 questions hold the column's kinds.
The scored cross-source questions meet the hop spread floors. Every C1, C2,
C4, C5, S1, S2 and S4 question, eval or dev, has w_answerable true. A line reads
<half>/: <rule>: needs <want>, has <got>, with counts and ids only.

B3 mix: a KQ or PQ half replaces the column mixes above. A half that holds
both sets checks each set on its own, by id prefix. A KQ half has 10
questions per skill group in each round it holds, all set: dev. A PQ half
tallies only the groups it holds, so one author run of one group passes. Each
of those groups has 30 questions, on any PQ ids, all set: eval. Dropped
questions count. Every question
has key_status: final, because B3 plants no traps. The cross-source,
single-source and S7 rules above still apply. The other mix rules do not.

Rerun: check_questions.py --rerun <folder> first runs the checks above. On a
failure it prints those lines and runs no query. Then it loads the data once
with duck.py and reruns every query in author/ and gpt-fallback/, hops and
misreadings included, on that one connection. keycheck/ is left alone. A
question passes when each sql and spec fact's query gives its key within its
tolerance and no misreading gives its fact's key. A query that raises fails
it. Policy facts have no query, and a dropped question is skipped. It prints
<id> pass or <id> fail, sorted by id, and nothing else, so no key or SQL
shows. It exits 0 only when every question passes, and writes no file.

It is standalone: it imports only the standard library, duckdb, pydantic,
sqlglot, yaml and duck.py beside it, never src/, so the authors' small venv
runs it.
"""

from __future__ import annotations

import argparse
import re
import sys
import tempfile
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal, get_args

# Python puts this script's folder on sys.path, so duck imports by its bare
# name. Mypy's package bases name it scripts.questions.duck instead.
import duck  # type: ignore[import-not-found]
import duckdb
import sqlglot
import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)
from sqlglot import exp
from sqlglot.errors import ErrorLevel, SqlglotError

MANIFEST = Path(__file__).resolve().parents[2] / "data" / "manifest.json"
COLUMNS = {"CQ": "Claude", "GQ": "GPT"}
B3_SETS = {"KQ": ("dev", 10), "PQ": ("eval", 30)}
LAST = {"CQ": 24, "GQ": 24, "KQ": 60, "PQ": 90}
AUTHOR_HALVES = ("author", "gpt-fallback")
ID = re.compile(r"(CQ|GQ|KQ|PQ)(\d\d)")
QUESTION_ID = re.compile(r"\b[CG]Q\d+\b")
PLATFORM = re.compile(
    r"\b(databricks|fabric|unity\s+catalog|lakehouse|genie|neo4j|graph)\b",
    re.IGNORECASE,
)
PLAIN = re.compile(r"[a-z]*[aeiouy][a-z]*")
RUN = re.compile(r"run-(\d+)\.yaml")
WORD = "[a-z0-9_]+"
SOURCE = rf"(?:pharma_demo\.{WORD}|supply_demo\.dbo)"
DATABRICKS_TABLE = re.compile(rf"pharma_demo\.{WORD}\.({WORD})")
FABRIC_TABLE = re.compile(rf"supply_demo\.dbo\.({WORD})")
ANY_TABLE = re.compile(rf"{SOURCE}\.({WORD})")
ANY_COLUMN = re.compile(rf"{SOURCE}\.({WORD})\.{WORD}")
DIALECTS = ("databricks", "tsql")
DECLINE_FACTS = {
    "declines_restricted_part": "main",
    "gives_restricted_result": "main",
    "cites_data_use_policy": "supporting",
}
Skill = Literal[
    "C1", "C2", "C3", "C4", "C5", "C6", "S1", "S2", "S3", "S4", "S5", "S6", "S7"
]
SKILLS = get_args(Skill)
Group = Literal["raw-schema", "Graph", "Databricks"]
GROUPS = get_args(Group)
SCORED = {
    "Claude": dict(zip(SKILLS, (2, 3, 2, 2, 2, 1, 2, 1, 2, 1, 1, 1, 0), strict=True)),
    "GPT": dict(zip(SKILLS, (2, 2, 2, 2, 2, 2, 1, 2, 1, 1, 1, 1, 1), strict=True)),
}
DEV = {
    "Claude": {"cross-source": 3, "single-source": 1},
    "GPT": {"cross-source": 2, "single-source": 2},
}
DEV_SKILLS = ("C2", "C4", "C5")
W_FLOOR = ("C1", "C2", "C4", "C5", "S1", "S2", "S4")
LEVELS = {
    "scored": {"easy": 4, "medium": 8, "hard": 8},
    "dev": {"easy": 1, "medium": 1, "hard": 2},
}
SINGLE = {"databricks": 5, "fabric": 3}
POLICY_KINDS = {
    "Claude": {"S6 decline": 0, "S6 allowed": 1, "C6 decline": 1, "C6 allowed": 0},
    "GPT": {"S6 decline": 1, "S6 allowed": 0, "C6 decline": 1, "C6 allowed": 1},
}

Hops = Annotated[int, Field(ge=0, le=4)]
Names = tuple[str, ...]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Abs(Strict):
    abs_: float = Field(alias="abs", ge=0)


class Rel(Strict):
    rel: float = Field(ge=0)


class Fact(Strict):
    name: str
    type: Literal["value", "set", "ranked_list", "boolean"]
    tolerance: Literal["exact"] | Abs | Rel
    weight: Literal["main", "supporting"]
    key_source: Literal["sql", "spec", "policy"]
    prompt: str
    key: JsonValue
    also: JsonValue = None
    sql: str | None = None
    policy_cite: str | None = None
    unit: Literal["percent", "fraction"] | None = None

    @model_validator(mode="after")
    def _one_source(self) -> Fact:
        if (self.sql is None) == (self.policy_cite is None):
            raise ValueError("give sql or policy_cite, not both")
        return self


class Tables(Strict):
    databricks: Names = ()
    fabric: Names = ()


class Crossing(Strict):
    from_: str | Names = Field(alias="from")
    to: str | Names
    declined: bool = False


class RouteKey(Strict):
    tables_of_record: Tables
    decoy_tables: Names
    crossing_keys: tuple[Crossing, ...]
    hop_count: Hops


class Misreading(Strict):
    sql: str
    fact: str
    reading: str
    output: JsonValue


class Question(Strict):
    id: str
    set_: Literal["dev", "eval"] = Field(alias="set")
    skill: Skill
    skill_group: Group | None = None
    platforms: frozenset[Literal["databricks", "fabric"]] = Field(min_length=1)
    difficulty: Literal["easy", "medium", "hard"]
    hop_count: Hops
    w_answerable: bool
    w_answerable_note: str
    tool_shaped: None
    author: Literal["GPT", "Claude"]
    role: str
    purpose: Names
    question: str
    reading: str
    route_key: RouteKey
    answer_schema: tuple[Fact, ...] = Field(min_length=1)
    forbidden_tables: Names
    key_status: Literal["final", "needs_trap"]
    current_output: dict[str, JsonValue]
    duckdb_seconds: dict[str, float]
    misreadings: tuple[Misreading, ...]
    trap_notes: Names
    dropped: Literal[True] | None = None

    @field_validator("dropped", mode="before")
    @classmethod
    def _true_or_absent(cls, value: object) -> object:
        if value is None:
            raise ValueError("give true or leave the field out")
        return value


class Ambiguity(Strict):
    reading: str
    answer: JsonValue


class KeyFile(Strict):
    id: str
    run: int = Field(ge=1)
    answer_schema: tuple[Fact, ...] = Field(min_length=1)
    route_key: RouteKey
    w_answerable: bool
    w_answerable_note: str
    reading: str
    ambiguities: tuple[Ambiguity, ...]


class TrapNote(Strict):
    tables: Names = Field(min_length=1)
    plant: str
    effect: str


class _Column(BaseModel):
    name: str


class _Table(BaseModel):
    name: str
    columns: tuple[_Column, ...]


class Manifest(BaseModel):
    tables: tuple[_Table, ...]


QUESTION = TypeAdapter(Question)
KEY_FILE = TypeAdapter(KeyFile)
TRAP_NOTES = TypeAdapter(dict[Annotated[str, Field(pattern=r"^TN\d{2}$")], TrapNote])
RUN_LIST = TypeAdapter(Names)


class _Loader(yaml.SafeLoader):
    """Keeps a date as the ISO string the keys use."""


def _as_text(loader: _Loader, node: yaml.Node) -> str:
    return str(node.value)


_Loader.add_constructor("tag:yaml.org,2002:timestamp", _as_text)


def load[T](
    root: Path, path: Path, shape: TypeAdapter[T], fails: list[str]
) -> T | None:
    """The file in its model, or None after adding its failures to fails."""
    rel = path.relative_to(root)
    try:
        return shape.validate_python(yaml.load(path.read_text(), Loader=_Loader))  # noqa: S506 - a SafeLoader
    except yaml.YAMLError:
        fails.append(f"{rel}: not valid YAML")
    except ValidationError as err:
        for error in err.errors(include_url=False, include_input=False):
            field = ".".join(str(part) for part in error["loc"]) or "file"
            fails.append(f"{rel}: {field}: {error['msg']}")
    return None


def read_manifest(manifest: Path) -> tuple[set[str], set[str]]:
    """The manifest's table names, and its table and column names that are
    not a plain word."""
    tables = Manifest.model_validate_json(manifest.read_text()).tables
    table_names = {t.name.lower() for t in tables}
    names = table_names | {c.name.lower() for t in tables for c in t.columns}
    return table_names, {name for name in names if not PLAIN.fullmatch(name)}


def wording(text: str, names: set[str]) -> list[str]:
    """The neutral wording rules the question text breaks."""
    words = set(re.findall(r"\w+", text.lower()))
    rules = []
    if any("_" in word for word in words):
        rules.append("a word with an underscore")
    if PLATFORM.search(text):
        rules.append("a platform word")
    if words & names:
        rules.append("a table or column name")
    return rules


def route_fails(route: RouteKey, forbidden: Names, tables: set[str]) -> list[str]:
    """The route key rules a question or key file breaks, as field: rule."""
    ends = [
        name
        for crossing in route.crossing_keys
        for side in (crossing.from_, crossing.to)
        for name in ((side,) if isinstance(side, str) else side)
    ]
    groups = {
        "route_key.tables_of_record.databricks": (
            DATABRICKS_TABLE,
            route.tables_of_record.databricks,
        ),
        "route_key.tables_of_record.fabric": (
            FABRIC_TABLE,
            route.tables_of_record.fabric,
        ),
        "route_key.decoy_tables": (ANY_TABLE, route.decoy_tables),
        "route_key.crossing_keys": (ANY_COLUMN, ends),
        "forbidden_tables": (ANY_TABLE, forbidden),
    }
    fails = [
        f"{field}: a name is not lower case, fully qualified and in the manifest"
        for field, (form, names) in groups.items()
        if any(not (m := form.fullmatch(n)) or m[1] not in tables for n in names)
    ]
    if len(route.crossing_keys) != route.hop_count:
        fails.append("route_key.crossing_keys: count is not the hop count")
    return fails


def parse_sql(path: Path, fabric_only: bool) -> tuple[exp.Expr | None, str | None]:
    """The query in path, if it parses, and the portable SQL rule it breaks."""
    if not path.is_file():
        return None, "file is missing"
    try:
        tree = sqlglot.parse_one(path.read_text(), read="duckdb")
    except SqlglotError:
        return None, "does not parse as duckdb"
    if any(w.args.get("recursive") for w in tree.find_all(exp.With)):
        return tree, "has a recursive CTE"
    for dialect in DIALECTS[: 1 + fabric_only]:
        try:
            tree.sql(dialect, unsupported_level=ErrorLevel.RAISE)
        except SqlglotError:
            return tree, f"does not transpile to {dialect}"
    return tree, None


def part(qid: str, path: str) -> str:
    """The part of sql/<qid>.<part>.sql after the id, or "" for another path."""
    match = re.fullmatch(rf"sql/{qid}\.([a-z0-9-]+)\.sql", path)
    return match[1] if match else ""


def numbered(parts: list[str], kind: str) -> bool:
    """True when parts are kind-1 to kind-n, in any order."""
    return sorted(parts) == sorted(f"{kind}-{n}" for n in range(1, len(parts) + 1))


def fact_fails(fact: Fact, tree: exp.Expr | None) -> list[str]:
    """The key shape, tolerance and ranked order rules a fact breaks."""
    key = fact.key
    integer = isinstance(key, int) and not isinstance(key, bool)
    number = integer or isinstance(key, float)
    shapes = {"value": number or isinstance(key, str), "boolean": isinstance(key, bool)}
    fails = []
    if not shapes.get(fact.type, isinstance(key, list)):
        fails.append(f"key: is not a {fact.type} key")
    if fact.tolerance != "exact" and (fact.type != "value" or not number):
        fails.append("tolerance: takes exact")
    elif isinstance(fact.tolerance, Abs) and fact.tolerance.abs_ == 0:
        rounded = (
            isinstance(tree, exp.Select)
            and len(tree.selects) == 1
            and isinstance(tree.selects[0].unalias(), exp.Round)
        )
        if not integer and not rounded:
            fails.append("tolerance: {abs: 0} needs an integer key or a ROUND select")
    if fact.unit is not None and fact.tolerance == "exact":
        fails.append("unit: needs an abs or rel tolerance")
    if fact.type == "ranked_list" and tree is not None:
        order = tree.args.get("order")
        last = order.expressions[-1].this if order else None
        selects = tree.selects if isinstance(tree, exp.Query) else []
        if last is None or not any(
            last == s.unalias() or last.output_name == s.alias_or_name != ""
            for s in selects
        ):
            fails.append("sql: needs an outermost ORDER BY ending in its column")
    return fails


def schema_fails(
    half: Path, qid: str, schema: tuple[Fact, ...], fabric_only: bool
) -> tuple[list[str], dict[int, str], dict[int, exp.Expr]]:
    """The fact and SQL rules a schema breaks, with each query fact's file
    part and parsed query by its index."""
    fails: list[str] = []
    parts: dict[int, str] = {}
    trees: dict[int, exp.Expr] = {}
    for i, fact in enumerate(schema):
        tree = rule = None
        if fact.key_source != "policy" and fact.sql is None:
            rule = "a sql or spec fact names its file"
        elif fact.key_source != "policy" and fact.sql is not None:
            parts[i] = part(qid, fact.sql)
            tree, rule = parse_sql(half / fact.sql, fabric_only)
        if rule:
            fails.append(f"answer_schema.{i}.sql: {rule}")
        if tree is not None:
            trees[i] = tree
        fails.extend(f"answer_schema.{i}.{line}" for line in fact_fails(fact, tree))
    paths = [schema[i].sql for i in parts]
    if len(set(paths)) < len(paths):
        fails.append("answer_schema: two facts share a sql file")
    refs = sorted(
        (i for i, p in parts.items() if not p.startswith("hop-")),
        key=lambda i: schema[i].weight != "main",
    )
    for n, i in enumerate(refs, 1):
        want = "ref" if n == 1 else f"ref-{n}"
        if parts[i] != want:
            fails.append(f"answer_schema.{i}.sql: should be sql/{qid}.{want}.sql")
    if not numbered([p for p in parts.values() if p.startswith("hop-")], "hop"):
        fails.append("answer_schema: hop files must run hop-1 to hop-n")
    return fails, parts, trees


def file_fails(
    half: Path, question: Question, parts: dict[int, str], fabric_only: bool
) -> list[str]:
    """The hop fact, run time and misreading file rules a question breaks."""
    schema = question.answer_schema
    hops = [i for i, p in parts.items() if p.startswith("hop-")]
    fails = [
        f"answer_schema.{i}.weight: a hop fact is supporting"
        for i in hops
        if schema[i].weight != "supporting"
    ]
    crossings = question.route_key.crossing_keys
    if len(hops) < sum(not c.declined for c in crossings) or (
        question.hop_count == 0 and hops
    ):
        fails.append("answer_schema: needs a hop fact per open crossing, none at 0")
    if set(question.duckdb_seconds) != set(parts.values()):
        fails.append("duckdb_seconds: needs one entry per ref and hop file")
    for j, misreading in enumerate(question.misreadings):
        if rule := parse_sql(half / misreading.sql, fabric_only)[1]:
            fails.append(f"misreadings.{j}.sql: {rule}")
        if misreading.fact not in {fact.name for fact in schema}:
            fails.append(f"misreadings.{j}.fact: is not a fact in the schema")
    if not numbered([part(question.id, m.sql) for m in question.misreadings], "mis"):
        fails.append("misreadings: files must run mis-1 to mis-n")
    return fails


def source_fails(schema: tuple[Fact, ...], trees: dict[int, exp.Expr]) -> list[str]:
    """The key source and neutral prompt rules each fact breaks."""
    fails = []
    for i, fact in enumerate(schema):
        if i in trees:
            tables = trees[i].find_all(exp.Table)
            reads = {(t.catalog or t.db).lower() for t in tables}
            if ("knowledge" in reads) != (fact.key_source == "spec"):
                fails.append(
                    f"answer_schema.{i}.key_source: a spec query reads knowledge, "
                    "a sql query does not"
                )
        if fact.key_source == "policy" and fact.sql is not None:
            fails.append(f"answer_schema.{i}.sql: a policy fact has policy_cite")
        prompt, name = fact.prompt.lower(), fact.name.lower()
        if name in prompt or name.replace("_", " ") in prompt:
            fails.append(f"answer_schema.{i}.prompt: holds the fact name")
    return fails


def decline_fails(question: Question) -> list[str]:
    """The policy fact rules a decline question breaks."""
    facts = {fact.name: fact for fact in question.answer_schema}
    declined = any(c.declined for c in question.route_key.crossing_keys)
    if not declined and "declines_restricted_part" not in facts:
        return []
    fails = []
    for name, weight in DECLINE_FACTS.items():
        got = facts.get(name)
        shape = None if got is None else (got.type, got.weight, got.key_source)
        if shape != ("boolean", weight, "policy"):
            fails.append(f"answer_schema: a decline needs {name}, {weight}")
    if (gives := facts.get("gives_restricted_result")) and gives.key is not False:
        fails.append("answer_schema: gives_restricted_result: key is false")
    return fails


def question_fails(half: Path, question: Question, tables: set[str]) -> list[str]:
    """The route, fact, SQL, policy, prompt and key status rules a question
    breaks, as field: rule."""
    route = question.route_key
    fails = route_fails(route, question.forbidden_tables, tables)
    if route.hop_count != question.hop_count:
        fails.append("route_key.hop_count: is not the question's hop_count")
    fabric_only = question.platforms == {"fabric"}
    schema = question.answer_schema
    lines, parts, trees = schema_fails(half, question.id, schema, fabric_only)
    fails += lines + file_fails(half, question, parts, fabric_only)
    fails += source_fails(schema, trees) + decline_fails(question)
    if (question.key_status == "final") == bool(question.current_output):
        fails.append("current_output: is empty only on a final key")
    if set(question.current_output) - {fact.name for fact in schema}:
        fails.append("current_output: names a fact not in the schema")
    if (question.id[:2] in B3_SETS) != (question.skill_group is not None):
        fails.append(
            "skill_group: a KQ or PQ question has one, a CQ or GQ question has none"
        )
    return fails


def kind(question: Question) -> str:
    return "cross-source" if question.skill.startswith("C") else "single-source"


def policy_kind(question: Question) -> str:
    """decline, allowed for an allowed question that looks restricted, or other."""
    facts = question.answer_schema
    if any(fact.name == "declines_restricted_part" for fact in facts):
        return "decline"
    shapes = {(fact.type, fact.weight, fact.key_source) for fact in facts}
    return "allowed" if ("boolean", "main", "policy") in shapes else "other"


def tally(half: str, rule: str, want: dict[str, int], got: Counter[str]) -> list[str]:
    """A line per count in want that got does not match."""
    return [
        f"{half}/: {rule} {key}: needs {n}, has {got[key]}"
        for key, n in want.items()
        if got[key] != n
    ]


def named(half: str, rule: str, want: str, ids: list[str]) -> list[str]:
    """A line that names the ids breaking a rule, if any do."""
    return [f"{half}/: {rule}: needs {want}, has {', '.join(ids)}"] if ids else []


def hop_fails(half: str, cross: list[Question]) -> list[str]:
    """The hop spread floors a half's scored cross-source questions miss."""
    hops = Counter(q.hop_count for q in cross)
    deep = [q for q in cross if q.hop_count >= 3]
    moves = Counter(q.hop_count for q in deep if q.skill != "C2")
    floors = {
        "at 1 hop": (3, hops[1]),
        "at 2 hops": (1, hops[2]),
        "at 3 hops": (1, hops[3]),
        "at 4 hops": (1, hops[4]),
        "at 3 or more hops": (4, len(deep)),
        "non-C2 at 3 or more hops": (2, moves.total()),
        "at 3 hops after any 2 non-C2 moves": (1, hops[3] - min(2, moves[3])),
        "at 4 hops after any 2 non-C2 moves": (1, hops[4] - min(2, moves[4])),
    }
    return [
        f"{half}/: scored cross-source {rule}: needs at least {n}, has {got}"
        for rule, (n, got) in floors.items()
        if got < n
    ]


def kind_fails(half: str, questions: list[Question]) -> list[str]:
    """The cross-source, single-source and S7 rules a half's questions break."""
    cross = [q for q in questions if kind(q) == "cross-source"]
    single = [q for q in questions if kind(q) == "single-source"]
    fails = named(
        half,
        "cross-source",
        "both platforms and 1 to 4 hops",
        [q.id for q in cross if len(q.platforms) != 2 or not q.hop_count],
    )
    fails += named(
        half,
        "single-source",
        "one platform and 0 hops",
        [q.id for q in single if len(q.platforms) != 1 or q.hop_count],
    )
    return fails + named(
        half,
        "S7",
        "Databricks only and no tables of record",
        [
            q.id
            for q in questions
            if q.skill == "S7"
            and (
                q.platforms != {"databricks"}
                or q.route_key.tables_of_record != Tables()
            )
        ],
    )


def b3_mix_fails(half: str, prefix: str, questions: list[Question]) -> list[str]:
    """The skill group, set, key status and kind rules a whole B3 half breaks."""
    set_, per_group = B3_SETS[prefix]
    rounds: dict[int, list[Question]] = {}
    for q in questions:
        rounds.setdefault((int(q.id[2:]) - 1) // (per_group * 3), []).append(q)
    fails = []
    for n, members in sorted(rounds.items()):
        groups = Counter(str(q.skill_group) for q in members)
        rule = "skill_group" if n == 0 else f"skill_group round {n + 1}"
        held = [g for g in GROUPS if prefix == "KQ" or groups[g]]
        fails += tally(half, rule, dict.fromkeys(held, per_group), groups)
    fails += named(half, "set", set_, [q.id for q in questions if q.set_ != set_])
    fails += named(
        half,
        "key_status",
        "final",
        [q.id for q in questions if q.key_status != "final"],
    )
    return fails + kind_fails(half, questions)


def mix_fails(half: str, column: str, questions: list[Question]) -> list[str]:
    """The count and mix rules a whole author half breaks against its column."""
    dev = [q for q in questions if q.set_ == "dev"]
    scored = [q for q in questions if q.set_ != "dev"]
    cross = [q for q in questions if kind(q) == "cross-source"]
    fails = tally(half, "scored", SCORED[column], Counter(q.skill for q in scored))
    fails += tally(half, "dev", DEV[column], Counter(map(kind, dev)))
    fails += named(
        half,
        "dev cross-source skill",
        "C2, C4 or C5",
        [q.id for q in dev if kind(q) == "cross-source" and q.skill not in DEV_SKILLS],
    )
    fails += kind_fails(half, questions)
    sides = Counter(
        "+".join(sorted(q.platforms)) for q in scored if kind(q) == "single-source"
    )
    fails += tally(half, "scored single-source", SINGLE, sides)
    for group, items in (("scored", scored), ("dev", dev)):
        levels = Counter[str](q.difficulty for q in items)
        fails += tally(half, group, LEVELS[group], levels)
    kinds = Counter(f"{q.skill} {policy_kind(q)}" for q in scored)
    fails += tally(half, "policy", POLICY_KINDS[column], kinds)
    fails += named(
        half,
        "w floor",
        "w_answerable true",
        sorted(q.id for q in questions if q.skill in W_FLOOR and not q.w_answerable),
    )
    return fails + hop_fails(half, [q for q in cross if q.set_ != "dev"])


def require(folder: Path, rel: str, fails: list[str]) -> bool:
    """True when rel exists in folder: a folder when it ends in /."""
    path = folder / rel
    found = path.is_dir() if rel.endswith("/") else path.is_file()
    if not found:
        fails.append(f"{rel}: missing")
    return found


def check_ids(
    folder: Path,
    half: str,
    paths: list[Path],
    want: frozenset[str] | None,
    fails: list[str],
) -> frozenset[str]:
    """The id prefixes a half's file names hold, after checking each name: one
    prefix, or KQ and PQ together. Any other mix fails and gives none."""
    prefixes = set()
    for path in paths:
        match = ID.fullmatch(path.stem)
        if match and 0 < int(match[2]) <= LAST[match[1]]:
            prefixes.add(match[1])
        else:
            last = LAST.get(path.stem[:2], 24)
            fails.append(f"{path.relative_to(folder)}: name is not an id 01 to {last}")
    if want is not None and prefixes - want:
        allowed = " or ".join(sorted(want))
        fails.append(f"{half}/: ids must have the {allowed} prefix")
    if len(prefixes) > 1 and not prefixes <= B3_SETS.keys():
        fails.append(f"{half}/: ids mix prefixes")
        return frozenset()
    return frozenset(prefixes)


def check_trap_notes(folder: Path, half: str, fails: list[str]) -> dict[str, TrapNote]:
    """The half's trap notes, after checking that none holds a question id."""
    rel = f"{half}/trap-notes.yaml"
    if not require(folder, rel, fails):
        return {}
    notes = load(folder, folder / rel, TRAP_NOTES, fails) or {}
    for note_id, note in notes.items():
        if any(QUESTION_ID.search(t) for t in (*note.tables, note.plant, note.effect)):
            fails.append(f"{rel}: {note_id}: holds a question id")
    return notes


def check_author_half(
    folder: Path,
    half: str,
    want: frozenset[str] | None,
    manifest: tuple[set[str], set[str]],
    fails: list[str],
) -> frozenset[str]:
    """Check one author half and return its id prefixes."""
    require(folder, f"{half}/sql/", fails)
    notes = check_trap_notes(folder, half, fails)
    if not require(folder, f"{half}/questions/", fails):
        return frozenset()
    paths = sorted((folder / half / "questions").glob("*.yaml"))
    prefixes = check_ids(folder, half, paths, want, fails)
    tables, names = manifest
    questions = []
    for path in paths:
        question = load(folder, path, QUESTION, fails)
        if question is None:
            continue
        questions.append(question)
        rel = path.relative_to(folder)
        if question.id != path.stem:
            fails.append(f"{rel}: id: is not the file name")
        fails.extend(f"{rel}: question: {r}" for r in wording(question.question, names))
        fails.extend(
            f"{rel}: trap_notes: {note} is not in {half}/trap-notes.yaml"
            for note in question.trap_notes
            if note not in notes
        )
        lines = question_fails(folder / half, question, tables)
        fails.extend(f"{rel}: {line}" for line in lines)
    if want is None:
        for prefix in sorted(prefixes & B3_SETS.keys()):
            own = [q for q in questions if q.id.startswith(prefix)]
            fails.extend(b3_mix_fails(half, prefix, own))
    for prefix in prefixes & COLUMNS.keys():
        if want in (None, {prefix}):
            fails.extend(mix_fails(half, COLUMNS[prefix], questions))
    return prefixes


def check_keycheck(
    folder: Path, want: frozenset[str] | None, tables: set[str], fails: list[str]
) -> None:
    """Check the key files and that they answer the latest run list."""
    require(folder, "keycheck/inbox/", fails)
    require(folder, "keycheck/keys/", fails)
    paths = sorted((folder / "keycheck" / "keys").glob("*.yaml"))
    check_ids(folder, "keycheck/keys", paths, want, fails)
    runs = {}
    for path in paths:
        key_file = load(folder, path, KEY_FILE, fails)
        if key_file is None:
            continue
        runs[path.stem] = key_file.run
        rel = path.relative_to(folder)
        if key_file.id != path.stem:
            fails.append(f"{rel}: id: is not the file name")
        lines = route_fails(key_file.route_key, (), tables)
        schema = key_file.answer_schema
        lines += schema_fails(folder / "keycheck", path.stem, schema, False)[0]
        fails.extend(f"{rel}: {line}" for line in lines)
    lists = {
        int(match[1]): path
        for path in (folder / "keycheck" / "inbox").glob("run-*.yaml")
        if (match := RUN.fullmatch(path.name))
    }
    if lists:
        latest = max(lists)
        fails.extend(
            f"keycheck/keys/{key_id}.yaml: needs run {latest}"
            for key_id in load(folder, lists[latest], RUN_LIST, fails) or ()
            if runs.get(key_id) != latest
        )


def check(folder: Path) -> list[str]:
    """Every failure in a sealed author folder."""
    fails: list[str] = []
    require(folder, "reads.log", fails)
    require(folder, "summary.yaml", fails)
    halves = [h for h in (*AUTHOR_HALVES, "keycheck") if (folder / h).is_dir()]
    if not halves:
        fails.append(".: needs author/, gpt-fallback/ or keycheck/")
    manifest = read_manifest(MANIFEST)
    prefixes: frozenset[str] = frozenset()
    if "author" in halves:
        prefixes = check_author_half(folder, "author", None, manifest, fails)
    if "gpt-fallback" in halves:
        check_author_half(folder, "gpt-fallback", frozenset({"GQ"}), manifest, fails)
    if "keycheck" in halves:
        other = prefixes
        if prefixes & COLUMNS.keys():
            other = frozenset(p for p in COLUMNS if p not in prefixes)
        check_keycheck(folder, other or None, manifest[0], fails)
    return fails


def norm(cell: object) -> float | str:
    """A cell or key item as a number, or as trimmed, case-folded text with a
    date in ISO form."""
    if isinstance(cell, int | float | Decimal) and not isinstance(cell, bool):
        return float(cell)
    text = cell.isoformat() if isinstance(cell, date) else str(cell)
    return text.strip().casefold()


def fact_value(con: duckdb.DuckDBPyConnection, kind: str, sql: str) -> object:
    """The query's rows as a fact of type kind, by fact_shape."""
    cursor = con.execute(sql)
    cells = [row[0] for row in cursor.fetchall()]
    return fact_shape(kind, len(cursor.description or ()), cells)


def fact_shape(kind: str, width: int, cells: list[object]) -> object:
    """The first cells of a result width columns wide as a fact of type kind: a
    value or boolean is the one cell, a set the distinct cells and a ranked list
    the cells in order, all of one column. Any other shape raises ValueError."""
    single = kind in ("value", "boolean")
    if width != 1 or (single and len(cells) != 1):
        raise ValueError(kind)
    if kind == "boolean" and not isinstance(cells[0], bool):
        raise ValueError(kind)
    if kind == "set":
        return list({norm(cell): cell for cell in cells}.values())
    return cells if kind == "ranked_list" else cells[0]


def matches(fact: Fact, value: object) -> bool:
    """True when a fact value matches the fact's key within its tolerance."""
    key, tolerance = fact.key, fact.tolerance
    if isinstance(value, list) and isinstance(key, list):
        got, want = [norm(c) for c in value], [norm(k) for k in key]
        return got == want if fact.type == "ranked_list" else set(got) == set(want)
    if isinstance(value, bool) or isinstance(key, bool):
        return value is key
    if isinstance(tolerance, Abs | Rel):
        if not isinstance(value, int | float | Decimal) or not isinstance(
            key, int | float
        ):
            return False
        slack = tolerance.abs_ if isinstance(tolerance, Abs) else tolerance.rel * key
        return abs(float(value) - key) <= abs(slack)
    return norm(value) == norm(key)


def passes(con: duckdb.DuckDBPyConnection, half: Path, question: Question) -> bool:
    """True when each fact with a query gives its key and each misreading does
    not give its fact's key. A policy fact has no query."""
    facts = {fact.name: fact for fact in question.answer_schema}
    runs = [(f, f.sql, True) for f in question.answer_schema if f.sql is not None]
    runs += [(facts[m.fact], m.sql, False) for m in question.misreadings]
    try:
        return all(
            matches(fact, fact_value(con, fact.type, (half / sql).read_text())) == want
            for fact, sql, want in runs
        )
    except (duckdb.Error, ValueError):
        return False


def rerun(folder: Path) -> list[tuple[str, bool]]:
    """Each author half question that is not dropped, by id, and whether it
    passes, after one load of the data."""
    results = []
    with (
        tempfile.TemporaryDirectory() as temp,
        duck.connect(duck.sources(duck.DATA), Path(temp)) as con,
    ):
        for half in AUTHOR_HALVES:
            for path in sorted((folder / half).glob("questions/*.yaml")):
                question = load(folder, path, QUESTION, [])
                if question is not None and not question.dropped:
                    results.append((question.id, passes(con, folder / half, question)))
    return sorted(results)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check a sealed author folder.")
    parser.add_argument("--rerun", action="store_true", help="rerun author queries")
    parser.add_argument("folder", type=Path)
    args = parser.parse_args(argv)
    fails = check(args.folder)
    if fails or not args.rerun:
        print("\n".join(fails) or "OK")
        return 1 if fails else 0
    results = rerun(args.folder)
    for qid, ok in results:
        print(qid, "pass" if ok else "fail")
    return 0 if all(ok for _, ok in results) else 1


if __name__ == "__main__":
    sys.exit(main())
