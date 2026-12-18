"""The Aura commands act on the scored and the dev instance in parallel."""

from __future__ import annotations

import json
import stat
import threading
from pathlib import Path

import pytest

from pharma_infra import cli
from pharma_infra.core.context import Completed, Context, InfraConfigError, InfraError
from pharma_infra.neo4j import aura, aura_ids
from pharma_infra.neo4j.aura_instances import BOTH, DEV, SCORED, select
from pharma_settings import EnvFileError, read_env_file
from pharma_settings.neo4j_instance import Neo4jInstance

from ._aura_fakes import (
    CREATE,
    DELETE,
    GET,
    LIST,
    PASSWORD,
    SCOPE,
    CredentialStore,
    _ok,
)
from ._aura_fakes import credentials as credentials
from ._aura_fakes import env as env
from .conftest import Asker, ContextFactory, FakeShell

SCORED_ID = "aaaa1111"
DEV_ID = "bbbb2222"
SCORED_URI = f"neo4j+s://{SCORED_ID}.databases.neo4j.io"
DEV_URI = f"neo4j+s://{DEV_ID}.databases.neo4j.io"
DEV_LOGIN = "dev-initial-pw-5d2e"
BASE = ("neo4j-cli", "aura", "instance")
PAUSE = (*BASE, "pause")
RESUME = (*BASE, "resume")
RECORDED = {"AURA_INSTANCE_ID": SCORED_ID, "TWO_AURA_INSTANCE_ID": DEV_ID}


class IdRecorder:
    """Stands in for the db id read, which needs a live database."""

    def __init__(self) -> None:
        self.calls: list[tuple[Neo4jInstance, ...]] = []

    def __call__(self, ctx: object, instances: object) -> int:
        self.calls.append(tuple(i.role for i in instances))  # type: ignore[attr-defined]
        return 0


@pytest.fixture
def ids(monkeypatch: pytest.MonkeyPatch) -> IdRecorder:
    recorder = IdRecorder()
    monkeypatch.setattr(aura_ids, "record_ids", recorder)
    return recorder


def _create_reply(command: list[str]) -> Completed:
    """The create reply for the instance whose --name the command carries."""
    if command[command.index("--name") + 1] == DEV.default_name:
        return _ok(
            {"data": {"id": DEV_ID, "connection_url": DEV_URI,
                      "username": "neo4j", "password": DEV_LOGIN}}
        )  # fmt: skip
    return _ok(
        {"data": {"id": SCORED_ID, "connection_url": SCORED_URI,
                  "username": "neo4j", "password": PASSWORD}}
    )  # fmt: skip


@pytest.fixture
def two_clouds(shell: FakeShell) -> FakeShell:
    """Neither instance exists yet. Each create returns its own login."""
    shell.responses[LIST] = _ok({"data": []})
    shell.responses[CREATE] = _create_reply
    return shell


def _ids_of(shell: FakeShell, verb: tuple[str, ...]) -> set[str]:
    return {c[len(verb)] for c in shell.calls if tuple(c[: len(verb)]) == verb}


def test_the_instances_name_the_settings_the_dev_selector_reads() -> None:
    assert [i.label for i in BOTH] == ["scored", "dev"]
    assert (SCORED.default_name, DEV.default_name) == (
        "semantic-pharma",
        "semantic-pharma-dev",
    )
    assert SCORED.id_key == "AURA_INSTANCE_ID"
    assert DEV.id_key == "TWO_AURA_INSTANCE_ID"
    assert DEV.neo4j_keys == (
        "TWO_NEO4J_URI",
        "TWO_NEO4J_USERNAME",
        "TWO_NEO4J_PASSWORD",
    )
    assert (SCORED.dbid_file, DEV.dbid_file) == ("aura-1.dbid", "aura-2.dbid")
    assert SCORED.default_credential != DEV.default_credential


def test_select_defaults_to_both() -> None:
    assert select(None) == BOTH
    assert select(Neo4jInstance.DEV) == (DEV,)
    assert select(Neo4jInstance.SCORED) == (SCORED,)


def test_create_makes_both_instances(
    make_ctx: ContextFactory,
    two_clouds: FakeShell,
    env: dict[str, str],
    ids: IdRecorder,
) -> None:
    ctx = make_ctx(env)
    assert aura.run(ctx, "create") == 0
    created = {tuple(c[c.index("--name") :][:2]) for c in _calls_of(two_clouds, CREATE)}
    assert created == {("--name", "semantic-pharma"), ("--name", "semantic-pharma-dev")}
    assert all("--no-credential-storage" in c for c in _calls_of(two_clouds, CREATE))
    saved = read_env_file(ctx.env_file)
    assert saved["AURA_INSTANCE_ID"] == SCORED_ID
    assert saved["NEO4J_URI"] == SCORED_URI
    assert saved["NEO4J_PASSWORD"] == PASSWORD
    assert saved["TWO_AURA_INSTANCE_ID"] == DEV_ID
    assert saved["TWO_NEO4J_URI"] == DEV_URI
    assert saved["TWO_NEO4J_USERNAME"] == "neo4j"
    assert saved["TWO_NEO4J_PASSWORD"] == DEV_LOGIN
    assert stat.S_IMODE(ctx.env_file.stat().st_mode) == 0o600
    assert ids.calls == [(Neo4jInstance.SCORED, Neo4jInstance.DEV)]


def test_create_stores_each_login_one_at_a_time(
    make_ctx: ContextFactory,
    two_clouds: FakeShell,
    env: dict[str, str],
    ids: IdRecorder,
    credentials: CredentialStore,
) -> None:
    # neo4j-cli rewrites one credential file, so two saves at once lose one.
    assert aura.run(make_ctx(env), "create") == 0
    assert credentials.most_at_once == 1
    assert credentials.saved == {
        "semantic-pharma-aura": {
            "NEO4J_URI": SCORED_URI, "NEO4J_USERNAME": "neo4j",
            "NEO4J_PASSWORD": PASSWORD,
        },
        "semantic-pharma-dev-aura": {
            "NEO4J_URI": DEV_URI, "NEO4J_USERNAME": "neo4j",
            "NEO4J_PASSWORD": DEV_LOGIN,
        },
    }  # fmt: skip


def test_create_prints_no_password(
    make_ctx: ContextFactory,
    two_clouds: FakeShell,
    env: dict[str, str],
    ids: IdRecorder,
    capsys: pytest.CaptureFixture[str],
) -> None:
    aura.run(make_ctx(env), "create")
    shown = capsys.readouterr()
    assert PASSWORD not in shown.out + shown.err
    assert DEV_LOGIN not in shown.out + shown.err
    assert f"TWO_AURA_INSTANCE_ID={DEV_ID}" in shown.out


def test_create_asks_once_for_both(
    make_ctx: ContextFactory,
    two_clouds: FakeShell,
    asker: Asker,
    env: dict[str, str],
    ids: IdRecorder,
) -> None:
    aura.run(make_ctx(env, assume_yes=False), "create")
    assert len(asker.prompts) == 1
    assert "semantic-pharma and semantic-pharma-dev" in asker.prompts[0]


def test_create_only_dev(
    make_ctx: ContextFactory,
    two_clouds: FakeShell,
    env: dict[str, str],
    ids: IdRecorder,
) -> None:
    ctx = make_ctx(env)
    aura.run(ctx, "create", Neo4jInstance.DEV)
    (call,) = _calls_of(two_clouds, CREATE)
    assert call[call.index("--name") + 1] == "semantic-pharma-dev"
    saved = read_env_file(ctx.env_file)
    assert "AURA_INSTANCE_ID" not in saved
    assert saved["TWO_AURA_INSTANCE_ID"] == DEV_ID
    assert ids.calls == [(Neo4jInstance.DEV,)]


def test_create_one_failure_leaves_the_other_built(
    make_ctx: ContextFactory,
    two_clouds: FakeShell,
    env: dict[str, str],
    ids: IdRecorder,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def reply(command: list[str]) -> Completed:
        if command[command.index("--name") + 1] == SCORED.default_name:
            return Completed(1, "", "quota reached\n")
        return _create_reply(command)

    two_clouds.responses[CREATE] = reply
    ctx = make_ctx(env)
    with pytest.raises(InfraError) as caught:
        aura.run(ctx, "create")
    message = str(caught.value)
    assert "scored: neo4j-cli failed with exit code 1" in message
    assert "dev" not in message.split("scored:")[1]
    saved = read_env_file(ctx.env_file)
    assert saved["TWO_AURA_INSTANCE_ID"] == DEV_ID
    assert "AURA_INSTANCE_ID" not in saved
    assert ids.calls == []
    assert "dev: ok" in capsys.readouterr().err


def test_create_exits_nonzero_when_one_fails(
    make_ctx: ContextFactory,
    two_clouds: FakeShell,
    env: dict[str, str],
    ids: IdRecorder,
) -> None:
    two_clouds.responses[CREATE] = lambda command: (
        Completed(1)
        if command[command.index("--name") + 1] == DEV.default_name
        else _create_reply(command)
    )
    ctx = make_ctx(env)
    assert cli.main(["neo4j", "aura", "create", "--yes"], lambda **_: ctx) == 1


def test_create_stops_for_a_recorded_dev_id_with_no_dev_instance(
    make_ctx: ContextFactory,
    two_clouds: FakeShell,
    env: dict[str, str],
    ids: IdRecorder,
) -> None:
    ctx = make_ctx({**env, "TWO_AURA_INSTANCE_ID": DEV_ID})
    with pytest.raises(InfraError, match="TWO_AURA_INSTANCE_ID is bbbb2222"):
        aura.run(ctx, "create")
    created = {c[c.index("--name") + 1] for c in _calls_of(two_clouds, CREATE)}
    assert created == {SCORED.default_name}
    saved = read_env_file(ctx.env_file)
    assert saved["AURA_INSTANCE_ID"] == SCORED_ID
    assert "TWO_NEO4J_URI" not in saved
    assert ids.calls == []


def test_create_stops_for_duplicate_dev_names(
    make_ctx: ContextFactory,
    two_clouds: FakeShell,
    env: dict[str, str],
    ids: IdRecorder,
) -> None:
    two_clouds.responses[LIST] = _ok(
        {"data": [{"id": "x1", "name": DEV.default_name},
                  {"id": "x2", "name": DEV.default_name}]}
    )  # fmt: skip
    with pytest.raises(
        InfraError, match="2 Aura instances are named semantic-pharma-dev"
    ):
        aura.run(make_ctx(env), "create", Neo4jInstance.DEV)
    assert not _calls_of(two_clouds, CREATE)


def test_create_refuses_one_name_for_both(
    make_ctx: ContextFactory,
    two_clouds: FakeShell,
    env: dict[str, str],
    ids: IdRecorder,
) -> None:
    ctx = make_ctx({**env, "TWO_AURA_INSTANCE_NAME": "semantic-pharma"})
    with pytest.raises(InfraConfigError, match="two different names"):
        aura.run(ctx, "create")
    assert not _calls_of(two_clouds, CREATE)


def test_create_reuses_an_existing_dev_instance(
    make_ctx: ContextFactory,
    two_clouds: FakeShell,
    env: dict[str, str],
    ids: IdRecorder,
) -> None:
    two_clouds.responses[LIST] = _ok(
        {"data": [{"id": DEV_ID, "name": DEV.default_name}]}
    )
    two_clouds.responses[GET] = _ok({"data": {"id": DEV_ID, "connection_url": DEV_URI}})
    ctx = make_ctx(env)
    aura.run(ctx, "create", Neo4jInstance.DEV)
    assert not _calls_of(two_clouds, CREATE)
    saved = read_env_file(ctx.env_file)
    assert saved["TWO_AURA_INSTANCE_ID"] == DEV_ID
    assert saved["TWO_NEO4J_URI"] == DEV_URI


def test_create_never_overwrites_local_docker_dev_settings_without_asking(
    make_ctx: ContextFactory,
    two_clouds: FakeShell,
    asker: Asker,
    env: dict[str, str],
    ids: IdRecorder,
) -> None:
    ctx = make_ctx(env, assume_yes=False)
    ctx.env_file.write_text("TWO_NEO4J_URI=bolt://127.0.0.1:1\n")
    aura.run(ctx, "create", Neo4jInstance.DEV)
    assert len(asker.prompts) == 2
    assert "TWO_NEO4J_URI" in asker.prompts[0]


@pytest.mark.parametrize("action", ["pause", "stop"])
def test_pause_and_stop_pause_both_after_one_confirm(
    make_ctx: ContextFactory,
    shell: FakeShell,
    asker: Asker,
    env: dict[str, str],
    action: str,
) -> None:
    ctx = make_ctx({**env, **RECORDED}, assume_yes=False)
    assert aura.run(ctx, action) == 0
    assert len(asker.prompts) == 1
    assert SCORED_ID in asker.prompts[0] and DEV_ID in asker.prompts[0]
    assert _ids_of(shell, PAUSE) == {SCORED_ID, DEV_ID}
    assert all("--rw" in c for c in _calls_of(shell, PAUSE))


def test_pause_declined_runs_nothing(
    make_ctx: ContextFactory, shell: FakeShell, asker: Asker, env: dict[str, str]
) -> None:
    asker.answer = "no"
    with pytest.raises(InfraError, match="Stopped by user"):
        aura.run(make_ctx({**env, **RECORDED}, assume_yes=False), "pause")
    assert not _calls_of(shell, PAUSE)


def test_only_dev_touches_dev_alone(
    make_ctx: ContextFactory, shell: FakeShell, asker: Asker, env: dict[str, str]
) -> None:
    ctx = make_ctx({**env, **RECORDED}, assume_yes=False)
    aura.run(ctx, "pause", Neo4jInstance.DEV)
    assert _ids_of(shell, PAUSE) == {DEV_ID}
    assert SCORED_ID not in asker.prompts[0]


def test_resume_asks_once_resumes_both_and_records_ids(
    make_ctx: ContextFactory,
    shell: FakeShell,
    asker: Asker,
    env: dict[str, str],
    ids: IdRecorder,
) -> None:
    ctx = make_ctx({**env, **RECORDED}, assume_yes=False)
    aura.run(ctx, "resume")
    assert len(asker.prompts) == 1
    assert "full rate again" in asker.prompts[0]
    assert _ids_of(shell, RESUME) == {SCORED_ID, DEV_ID}
    assert ids.calls == [(Neo4jInstance.SCORED, Neo4jInstance.DEV)]


def test_resume_failure_records_no_ids(
    make_ctx: ContextFactory, shell: FakeShell, env: dict[str, str], ids: IdRecorder
) -> None:
    shell.responses[RESUME] = lambda c: Completed(1) if c[4] == DEV_ID else Completed(0)
    with pytest.raises(InfraError, match="dev: neo4j-cli failed with exit code 1"):
        aura.run(make_ctx({**env, **RECORDED}), "resume")
    assert _ids_of(shell, RESUME) == {SCORED_ID, DEV_ID}
    assert ids.calls == []


def test_a_missing_dev_id_fails_dev_only(
    make_ctx: ContextFactory, shell: FakeShell, env: dict[str, str]
) -> None:
    ctx = make_ctx({**env, "AURA_INSTANCE_ID": SCORED_ID})
    with pytest.raises(InfraError, match="TWO_AURA_INSTANCE_ID"):
        aura.run(ctx, "pause")
    assert _ids_of(shell, PAUSE) == {SCORED_ID}


def test_show_prints_each_instance_under_its_label(
    make_ctx: ContextFactory,
    shell: FakeShell,
    env: dict[str, str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    shell.responses[GET] = lambda c: _ok({"id": c[4]})
    aura.run(make_ctx({**env, **RECORDED}), "show")
    out = capsys.readouterr().out
    assert f'[scored] {{"id": "{SCORED_ID}"}}' in out
    assert f'[dev] {{"id": "{DEV_ID}"}}' in out


def test_delete_asks_once_and_clears_each_instance(
    make_ctx: ContextFactory,
    shell: FakeShell,
    asker: Asker,
    env: dict[str, str],
    tmp_path: Path,
) -> None:
    (tmp_path / ".env").write_text(
        f"AURA_INSTANCE_ID={SCORED_ID}\nNEO4J_URI={SCORED_URI}\nNEO4J_USERNAME=neo4j\n"
        "NEO4J_PASSWORD=p1\n"
        f"TWO_AURA_INSTANCE_ID={DEV_ID}\nTWO_NEO4J_URI={DEV_URI}\n"
        "TWO_NEO4J_USERNAME=neo4j\nTWO_NEO4J_PASSWORD=p2\n"
    )
    ctx = make_ctx(env, assume_yes=False)
    assert aura.run(ctx, "delete") == 0
    assert len(asker.prompts) == 1
    assert "all their data" in asker.prompts[0]
    assert _ids_of(shell, DELETE) == {SCORED_ID, DEV_ID}
    saved = read_env_file(ctx.env_file)
    assert {saved[k] for k in (*SCORED.neo4j_keys, *DEV.neo4j_keys)} == {""}
    assert saved["AURA_INSTANCE_ID"] == saved["TWO_AURA_INSTANCE_ID"] == ""


def test_delete_keeps_dev_settings_that_point_elsewhere(
    make_ctx: ContextFactory, shell: FakeShell, env: dict[str, str], tmp_path: Path
) -> None:
    (tmp_path / ".env").write_text(
        f"TWO_AURA_INSTANCE_ID={DEV_ID}\nTWO_NEO4J_URI=bolt://127.0.0.1:7687\n"
        "TWO_NEO4J_USERNAME=neo4j\nTWO_NEO4J_PASSWORD=local\n"
    )
    ctx = make_ctx(env)
    aura.run(ctx, "delete", Neo4jInstance.DEV)
    saved = read_env_file(ctx.env_file)
    assert saved["TWO_AURA_INSTANCE_ID"] == ""
    assert saved["TWO_NEO4J_URI"] == "bolt://127.0.0.1:7687"
    assert saved[DEV.neo4j_keys[2]] == "local"


def test_delete_failure_in_one_still_deletes_the_other(
    make_ctx: ContextFactory, shell: FakeShell, env: dict[str, str]
) -> None:
    shell.responses[DELETE] = lambda c: (
        Completed(1, "", "boom\n") if c[4] == SCORED_ID else Completed(0)
    )
    with pytest.raises(InfraError, match="scored: neo4j-cli failed with exit code 1"):
        aura.run(make_ctx({**env, **RECORDED}), "delete")
    assert _ids_of(shell, DELETE) == {SCORED_ID, DEV_ID}


def test_the_two_instances_run_at_the_same_time(
    make_ctx: ContextFactory, shell: FakeShell, env: dict[str, str]
) -> None:
    """Each pause waits for the other. Run one after the other, it times out."""
    meeting = threading.Barrier(2, timeout=5)

    def pause(command: list[str]) -> Completed:
        meeting.wait()
        return Completed(0)

    shell.responses[PAUSE] = pause
    assert aura.run(make_ctx({**env, **RECORDED}), "pause") == 0


def test_smoke_queries_each_instance_with_its_credential(
    make_ctx: ContextFactory,
    shell: FakeShell,
    env: dict[str, str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    shell.responses[("neo4j-cli", "query")] = _ok({"rows": [{"ok": 1}]})
    assert aura.run(make_ctx(env), "smoke") == 0
    credentials = {
        c[c.index("--credential") + 1] for c in _calls_of(shell, ("neo4j-cli", "query"))
    }
    assert credentials == {"semantic-pharma-aura", "semantic-pharma-dev-aura"}
    out = capsys.readouterr().out
    assert "scored: Aura instance answers" in out
    assert "dev: Aura instance answers" in out


def test_smoke_reports_a_failed_instance_and_the_passing_one(
    make_ctx: ContextFactory,
    shell: FakeShell,
    env: dict[str, str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    shell.responses[("neo4j-cli", "query")] = lambda c: (
        Completed(1)
        if c[c.index("--credential") + 1] == DEV.default_credential
        else _ok({"rows": [{"ok": 1}]})
    )
    assert aura.run(make_ctx(env), "smoke") == 1
    out = capsys.readouterr().out
    assert "PASS" in out and "scored: Aura instance answers" in out
    assert "FAIL" in out and "dev: Aura query failed" in out


def test_the_cli_parses_only_and_stop() -> None:
    parse = cli.build_parser().parse_args
    args = parse(["neo4j", "aura", "stop", "--only", "dev"])
    assert (args.action, args.only) == ("stop", "dev")
    assert parse(["neo4j", "aura", "pause"]).only is None
    assert parse(["neo4j", "aura", "record-ids"]).action == "record-ids"
    with pytest.raises(SystemExit):
        parse(["neo4j", "aura", "pause", "--only", "both"])


def test_the_cli_passes_only_to_run(
    monkeypatch: pytest.MonkeyPatch, make_ctx: ContextFactory
) -> None:
    seen: list[tuple[str, Neo4jInstance | None]] = []

    def fake_run(ctx: Context, action: str, only: Neo4jInstance | None = None) -> int:
        seen.append((action, only))
        return 0

    monkeypatch.setattr(aura, "run", fake_run)
    ctx = make_ctx()
    assert cli.main(["neo4j", "aura", "stop", "--only", "dev"], lambda **_: ctx) == 0
    assert seen == [("stop", Neo4jInstance.DEV)]


def test_create_json_scope_flags_reach_both_calls(
    make_ctx: ContextFactory,
    two_clouds: FakeShell,
    env: dict[str, str],
    ids: IdRecorder,
) -> None:
    aura.run(make_ctx(env), "create")
    for call in _calls_of(two_clouds, CREATE):
        assert call[4 : 4 + len(SCOPE)] == SCOPE
    assert json.loads(json.dumps(SCOPE)) == SCOPE


def _calls_of(shell: FakeShell, prefix: tuple[str, ...]) -> list[list[str]]:
    return [c for c in shell.calls if tuple(c[: len(prefix)]) == prefix]


def test_the_state_files_hold_no_password_logs(
    make_ctx: ContextFactory,
    two_clouds: FakeShell,
    env: dict[str, str],
    ids: IdRecorder,
    tmp_path: Path,
) -> None:
    aura.run(make_ctx(env), "create")
    leaked = [
        p
        for p in tmp_path.rglob("*")
        if p.is_file() and p.name != ".env" and PASSWORD in p.read_text(errors="ignore")
    ]
    assert leaked == []


@pytest.mark.parametrize("only", [Neo4jInstance.DEV, Neo4jInstance.SCORED, None])
def test_delete_refuses_when_both_instances_have_one_recorded_id(
    make_ctx: ContextFactory,
    shell: FakeShell,
    env: dict[str, str],
    only: Neo4jInstance | None,
) -> None:
    same = {"AURA_INSTANCE_ID": SCORED_ID, "TWO_AURA_INSTANCE_ID": SCORED_ID}
    with pytest.raises(InfraConfigError, match="Both instances have the id"):
        aura.run(make_ctx({**env, **same}), "delete", only)
    assert _ids_of(shell, DELETE) == set()


@pytest.mark.parametrize("action", ["pause", "resume", "delete", "create"])
def test_an_action_on_one_instance_refuses_when_both_share_a_name(
    make_ctx: ContextFactory,
    shell: FakeShell,
    env: dict[str, str],
    action: str,
) -> None:
    same = {"AURA_INSTANCE_NAME": "shared", "TWO_AURA_INSTANCE_NAME": "shared"}
    with pytest.raises(InfraConfigError, match="Both instances are named shared"):
        aura.run(make_ctx({**env, **same, **RECORDED}), action, Neo4jInstance.DEV)
    assert shell.calls == []


def test_delete_removes_the_instances_recorded_db_id_file(
    make_ctx: ContextFactory, shell: FakeShell, env: dict[str, str], tmp_path: Path
) -> None:
    folder = tmp_path / "scratch"
    folder.mkdir()
    for inst in BOTH:
        (folder / inst.dbid_file).write_text("db-id\n")
    ctx = make_ctx({**env, **RECORDED, "SCRATCH": str(folder)})
    aura.run(ctx, "delete", Neo4jInstance.DEV)
    assert sorted(p.name for p in folder.iterdir()) == [SCORED.dbid_file]


def test_a_settings_file_error_in_one_instance_is_that_instances_outcome() -> None:
    def work(inst: object) -> None:
        if inst is DEV:
            raise OSError(13, "Permission denied")
        raise EnvFileError("bad line")

    outcomes = {o.instance: o.error for o in aura._parallel(BOTH, work)}
    assert str(outcomes[DEV]) == "PermissionError: Permission denied"
    assert str(outcomes[SCORED]) == "EnvFileError: bad line"


def test_delete_dry_run_keeps_the_recorded_db_id_files(
    make_ctx: ContextFactory,
    shell: FakeShell,
    env: dict[str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    folder = tmp_path / "scratch"
    folder.mkdir()
    for inst in BOTH:
        (folder / inst.dbid_file).write_text("db-id\n")
    ctx = make_ctx({**env, **RECORDED, "SCRATCH": str(folder)}, dry_run=True)
    aura.run(ctx, "delete")
    assert sorted(p.name for p in folder.iterdir()) == [
        SCORED.dbid_file,
        DEV.dbid_file,
    ]
    assert "[dry-run] Would remove" in capsys.readouterr().err


def test_delete_succeeds_when_the_scratch_folder_cannot_be_found(
    monkeypatch: pytest.MonkeyPatch,
    make_ctx: ContextFactory,
    shell: FakeShell,
    env: dict[str, str],
) -> None:
    def missing(env: object, *args: object) -> Path:
        raise InfraError("not a git checkout")

    monkeypatch.setattr(aura_ids, "scratch_dir", missing)
    assert aura.run(make_ctx({**env, **RECORDED}), "delete", Neo4jInstance.DEV) == 0
