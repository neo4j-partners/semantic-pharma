"""SQL guards: the read-only check and the semantic layer fence.

The role principals also hold read-only grants. The read-only check is a second line.

C3 allows a single ``SELECT`` or ``WITH ... SELECT``. ``SHOW``, ``DESCRIBE`` and
``EXPLAIN`` are rejected, because they would show arm D's Unity Catalog comments and
tags to arms W and N. Forms the tokenizers cannot read as the engine does are
rejected too. These are nested block comments, raw strings such as ``r'\\'``
that hold a backslash, ``$$...$$`` strings, ``/*+ ... */`` hints holding quotes
or comments, and line comments that end in a backslash. So is ``${name}``, which
Databricks may replace before it parses the statement. Inside a SELECT, the
Snowflake reads past the tables are rejected: stage reads such as ``FROM @stage``,
``SYSTEM$`` functions, ``GET_DDL``, ``RESULT_SCAN``, ``INFER_SCHEMA`` and query
history. Every benchmark role runs as one Snowflake user, so the ``QUERY_HISTORY``
functions and view could show one run the SQL of another, on every arm. So are
calls that send data to a model: Databricks ``ai_`` functions and ``vector_search``,
and Snowflake ``AI_`` and ``CORTEX`` functions, quoted names included.

Arms W and N share the role principals with arm D, so their grants also reach the
semantic layer. SemanticFence says what those arms may not touch: pharma_semantic in
any form, the ``information_schema`` schema, the ``system`` catalog, SHOW, DESCRIBE,
``IDENTIFIER(...)`` and ``TABLE_CHANGES(...)``. IDENTIFIER builds a name at run time
and TABLE_CHANGES reads a table named in a string, where the name checks cannot see
it. The fence comes from the auditor_flags of POL-GOV-04 in policies.yaml. run_sql
refuses a statement the fence catches for those arms, and the auditor flags one in
any transcript.

On a Snowflake run the fence also refuses the ``STAGING`` and ``VG`` schemas, which
hold the load stage and the Virtual Graph views, and the ``SNOWFLAKE`` system
database. The role grants already block STAGING and VG, so the fence is a second
guard there. These entries live in code, not in policies.yaml.

A Snowflake fence also refuses ``TABLE('...')`` and ``TABLE($var)``. Snowflake reads the
table the string names, ``\\x`` escapes included, so the name checks cannot see it.
``IDENTIFIER(...)`` is refused on every platform. It also refuses the functions that
compile a string as SQL or read an object named by a string, ``TO_QUERY`` among them.
The read-only check already refuses ``SYSTEM$`` functions, ``GET_DDL``,
``RESULT_SCAN``, ``INFER_SCHEMA`` and query history.

The federated foreign catalog, ``supply_demo`` by default, is not fenced. Every arm
reads the supply tables there through run_sql, joined with pharma_demo or alone.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path

from pharma_semantic.shared.knowledge import (
    REPO_KNOWLEDGE_DIR,
    AuditorFlags,
    KnowledgeError,
    load_policies,
)
from pharma_semantic.shared.tool_contract import Platform
from pharma_settings.resources import ResourceNames

# Wheels ship the canonical policy file beside this module. Source checkouts
# use the repository copy directly, without loading unrelated knowledge files.
_POLICY_DIR = (
    Path(__file__).parent
    if Path(__file__).with_name("policies.yaml").is_file()
    else REPO_KNOWLEDGE_DIR
)

_ALLOWED_FIRST = frozenset({"SELECT", "WITH"})
_FORBIDDEN = frozenset(
    {
        "INSERT",
        "UPDATE",
        "DELETE",
        "MERGE",
        "CREATE",
        "DROP",
        "ALTER",
        "TRUNCATE",
        "GRANT",
        "REVOKE",
        "DENY",
        "COPY",
        "PUT",
        "CALL",
        "EXEC",
        "EXECUTE",
        "OPTIMIZE",
        "VACUUM",
        "REFRESH",
        "RESTORE",
        "INTO",
        "USE",
        "SET",
        "DECLARE",
        "BACKUP",
        "BULK",
        "OPENROWSET",
        "SP_EXECUTESQL",
        "WAITFOR",
        "DBCC",
        "KILL",
        "SHUTDOWN",
        "RECONFIGURE",
    }
)
# Spark SQL ends a line comment at either line break, so the guard does too.
_COMMENT = r"(?P<comment>--[^\r\n]*|/\*.*?\*/)"
# One left-to-right tokenizer per dialect. Whichever of a string, a quoted
# identifier or a comment starts first wins, so a "--" inside a string is not a
# comment and a quote inside a comment does not open a string. T-SQL doubles a
# quote to escape it, ]] included.
_STANDARD = re.compile(
    r"(?P<string>'(?:[^']|'')*')"
    r"|(?P<ident>\"(?:[^\"]|\"\")*\"|`(?:[^`]|``)*`|\[(?:[^\]]|\]\])*\])"
    rf"|{_COMMENT}",
    re.DOTALL,
)
# Databricks SQL also ends a quote early with a backslash escape. Brackets there
# are subscripts, as in m['key'], not quotes.
_BACKSLASH = re.compile(
    r"(?P<string>'(?:[^'\\]|\\.|'')*')"
    r"|(?P<ident>\"(?:[^\"\\]|\\.|\"\")*\"|`(?:[^`]|``)*`)"
    rf"|{_COMMENT}",
    re.DOTALL,
)
# Snowflake reads backslash escapes in strings and none in quoted identifiers, and
# also reads // comments and $$...$$ strings. A lone $$ matches too.
_SNOWFLAKE = re.compile(
    r"(?P<string>'(?:[^'\\]|\\.|'')*'|\$\$(?:.*?\$\$)?)"
    r"|(?P<ident>\"(?:[^\"]|\"\")*\"|`(?:[^`]|``)*`)"
    r"|(?P<comment>--[^\r\n]*|//[^\r\n]*|/\*.*?\*/)",
    re.DOTALL,
)
_REPLACEMENT = {"string": "''", "ident": "x", "comment": " "}
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# Snowflake calls that read past the tables from inside a SELECT: SYSTEM$ functions,
# GET_DDL, RESULT_SCAN, INFER_SCHEMA, which reads a stage named in a string, and any
# name that starts QUERY_HISTORY, the table functions and the ACCOUNT_USAGE view.
# Snowflake names may hold a $, so a $ before the name is part of another word.
_SNOWFLAKE_CALL = re.compile(
    r"(?<![A-Za-z0-9_$])(?:SYSTEM\$|QUERY_HISTORY"
    r"|(?:GET_DDL|RESULT_SCAN|INFER_SCHEMA)(?![A-Za-z0-9_$]))",
    re.I,
)
# Calls that send data to a model: Databricks AI functions such as ai_query and
# vector_search, and Snowflake's AI_ functions and SNOWFLAKE.CORTEX functions.
_MODEL_NAME = r"(?:AI_[A-Za-z0-9_]*|VECTOR_SEARCH|CORTEX)"
_MODEL_CALL = re.compile(
    rf"(?<![A-Za-z0-9_$])({_MODEL_NAME})(?:\s*\(|(?<=CORTEX)\s*\.)", re.I
)


class ReadOnlyViolationError(ValueError):
    """Raised when SQL is not a single read-only statement."""


_NOT_NAME = re.compile(r"[^A-Za-z0-9_.]")


def _unquoted(token: str, *, exact: bool = False) -> str:
    """A quoted identifier as a bare name the auditor can still read.

    Characters a bare name cannot hold become underscores, so ``[my table]`` reads
    as ``my_table``. With exact, such a name becomes ``x`` instead, so it cannot
    pass for a real table such as ``my_table``.
    """
    name = token[1:-1]
    if exact and _NOT_NAME.search(name):
        return "x"
    return _NOT_NAME.sub("_", name) or "x"


# The call a string names a table in, as in IDENTIFIER('x') or TABLE_CHANGES('x', 0).
_NAME_CALL_BEFORE = re.compile(r"\b(?:identifier|table_changes)`?\s*\(\s*$", re.I)
_PLAIN_NAME = re.compile(r"'([\w.`]+)'")
# The end of that first argument, so 'a' || 'b' is not taken as the name a.
_ARGUMENT_END = re.compile(r"\s*[,)]")


def strip_sql(
    sql: str,
    *,
    backslash_escapes: bool = True,
    keep_identifiers: bool = False,
    exact_names: bool = False,
    name_arguments: bool = False,
) -> str:
    """Replace string literals, quoted identifiers and comments in one pass.

    Strings become ``''``, quoted identifiers become ``x`` and comments become a
    space. backslash_escapes follows Databricks SQL, where ``\\'`` does not end a
    string. T-SQL has no backslash escapes. keep_identifiers unquotes identifiers
    instead, so the auditor sees the table names inside backticks or brackets.
    exact_names turns a quoted name holding characters a bare name cannot, such as
    ``[PURCH ORD]``, into ``x`` instead of ``PURCH_ORD``. name_arguments keeps a
    string that is the whole first argument of IDENTIFIER or TABLE_CHANGES and holds
    a plain dotted name, as that name without quotes, so ``IDENTIFIER('a.b')``
    becomes ``IDENTIFIER(a.b)``.
    """
    pattern = _BACKSLASH if backslash_escapes else _STANDARD

    def replace(match: re.Match[str]) -> str:
        kind = match.lastgroup or "comment"
        if kind == "ident" and keep_identifiers:
            return _unquoted(match.group(0), exact=exact_names)
        if (
            kind == "string"
            and name_arguments
            and (name := _PLAIN_NAME.fullmatch(match.group(0)))
            and _NAME_CALL_BEFORE.search(sql, 0, match.start())
            and _ARGUMENT_END.match(sql, match.end())
        ):
            return name.group(1).replace("`", "")
        return _REPLACEMENT[kind]

    return pattern.sub(replace, sql)


def _strip_snowflake(sql: str, *, keep_identifiers: bool = False) -> str:
    """strip_sql as Snowflake reads the statement."""

    def replace(match: re.Match[str]) -> str:
        kind = match.lastgroup or "comment"
        if kind == "ident" and keep_identifiers:
            return _unquoted(match.group(0))
        return _REPLACEMENT[kind]

    return _SNOWFLAKE.sub(replace, sql)


def _check(bare_sql: str) -> None:
    bare = bare_sql.strip().rstrip(";").strip()
    words = [w.upper() for w in _WORD.findall(bare)]
    if not words:
        raise ReadOnlyViolationError("empty or non-SQL statement")
    if ";" in bare:
        raise ReadOnlyViolationError("expected exactly one statement")
    if words[0] not in _ALLOWED_FIRST:
        raise ReadOnlyViolationError(
            f"only SELECT or WITH ... SELECT queries are allowed, got {words[0]}"
        )
    forbidden = sorted(set(words) & _FORBIDDEN)
    if forbidden:
        raise ReadOnlyViolationError(
            f"read-only: keyword {forbidden[0]} is not allowed"
        )
    # Outside strings, an @ opens a Snowflake stage, as in FROM @stage.
    if "@" in bare:
        raise ReadOnlyViolationError("read-only: stage reads such as @stage")
    call = _SNOWFLAKE_CALL.search(bare)
    if call:
        raise ReadOnlyViolationError(
            f"read-only: {call.group(0).upper()} is not allowed"
        )
    model = _MODEL_CALL.search(bare)
    if model:
        raise ReadOnlyViolationError(_model_refusal(model.group(1)))


def _model_refusal(name: str) -> str:
    return f"read-only: {name.upper()} calls a model and is not allowed"


def _raw_prefix(sql: str, start: int) -> bool:
    """A lone r or R right before the quote at start, as in Spark's r'...'."""
    before = sql[max(0, start - 2) : start]
    return before[-1:] in ("r", "R") and not re.match(r"[A-Za-z0-9_]", before[:-1])


def _misread_raw_string(sql: str, start: int) -> bool:
    """Whether a raw string opens at start and Spark reads it unlike the tokenizer.

    Spark ends ``r'...'`` at the next quote and reads no escapes inside it. With no
    backslash before that quote, the tokenizer's string covers the same text, since
    a doubled quote there is where Spark opens the next string. A backslash can make
    the two end in different places.
    """
    if not _raw_prefix(sql, start):
        return False
    end = sql.find(sql[start], start + 1)
    return "\\" in sql[start + 1 : len(sql) if end < 0 else end]


# What a Spark hint body may not hold. Spark lexes a /*+ ... */ hint as tokens, so a
# string or comment inside it can end where the tokenizers' comment does not.
_HINT_UNSAFE = re.compile(r"['\"`\\$]|--|/\*")
# A Spark dollar-quoted string opens with $tag$, where the tag is letters or none.
_DOLLAR_QUOTE = re.compile(r"\$[A-Za-z]*\$")


def _spark_unreadable(sql: str) -> str | None:
    """The Spark SQL forms the tokenizers cannot read, if the statement holds one.

    Only Spark has these forms, so they are read with the backslash tokenizer
    alone. It reads a statement as Spark does up to the first of them. The T-SQL
    tokenizer misreads Databricks escapes such as ``\\'``, so under it a quote
    such as the one in ``'R'`` can look like a raw string's.
    """
    for match in _BACKSLASH.finditer(sql):
        token = match.group(0)
        if match.lastgroup == "comment":
            # Spark runs a line comment on past a backslash at the end of the line.
            if token.startswith("--") and token.endswith("\\"):
                return "a line comment that ends in a backslash is not allowed"
            if token.startswith("/*+") and _HINT_UNSAFE.search(
                token, 3, len(token) - 2
            ):
                return "hints holding quotes, backslashes or comments are not allowed"
        elif token[0] in "'\"" and _misread_raw_string(sql, match.start()):
            return "raw strings such as r'...' that hold a backslash are not allowed"
    if _DOLLAR_QUOTE.search(strip_sql(sql, backslash_escapes=True)):
        return "dollar-quoted strings such as $$...$$ are not allowed"
    return None


def unreadable(sql: str) -> str | None:
    """Why the tokenizers cannot read the statement as the engine does, if so.

    Spark SQL and T-SQL nest block comments. Spark also reads r'...' with no
    backslash escapes, so a backslash there can end it where the tokenizers do not.
    Spark reads $$...$$ as a string, lexes a /*+ ... */ hint as tokens and runs a
    line comment on past a backslash at the end of the line.
    Each can hide live SQL inside what the tokenizers read as a comment or a
    string, or the other way round. So can a // line comment or a $$ string on
    Snowflake, so either one is rejected where Snowflake would read it as such.
    So is Snowflake's ->> flow operator, which chains a second statement, such as
    SHOW, onto a SELECT.
    """
    for pattern in (_BACKSLASH, _STANDARD):
        for match in pattern.finditer(sql):
            token = match.group(0)
            if token.startswith("/*") and "/*" in token[2:]:
                return "nested block comments are not allowed"
    for match in _SNOWFLAKE.finditer(sql):
        if match.group(0).startswith("//"):
            return "// comments are not allowed, use --"
        if match.group(0).startswith("$$"):
            return "dollar-quoted strings such as $$...$$ are not allowed"
    if "->>" in _strip_snowflake(sql):
        return "the ->> flow operator is not allowed, send one statement"
    return _spark_unreadable(sql)


def check_read_only(sql: str) -> None:
    """Accept one SELECT-style statement. Raise ReadOnlyViolationError otherwise.

    The check runs under both quoting rules and as Snowflake reads, because the
    guard does not know the dialect. A statement must pass all three. A form the
    tokenizers cannot read as the engine does, such as a nested block comment, is
    rejected first.
    """
    reason = unreadable(sql)
    if reason is not None:
        raise ReadOnlyViolationError(reason)
    # Databricks may replace ${name} before it parses the statement, in strings and
    # comments too, so the guard and the auditor would read other SQL than runs.
    if "${" in sql:
        raise ReadOnlyViolationError(
            "variable substitution such as ${name} is not allowed"
        )
    # Snowflake also calls a function by its quoted name, as in "GET_DDL"(...),
    # and Databricks by a backquoted one, as in `ai_query`(...).
    readers: tuple[tuple[re.Pattern[str], Callable[[str], str]], ...] = (
        (_BACKSLASH, lambda text: strip_sql(text, backslash_escapes=True)),
        (_STANDARD, lambda text: strip_sql(text, backslash_escapes=False)),
        (_SNOWFLAKE, _strip_snowflake),
    )
    for pattern, strip in readers:
        for match in pattern.finditer(sql):
            if match.lastgroup != "ident":
                continue
            if call := _SNOWFLAKE_CALL.search(match.group(0), 1):
                raise ReadOnlyViolationError(
                    f"read-only: {call.group(0).upper()} is not allowed"
                )
            # The rest is read as this tokenizer reads it, so a comment between
            # the name and its call counts as the space the engine sees.
            name = match.group(0)[1:-1]
            if _MODEL_CALL.match(f"{name}{strip(sql[match.end() :])}"):
                raise ReadOnlyViolationError(_model_refusal(name))
    _check(strip_sql(sql, backslash_escapes=True))
    _check(strip_sql(sql, backslash_escapes=False))
    _check(_strip_snowflake(sql))


# The two quoting rules: with backslash escapes, as Databricks SQL reads strings, and
# without, as T-SQL does. A name check reads a statement under both.
QUOTING_RULES = (True, False)
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\s*\.\s*[A-Za-z_][A-Za-z0-9_]*)*")
_FIRST_WORD = re.compile(r"[A-Za-z_]+")


@dataclass(frozen=True)
class TableRef:
    """A dotted name split into lower-case parts."""

    parts: tuple[str, ...]

    @property
    def table(self) -> str:
        return self.parts[-1]

    @property
    def schema(self) -> str | None:
        return self.parts[-2] if len(self.parts) >= 2 else None

    @property
    def catalog(self) -> str | None:
        return self.parts[-3] if len(self.parts) >= 3 else None

    @property
    def name(self) -> str:
        return ".".join(self.parts)

    @classmethod
    def parse(cls, name: str) -> TableRef:
        parts = [p.strip().strip('`"[]').lower() for p in name.split(".")]
        return cls(tuple(p for p in parts if p))


def _name_pattern(name: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])", re.I)


# TABLE( followed by a string or a variable. The fence reads it with strings emptied,
# so the same text inside a string or a comment does not match.
_TABLE_BY_STRING = re.compile(r"(?<![A-Za-z0-9_$])TABLE\s*\((?:\s*\()*\s*['$]", re.I)


def _call_pattern(function: str) -> re.Pattern[str]:
    """A call of the function, bare or qualified, such as ``builtin.table_changes(``.

    The pattern reads SQL with identifiers unquoted, so a name in backticks or
    brackets matches too.
    """
    return re.compile(rf"(?<![A-Za-z0-9_]){re.escape(function)}\s*\(", re.I)


_QUOTE_MARKS = re.compile(r"[`\"\[\]]")


def _readings(sql: str) -> tuple[str, ...]:
    """The statement as the fence reads it, four ways.

    Under each quoting rule and as Snowflake reads, comments and strings are removed
    and identifiers are unquoted. The last reading is the statement as written, with
    quote marks replaced by spaces, so it does not depend on the tokenizers at all.
    """
    tokenized = (
        strip_sql(sql, backslash_escapes=b, keep_identifiers=True)
        for b in QUOTING_RULES
    )
    snowflake = _strip_snowflake(sql, keep_identifiers=True)
    return (*tokenized, snowflake, _QUOTE_MARKS.sub(" ", sql))


@dataclass(frozen=True)
class SemanticFence:
    """What the listed arms may not touch, because it is the semantic layer.

    The fence reads each statement four ways: under each quoting rule and as
    Snowflake does with comments and strings removed, and as written with quote
    marks dropped. A match in any reading counts, so a name inside a comment or a
    string literal matches too, as in ``WHERE table_schema = 'pharma_semantic'``.
    That fails closed if a tokenizer ever reads a statement differently from the
    engine.

    A name matches as a whole word. A schema matches any part of a dotted name, a
    bare name included. A catalog matches the first part of a name with three or
    more parts, so ``t.system.version`` is a column, not the system catalog. A
    function matches a call such as ``IDENTIFIER('pharma_' || 'semantic.metrics.x')``
    or ``TABLE_CHANGES('system.access.audit', 0)``, which reach a table by a name
    the other checks cannot see. The call matches whatever its arguments are, and
    also when the name is qualified or quoted, as in ``builtin.table_changes(...)``.
    Any such name followed by a parenthesis counts as a call, so a CTE, alias or
    table hint named IDENTIFIER or TABLE_CHANGES is refused too. A statement kind
    matches the first word. With table_strings, a table named by a string or a
    variable matches too. Every target a statement reaches is listed, each once.
    """

    arms: frozenset[str]
    names: frozenset[str]
    schemas: frozenset[str]
    statements: frozenset[str]
    catalogs: frozenset[str] = frozenset()
    functions: frozenset[str] = frozenset()
    table_strings: bool = False

    @classmethod
    def from_flags(cls, flags: AuditorFlags, resources: ResourceNames) -> SemanticFence:
        names = frozenset(flags.names)
        return cls(
            arms=frozenset(flags.arms),
            names=names.union(resources.physical(name) for name in names),
            schemas=frozenset(s.lower() for s in flags.schemas),
            statements=frozenset(s.upper() for s in flags.statements),
            catalogs=frozenset(c.lower() for c in flags.catalogs),
            functions=frozenset(f.upper() for f in flags.functions),
        )

    def _reads(self, ref: TableRef) -> bool:
        if set(ref.parts) & self.schemas:
            return True
        return len(ref.parts) >= 3 and ref.parts[0] in self.catalogs

    def _matches(self, sql: str) -> list[tuple[str, str]]:
        """Each (verb, target) the statement reaches, in a fixed order."""
        readings = _readings(sql)
        found = []
        for name in sorted(self.names):
            pattern = _name_pattern(name)
            if any(pattern.search(text) for text in readings):
                found.append(("referenced", name))
        refs = dict.fromkeys(
            TableRef.parse(match.group(0))
            for text in readings
            for match in _IDENTIFIER.finditer(text)
        )
        found += [("read", ref.name) for ref in refs if self._reads(ref)]
        for function in sorted(self.functions):
            pattern = _call_pattern(function)
            if any(pattern.search(text) for text in readings):
                found.append(("called", f"{function}()"))
        tokenized = readings[:-1]
        if self.table_strings and any(map(_TABLE_BY_STRING.search, tokenized)):
            found.append(("called", "TABLE() of a string or variable"))
        first = _FIRST_WORD.search(strip_sql(sql))
        if first is not None and first.group(0).upper() in self.statements:
            found.append(("ran", first.group(0).upper()))
        return list(dict.fromkeys(found))

    def reasons(self, sql: str) -> list[str]:
        """How the statement reaches the semantic layer, such as
        "read information_schema.tables". Empty when it does not."""
        return [f"{verb} {target}" for verb, target in self._matches(sql)]

    def refusal(self, sql: str) -> str | None:
        """The error run_sql returns for the statement, or None when it may run."""
        targets = [target for _, target in self._matches(sql)]
        if not targets:
            return None
        return f"permission denied: this agent cannot use {', '.join(targets)}"


SNOWFLAKE_SCHEMAS = frozenset({"staging", "vg"})
SNOWFLAKE_CATALOGS = frozenset({"snowflake"})
# Each takes SQL text, or an object name, in a string or a variable.
SNOWFLAKE_FUNCTIONS = frozenset(
    {
        "CORTEX_SEARCH_BATCH",
        "CORTEX_SEARCH_DATA_SCAN",
        "EXPLAIN_PRIVILEGES",
        "EXTRACT_SEMANTIC_CATEGORIES",
        "GET_OBJECT_REFERENCES",
        "TO_QUERY",
    }
)
"""What the fence adds on Snowflake, to the POL-GOV-04 entries [snowflake.md 3.5]."""


def semantic_fence(
    resources: ResourceNames | None = None,
    platform: Platform = Platform.DATABRICKS,
) -> SemanticFence:
    """The fence for the given resources, or for the active run's settings, on the
    run's platform."""
    fence = _semantic_fence(
        resources if resources is not None else ResourceNames.from_env()
    )
    if platform is not Platform.SNOWFLAKE:
        return fence
    return replace(
        fence,
        schemas=fence.schemas | SNOWFLAKE_SCHEMAS,
        catalogs=fence.catalogs | SNOWFLAKE_CATALOGS,
        functions=fence.functions | SNOWFLAKE_FUNCTIONS,
        table_strings=True,
    )


@cache
def _semantic_fence(resources: ResourceNames) -> SemanticFence:
    flags = [
        p.auditor_flags
        for p in load_policies(_POLICY_DIR)
        if p.auditor_flags is not None
    ]
    if len(flags) != 1:
        raise KnowledgeError(
            f"policies.yaml: expected one policy with auditor_flags, found {len(flags)}"
        )
    return SemanticFence.from_flags(flags[0], resources)
