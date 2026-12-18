"""Evaluation entry points using the Gateway."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pharma_eval.agent import cli
from pharma_eval.agent.config import HarnessConfig
from pharma_eval.agent.fakes import ScriptedLLM, text_response
from pharma_eval.agent.llm import (
    AI_GATEWAY_PATH,
    REQUEST_TAGS_HEADER,
    AnthropicMessagesClient,
    Gateway,
    LLMRequestError,
)
from pharma_eval.agent.registry import ToolRegistry
from pharma_eval.agent.runner import Runner, RunSpec
from pharma_eval.questions import load_questions
from pharma_eval.records import Arm, RunRecord, read_runs
from pharma_eval.warehouse.principals import load_principals
from pharma_semantic.shared.cli_common import EXIT_CONFIG, EXIT_INFRA

from ._gateway_fakes import (
    ANTHROPIC_KEY,
    ENDPOINT,
    HOST,
    PROFILE,
    _client,
    _ok,
    _status,
)


def test_preview_builds_the_request_without_signing_in() -> None:
    llm = AnthropicMessagesClient.for_preview(
        Gateway(host=HOST, profile=PROFILE),
        model=ENDPOINT,
        max_tokens=1024,
        effort="high",
    )
    preview = llm.preview(
        system="sys",
        messages=[{"role": "user", "content": "hi"}],
        tags={"purpose": "check"},
    )
    assert preview.method == "POST"
    assert preview.url == f"https://{HOST}{AI_GATEWAY_PATH}/v1/messages"
    assert preview.headers["authorization"] == "<redacted>"
    assert "x-api-key" not in preview.headers
    assert json.loads(preview.headers[REQUEST_TAGS_HEADER.lower()]) == {
        "purpose": "check"
    }
    assert preview.body["model"] == ENDPOINT
    assert preview.body["thinking"]["type"] == "adaptive"


def test_gateway_check_dry_run_prints_the_request(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABRICKS_HOST", HOST)
    monkeypatch.setenv("DATABRICKS_CONFIG_PROFILE", PROFILE)
    monkeypatch.setenv("ANTHROPIC_API_KEY", ANTHROPIC_KEY)

    def no_sign_in(self: Gateway) -> None:
        raise AssertionError("a dry run signed in")

    monkeypatch.setattr(Gateway, "auth", no_sign_in)
    code = cli.main(
        ["gateway-check", "--dry-run", "--config-dir", str(root / "eval/config")]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert f"POST https://{HOST}{AI_GATEWAY_PATH}/v1/messages" in out
    assert "authorization: <redacted>" in out
    assert ENDPOINT in out
    assert ANTHROPIC_KEY not in out
    assert f"profile {PROFILE}" in out


def test_gateway_check_prints_the_reply(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABRICKS_HOST", HOST)
    monkeypatch.setenv("DATABRICKS_CONFIG_PROFILE", PROFILE)
    monkeypatch.setattr(
        AnthropicMessagesClient, "for_gateway", lambda *args, **kwargs: _client(_ok)
    )
    code = cli.main(["gateway-check", "--config-dir", str(root / "eval/config")])
    out = capsys.readouterr().out
    assert code == 0
    assert "stop_reason: end_turn" in out
    assert "text: 'OK'" in out
    assert "cost_usd: " in out


def test_a_refused_check_exits_as_a_config_error(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABRICKS_HOST", HOST)
    monkeypatch.setenv("DATABRICKS_CONFIG_PROFILE", PROFILE)
    monkeypatch.setattr(
        AnthropicMessagesClient,
        "for_gateway",
        lambda *args, **kwargs: _client(_status(404)),
    )
    code = cli.main(["gateway-check", "--config-dir", str(root / "eval/config")])
    assert code == EXIT_CONFIG
    assert "model request refused" in capsys.readouterr().err


def test_a_gateway_outage_in_the_check_exits_as_infra(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABRICKS_HOST", HOST)
    monkeypatch.setenv("DATABRICKS_CONFIG_PROFILE", PROFILE)
    monkeypatch.setattr(
        AnthropicMessagesClient,
        "for_gateway",
        lambda *args, **kwargs: _client(_status(503)),
    )
    code = cli.main(["gateway-check", "--config-dir", str(root / "eval/config")])
    assert code == EXIT_INFRA
    assert "model call failed with an infra error" in capsys.readouterr().err


class RefusingLLM:
    def __init__(self) -> None:
        self.calls = 0

    def create(self, **kwargs: object) -> object:
        self.calls += 1
        raise LLMRequestError("PermissionDeniedError: 403")


def _runner(root: Path, tmp_path: Path, llm: object) -> Runner:
    return Runner(
        results_dir=tmp_path,
        harness=HarnessConfig(),
        arm_prompts={Arm.WAREHOUSE: "warehouse"},
        registries={Arm.WAREHOUSE: ToolRegistry()},
        principals=load_principals(root / "eval/config/principals.yaml"),
        llm=llm,  # type: ignore[arg-type]
        as_of="2026-10-01",
    )


def test_a_refused_request_is_written_then_stops_the_batch(
    root: Path, tmp_path: Path
) -> None:
    qset = load_questions(root / "eval/questions/questions.yaml")
    schedule = [RunSpec("B1", Arm.WAREHOUSE, qset.by_id(q), 1) for q in ("Q1", "Q2")]
    llm = RefusingLLM()
    runner = _runner(root, tmp_path, llm)
    printed: list[RunRecord] = []
    with pytest.raises(LLMRequestError):
        runner.run_all(schedule, on_record=printed.append)
    assert llm.calls == 1
    [record] = read_runs(runner.runs_path)
    assert printed == [record]
    assert record.run_id == "B1_W_Q1_r1"
    assert record.infra_error == "LLMRequestError: PermissionDeniedError: 403"
    assert (tmp_path / record.transcript_path).exists()


def test_each_model_call_is_tagged_with_its_run(root: Path, tmp_path: Path) -> None:
    question = load_questions(root / "eval/questions/questions.yaml").by_id("Q1")
    llm = ScriptedLLM([text_response("Done.")])
    _runner(root, tmp_path, llm).run_one(RunSpec("B1", Arm.WAREHOUSE, question, 1))
    assert llm.requests[0]["tags"] == {"run_id": "B1_W_Q1_r1", "arm": "W"}
