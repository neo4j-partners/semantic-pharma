"""Neo4j Aura lifecycle and CLI targeting."""

from __future__ import annotations

import stat
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from pharma_infra import cli
from pharma_infra.core.context import Completed, InfraError
from pharma_settings import read_env_file, update_env

from ._aura_fakes import (
    AURA_URI,
    DELETE,
    GET,
    INSTANCE,
    LOCAL,
    SCOPE,
    _after,
    _ok,
    run_scored,
)
from ._aura_fakes import cloud as cloud
from ._aura_fakes import credentials as credentials
from ._aura_fakes import env as env
from ._aura_fakes import no_db_id_read as no_db_id_read


def test_show_pause_resume_need_the_instance_id(make_ctx, shell, env) -> None:  # type: ignore[no-untyped-def]
    for action in ("show", "pause", "resume", "delete"):
        with pytest.raises(InfraError, match="AURA_INSTANCE_ID"):
            run_scored(make_ctx(env), action)
    assert shell.calls == []


def test_show_pause_resume_commands(make_ctx, shell, env, asker) -> None:  # type: ignore[no-untyped-def]
    settings = {**env, "AURA_INSTANCE_ID": INSTANCE}
    run_scored(make_ctx(settings), "show")
    run_scored(make_ctx(settings), "pause")
    run_scored(make_ctx(settings, assume_yes=False), "resume")
    assert shell.calls == [
        ["neo4j-cli", "aura", "instance", "get", INSTANCE, *SCOPE, "--format", "json"],
        ["neo4j-cli", "aura", "instance", "pause", INSTANCE, *SCOPE, "--rw"],
        ["neo4j-cli", "aura", "instance", "resume", INSTANCE, *SCOPE, "--wait",
         "--rw"],
    ]  # fmt: skip
    assert len(asker.prompts) == 1
    assert "bills at the full rate again" in asker.prompts[0]


# smoke


def test_smoke_passes_and_writes_a_log(make_ctx, shell, env, capsys) -> None:  # type: ignore[no-untyped-def]
    shell.responses[("neo4j-cli", "query")] = _ok({"rows": [{"ok": 1}]})
    ctx = make_ctx(env)
    assert run_scored(ctx, "smoke") == 0
    [command] = shell.calls
    at = command.index("--env")
    assert command[:at] + command[at + 2 :] == [
        "neo4j-cli", "query", "RETURN 1 AS ok", "--credential",
        "semantic-pharma-aura", "--format", "json",
    ]  # fmt: skip
    assert "RESULT PASS" in capsys.readouterr().out
    assert len(list(ctx.log_dir.glob("neo4j_smoke_aura_*.log"))) == 1


@dataclass
class EnvRecorder:
    """A shell that keeps each child env and the ``--env`` file it was given."""

    reply: Completed
    calls: list[list[str]] = field(default_factory=list)
    envs: list[dict[str, str]] = field(default_factory=list)
    env_files: list[tuple[Path, str, int]] = field(default_factory=list)

    def __call__(
        self, args: Sequence[str], env: Mapping[str, str], *, capture: bool
    ) -> Completed:
        command = list(args)
        self.calls.append(command)
        self.envs.append(dict(env))
        if "--env" in command:
            path = Path(_after(command, "--env"))
            mode = stat.S_IMODE(path.stat().st_mode)
            self.env_files.append((path, path.read_text(), mode))
        return self.reply


SHELL_LOGIN = {**LOCAL, "NEO4J_DATABASE": "neo4j", "NEO4J_EMBED_MODEL": "m"}


def test_smoke_shell_neo4j_settings_cannot_override_the_credential(  # type: ignore[no-untyped-def]
    make_ctx, env
) -> None:
    ctx = make_ctx(
        {**env, **SHELL_LOGIN, "AURA_DBMS_CREDENTIAL": "semantic-pharma-aura-dev"}
    )
    recorder = EnvRecorder(_ok({"rows": [{"ok": 1}]}))
    ctx.shell = recorder
    assert run_scored(ctx, "smoke") == 0
    [command] = recorder.calls
    [child] = recorder.envs
    # neo4j-cli takes shell NEO4J_* over --credential, so the child sees none.
    assert sorted(k for k in child if k.startswith("NEO4J_")) == []
    assert child["PATH"] == ctx.env["PATH"]
    assert child["AURA_ORGANIZATION_ID"] == "org"
    assert {k: v for k, v in ctx.env.items() if k in SHELL_LOGIN} == SHELL_LOGIN
    assert command[:3] == ["neo4j-cli", "query", "RETURN 1 AS ok"]
    assert _after(command, "--credential") == "semantic-pharma-aura-dev"
    # A given --env file stops the .env walk-up from the cwd. It is empty.
    [(path, text, mode)] = recorder.env_files
    assert _after(command, "--env") == str(path)
    assert (text, mode) == ("", 0o600)
    assert not path.exists()


def test_smoke_dry_run_runs_nothing(make_ctx, env, capsys) -> None:  # type: ignore[no-untyped-def]
    ctx = make_ctx({**env, **SHELL_LOGIN}, dry_run=True)
    recorder = EnvRecorder(Completed(1, "", "must not run\n"))
    ctx.shell = recorder
    assert run_scored(ctx, "smoke") == 0
    assert recorder.calls == []
    captured = capsys.readouterr()
    assert "+ neo4j-cli query 'RETURN 1 AS ok' --credential semantic-pharma-aura" in (
        captured.err
    )
    assert "RESULT PASS" in captured.out


def test_smoke_fails_on_a_paused_instance(make_ctx, shell, env, capsys) -> None:  # type: ignore[no-untyped-def]
    shell.responses[("neo4j-cli", "query")] = Completed(1, "", "connection refused\n")
    assert run_scored(make_ctx(env), "smoke") == 1
    out = capsys.readouterr().out
    assert "RESULT FAIL" in out
    assert "pharma-infra neo4j aura resume" in out


# delete


def test_delete_empties_the_aura_settings(make_ctx, cloud, env, tmp_path) -> None:  # type: ignore[no-untyped-def]
    run_scored(make_ctx(env), "create")
    update_env({"NEO4J_DATABASE": "neo4j"}, tmp_path / ".env")
    cloud.calls.clear()
    assert run_scored(make_ctx(env), "delete") == 0
    assert cloud.calls == [["neo4j-cli", "aura", "instance", "delete", INSTANCE,
                            *SCOPE, "--rw", "--yes", "--force"]]  # fmt: skip
    values = read_env_file(tmp_path / ".env")
    assert values == {
        "AURA_INSTANCE_ID": "",
        "NEO4J_URI": "",
        "NEO4J_USERNAME": "",
        "NEO4J_PASSWORD": "",
        "NEO4J_DATABASE": "neo4j",
    }


def test_delete_keeps_local_docker_settings(  # type: ignore[no-untyped-def]
    make_ctx, shell, env, tmp_path, capsys
) -> None:
    update_env({**LOCAL, "AURA_INSTANCE_ID": INSTANCE}, tmp_path / ".env")
    assert run_scored(make_ctx(env), "delete") == 0
    values = read_env_file(tmp_path / ".env")
    assert values == {**LOCAL, "AURA_INSTANCE_ID": ""}
    assert "Keeping the NEO4J_* settings" in capsys.readouterr().err


def test_delete_keeps_an_id_set_only_in_the_shell(  # type: ignore[no-untyped-def]
    make_ctx, shell, env, tmp_path
) -> None:
    update_env({**LOCAL, "AURA_INSTANCE_ID": "other"}, tmp_path / ".env")
    run_scored(make_ctx({**env, "AURA_INSTANCE_ID": INSTANCE}), "delete")
    assert _after(shell.calls[0], "delete") == INSTANCE
    assert read_env_file(tmp_path / ".env") == {**LOCAL, "AURA_INSTANCE_ID": "other"}


def test_delete_counts_a_missing_instance_as_deleted(  # type: ignore[no-untyped-def]
    make_ctx, shell, env, tmp_path, capsys
) -> None:
    update_env(
        {"AURA_INSTANCE_ID": INSTANCE, "NEO4J_URI": AURA_URI, "NEO4J_PASSWORD": "p"},
        tmp_path / ".env",
    )
    shell.responses[DELETE] = Completed(
        3, "", f"Error: instance {INSTANCE} not found\n"
    )
    assert run_scored(make_ctx(env), "delete") == 0
    assert read_env_file(tmp_path / ".env") == {
        "AURA_INSTANCE_ID": "",
        "NEO4J_URI": "",
        "NEO4J_PASSWORD": "",
    }
    assert "already deleted" in capsys.readouterr().err


@pytest.mark.parametrize(
    "reply",
    [
        Completed(1, "", f"Error: instance {INSTANCE} not found\n"),
        Completed(3, "", "Error: project proj not found\n"),
        Completed(3, "", f"Error: instance {INSTANCE} has an operation running\n"),
        Completed(1, "", "Error: unauthorized\n"),
    ],
)
def test_delete_fails_on_any_other_error(make_ctx, shell, env, tmp_path, reply) -> None:  # type: ignore[no-untyped-def]
    stored = {"AURA_INSTANCE_ID": INSTANCE, "NEO4J_URI": AURA_URI}
    update_env(stored, tmp_path / ".env")
    shell.responses[DELETE] = reply
    with pytest.raises(InfraError) as caught:
        run_scored(make_ctx(env), "delete")
    assert str(caught.value) == (
        f"neo4j-cli failed with exit code {reply.returncode}: {reply.stderr.strip()}"
    )
    assert read_env_file(tmp_path / ".env") == stored


def test_delete_asks_first(make_ctx, shell, env, asker) -> None:  # type: ignore[no-untyped-def]
    asker.answer = "no"
    settings = {**env, "AURA_INSTANCE_ID": INSTANCE}
    with pytest.raises(InfraError, match="Stopped by user"):
        run_scored(make_ctx(settings, assume_yes=False), "delete")
    assert shell.calls == []
    assert "all its data" in asker.prompts[0]


# setup


def test_create_needs_the_aura_scope(make_ctx, shell, env) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(InfraError, match="AURA_ORGANIZATION_ID AURA_PROJECT_ID"):
        run_scored(make_ctx(), "create")
    assert shell.calls == []


def test_other_actions_pass_only_the_scope_flags_that_are_set(  # type: ignore[no-untyped-def]
    make_ctx, shell, env
) -> None:
    for settings, scope in (
        ({}, []),
        ({"AURA_PROJECT_ID": "proj"}, ["--project-id", "proj"]),
        ({**env, "AURA_CLIENT_CREDENTIAL": "client"},
         [*SCOPE, "--credential", "client"]),
    ):  # fmt: skip
        shell.calls.clear()
        ctx = make_ctx({**settings, "AURA_INSTANCE_ID": INSTANCE})
        for action in ("show", "pause", "resume", "delete"):
            assert run_scored(ctx, action) == 0
        assert shell.calls == [
            [*GET, INSTANCE, *scope, "--format", "json"],
            ["neo4j-cli", "aura", "instance", "pause", INSTANCE, *scope, "--rw"],
            ["neo4j-cli", "aura", "instance", "resume", INSTANCE, *scope, "--wait",
             "--rw"],
            [*DELETE, INSTANCE, *scope, "--rw", "--yes", "--force"],
        ]  # fmt: skip


def test_smoke_needs_no_aura_scope(make_ctx, shell, env) -> None:  # type: ignore[no-untyped-def]
    shell.responses[("neo4j-cli", "query")] = _ok({"rows": [{"ok": 1}]})
    assert run_scored(make_ctx(), "smoke") == 0


def test_needs_neo4j_cli(make_ctx, tmp_path) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(InfraError, match="neo4j-cli is not installed"):
        run_scored(
            make_ctx({"AURA_ORGANIZATION_ID": "o", "AURA_PROJECT_ID": "p"}), "show"
        )


def test_cli_parses_aura() -> None:
    args = cli.build_parser().parse_args(["neo4j", "aura", "smoke", "--dry-run"])
    assert (args.command, args.action, args.dry_run) == ("aura", "smoke", True)
