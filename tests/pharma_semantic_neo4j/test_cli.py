"""The ``pharma-neo`` CLI and its connection settings, without a database."""

from __future__ import annotations

import io
import json
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from neo4j.exceptions import AuthError, ServiceUnavailable

from pharma_semantic.neo4j import cli
from pharma_semantic.neo4j.cli import main, serve
from pharma_semantic.neo4j.config import Neo4jSettings, SettingsError

from .conftest import FakeGraph


def test_settings_from_env() -> None:
    env = {
        "NEO4J_URI": "neo4j://localhost",
        "NEO4J_USERNAME": "u",
        "NEO4J_PASSWORD": "p",
    }
    settings = Neo4jSettings.from_env(env)
    assert settings.uri == "neo4j://localhost"
    assert settings.database == "neo4j"
    assert "p" not in repr(settings).replace("neo4j://localhost", "")
    assert Neo4jSettings.from_env(env | {"NEO4J_DATABASE": "layer"}).database == "layer"
    with pytest.raises(SettingsError, match="NEO4J_PASSWORD"):
        Neo4jSettings.from_env({"NEO4J_URI": "x", "NEO4J_USERNAME": "u"})


SET = "approved_substitutes"
RETAIL = {"keyValues": ["RET"], "data": '{"code": "RET", "name": "Retail"}'}
ROWS = [{"set_name": SET, "key_value": "RET", "row_json": RETAIL["data"]}]
"""An imported set's rows in D's envelope [contract 3.9]."""


def test_serve_answers_json_lines() -> None:
    graph = FakeGraph({"reference_imported": [RETAIL]})
    lines = io.StringIO(
        "\n".join(
            [
                json.dumps({"tool": "get_reference", "input": {"set_name": SET}}),
                "",
                json.dumps({"tool": "nope"}),
                "not json",
            ]
        )
    )
    out = io.StringIO()
    serve(graph, lines, out)
    answers = [json.loads(line) for line in out.getvalue().splitlines()]
    assert answers[0]["result"]["rows"] == ROWS
    assert answers[0]["meta"]["rows_returned"] == 1
    assert "error" not in answers[0]
    assert answers[1] == {
        "result": None,
        "error": "unknown tool nope",
        "meta": answers[1]["meta"],
    }
    assert answers[2]["error"].startswith("bad request")


def test_serve_survives_a_non_string_tool_name() -> None:
    graph = FakeGraph({"reference_imported": [RETAIL]})
    lines = io.StringIO(
        "\n".join(
            [
                json.dumps({"tool": ["get_reference"]}),
                json.dumps({"tool": {"name": "get_reference"}}),
                json.dumps({"tool": "get_reference", "input": {"set_name": SET}}),
            ]
        )
    )
    out = io.StringIO()
    serve(graph, lines, out)
    answers = [json.loads(line) for line in out.getvalue().splitlines()]
    assert len(answers) == 3
    assert answers[0]["error"] == "unknown tool ['get_reference']"
    assert answers[1]["error"].startswith("unknown tool")
    assert answers[2]["result"]["rows"] == ROWS


@pytest.mark.parametrize(
    "error",
    [
        ServiceUnavailable("Couldn't connect to 127.0.0.1:1"),
        AuthError("The client is unauthorized due to authentication failure."),
    ],
)
def test_connection_errors_exit_cleanly(
    error: Exception,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    @contextmanager
    def refuse(settings: Neo4jSettings) -> Iterator[None]:
        raise error
        yield

    monkeypatch.setattr(cli, "connect", refuse)
    monkeypatch.setenv("NEO4J_URI", "bolt://127.0.0.1:1")
    monkeypatch.setenv("NEO4J_USERNAME", "u")
    monkeypatch.setenv("NEO4J_PASSWORD", "p")
    assert main(["snapshot", "--out", "unused.cypher"]) == 2
    assert capsys.readouterr().err.startswith("pharma-neo: ")


def test_commands_without_connection_settings_exit_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    assert main(["snapshot", "--out", "unused.cypher"]) == 2
    assert "NEO4J_URI" in capsys.readouterr().err
