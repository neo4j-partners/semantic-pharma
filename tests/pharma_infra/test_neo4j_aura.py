"""Provisioning Neo4j Aura through the CLI."""

from __future__ import annotations

import json
import stat
from datetime import UTC, datetime
from pathlib import Path

import pytest

from pharma_infra import cli
from pharma_infra.core.context import Completed, InfraError
from pharma_infra.neo4j import aura
from pharma_settings import ENV_FILE_VAR, read_env_file, update_env

from ._aura_fakes import (
    AURA_URI,
    CREATE,
    CRED_ADD,
    CRED_REMOVE,
    GET,
    INSTANCE,
    LIST,
    LOCAL,
    PASSWORD,
    RECORDED_GET,
    SCOPE,
    _after,
    _calls,
    _created,
    _ok,
    run_scored,
)
from ._aura_fakes import cloud as cloud
from ._aura_fakes import credentials as credentials
from ._aura_fakes import env as env
from ._aura_fakes import no_db_id_read as no_db_id_read


def test_create_writes_the_login_to_env(make_ctx, cloud, env, tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    assert run_scored(make_ctx(env), "create") == 0
    env_file = tmp_path / ".env"
    values = read_env_file(env_file)
    assert values == {
        "AURA_INSTANCE_ID": INSTANCE,
        "NEO4J_URI": AURA_URI,
        "NEO4J_USERNAME": "neo4j",
        "NEO4J_PASSWORD": PASSWORD,
    }
    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600
    create = _calls(cloud, *CREATE)[0]
    assert create[4:8] == SCOPE
    assert _after(create, "--type") == "free"
    assert _after(create, "--name") == "semantic-pharma"
    # neo4j-cli saves no credential itself: it renames on a clash, and two
    # parallel saves lose one. create saves it after .env is written.
    assert "--no-credential-storage" in create
    assert "--credential-name" not in create
    assert "--region" not in create
    out = capsys.readouterr().out
    assert f"AURA_INSTANCE_ID={INSTANCE}\nNEO4J_URI={AURA_URI}\n" in out


def test_create_stores_the_login_as_the_dbms_credential(  # type: ignore[no-untyped-def]
    make_ctx, cloud, env, credentials
) -> None:
    assert run_scored(make_ctx(env), "create") == 0
    login = {
        "NEO4J_URI": AURA_URI,
        "NEO4J_USERNAME": "neo4j",
        "NEO4J_PASSWORD": PASSWORD,
    }
    assert credentials.added == [("semantic-pharma-aura", login, 0o600)]
    assert credentials.saved == {"semantic-pharma-aura": login}
    add = _calls(cloud, *CRED_ADD)[0]
    assert "--rw" in add
    assert not any(PASSWORD in arg for call in cloud.calls for arg in call)
    assert not _calls(cloud, *CRED_REMOVE)


def test_create_replaces_a_stale_credential_of_the_same_name(  # type: ignore[no-untyped-def]
    make_ctx, cloud, env, credentials
) -> None:
    old = "neo4j+s://8c9d0e1f.databases.neo4j.io"
    credentials.saved["semantic-pharma-aura"] = {"NEO4J_URI": old}
    credentials.saved["other"] = {"NEO4J_URI": "bolt://x"}
    assert run_scored(make_ctx(env), "create") == 0
    assert _calls(cloud, *CRED_REMOVE) == [
        [*CRED_REMOVE, "semantic-pharma-aura", "--rw", "--yes", "--force"]
    ]
    assert credentials.saved["semantic-pharma-aura"]["NEO4J_URI"] == AURA_URI
    assert credentials.saved["other"] == {"NEO4J_URI": "bolt://x"}


def test_create_fails_when_the_credential_is_not_stored(  # type: ignore[no-untyped-def]
    make_ctx, cloud, env, tmp_path
) -> None:
    cloud.responses[CRED_ADD] = Completed(0)
    with pytest.raises(InfraError, match="did not store dbms credential"):
        run_scored(make_ctx(env), "create")
    # The login is in .env, so create again can store it.
    assert read_env_file(tmp_path / ".env")["NEO4J_PASSWORD"] == PASSWORD


def test_create_fails_when_the_credential_add_fails(  # type: ignore[no-untyped-def]
    make_ctx, cloud, env, tmp_path
) -> None:
    cloud.responses[CRED_ADD] = Completed(1, "", "Error: bad\n")
    with pytest.raises(InfraError, match="credential dbms add failed with exit code 1"):
        run_scored(make_ctx(env), "create")
    assert read_env_file(tmp_path / ".env")["NEO4J_PASSWORD"] == PASSWORD


def test_create_reuse_stores_the_credential_from_env(  # type: ignore[no-untyped-def]
    make_ctx, shell, env, tmp_path, credentials, capsys
) -> None:
    login = {
        "NEO4J_URI": AURA_URI,
        "NEO4J_USERNAME": "neo4j",
        "NEO4J_PASSWORD": PASSWORD,
    }
    update_env(login, tmp_path / ".env")
    credentials.saved["semantic-pharma-aura"] = {"NEO4J_URI": "neo4j+s://gone.x"}
    shell.responses[LIST] = _ok({"data": [{"name": "semantic-pharma", "id": INSTANCE}]})
    shell.responses[GET] = _ok({"data": {"id": INSTANCE, "vector_optimized": True}})
    assert run_scored(make_ctx(env), "create") == 0
    assert not _calls(shell, *CREATE)
    assert credentials.saved == {"semantic-pharma-aura": login}
    captured = capsys.readouterr()
    assert PASSWORD not in captured.out + captured.err


def test_create_reuse_without_a_password_stores_no_credential(  # type: ignore[no-untyped-def]
    make_ctx, shell, env, credentials, capsys
) -> None:
    shell.responses[LIST] = _ok({"data": [{"name": "semantic-pharma", "id": INSTANCE}]})
    shell.responses[GET] = _ok({"data": {"id": INSTANCE, "connection_url": AURA_URI}})
    assert run_scored(make_ctx(env), "create") == 0
    assert not _calls(shell, *CRED_ADD)
    assert "semantic-pharma-aura is not stored" in capsys.readouterr().err


def test_create_never_prints_the_password(  # type: ignore[no-untyped-def]
    make_ctx, cloud, env, tmp_path, capsys
) -> None:
    ctx = make_ctx(env)
    run_scored(ctx, "create")
    captured = capsys.readouterr()
    assert PASSWORD not in captured.out + captured.err
    assert "NEO4J_PASSWORD" in captured.err
    for log in ctx.log_dir.glob("*.log"):
        assert PASSWORD not in log.read_text()


def test_create_reads_the_flat_response_shape(make_ctx, shell, env, tmp_path) -> None:  # type: ignore[no-untyped-def]
    shell.responses[LIST] = _ok([{"name": "other", "id": "x"}])
    shell.responses[CREATE] = Completed(
        0, json.dumps({"id": INSTANCE, "connection_url": AURA_URI, "password": "p"})
    )
    run_scored(make_ctx(env), "create")
    values = read_env_file(tmp_path / ".env")
    assert values["AURA_INSTANCE_ID"] == INSTANCE
    assert values["NEO4J_USERNAME"] == "neo4j"
    assert values["NEO4J_PASSWORD"] == "p"


def test_create_reuses_an_instance_with_the_same_name(  # type: ignore[no-untyped-def]
    make_ctx, shell, env, tmp_path, capsys
) -> None:
    shell.responses[LIST] = _ok({"data": [{"name": "semantic-pharma", "id": INSTANCE}]})
    shell.responses[GET] = _ok({"data": {"id": INSTANCE, "connection_url": AURA_URI}})
    assert run_scored(make_ctx(env), "create") == 0
    assert not _calls(shell, *CREATE)
    assert _calls(shell, *GET) == [[*GET, INSTANCE, *SCOPE, "--format", "json"]]
    assert read_env_file(tmp_path / ".env") == {
        "AURA_INSTANCE_ID": INSTANCE,
        "NEO4J_URI": AURA_URI,
    }
    captured = capsys.readouterr()
    assert captured.out == f"AURA_INSTANCE_ID={INSTANCE}\nNEO4J_URI={AURA_URI}\n"
    assert f"already exists with id {INSTANCE}" in captured.err
    assert "NEO4J_PASSWORD" in captured.err


def test_create_reuse_keeps_a_different_uri(  # type: ignore[no-untyped-def]
    make_ctx, shell, env, tmp_path, capsys
) -> None:
    update_env(LOCAL, tmp_path / ".env")
    shell.responses[LIST] = _ok({"data": [{"name": "semantic-pharma", "id": INSTANCE}]})
    shell.responses[GET] = _ok({"data": {"id": INSTANCE, "connection_url": AURA_URI}})
    run_scored(make_ctx(env), "create")
    assert read_env_file(tmp_path / ".env") == {**LOCAL, "AURA_INSTANCE_ID": INSTANCE}
    # The .env password is the local one, so no credential is stored from it.
    assert not _calls(shell, *CRED_ADD)
    err = capsys.readouterr().err
    assert "WARN: NEO4J_URI in" in err
    assert LOCAL["NEO4J_URI"] not in err
    assert AURA_URI not in err


def test_create_reuse_dry_run_only_prints_the_get(  # type: ignore[no-untyped-def]
    make_ctx, shell, env, tmp_path, capsys, monkeypatch
) -> None:
    monkeypatch.setattr(
        aura, "LIST_PLACEHOLDER", '{"data":[{"name":"semantic-pharma","id":"x"}]}'
    )
    assert run_scored(make_ctx(env, dry_run=True), "create") == 0
    assert shell.calls == []
    assert not (tmp_path / ".env").exists()
    err = capsys.readouterr().err
    assert "+ neo4j-cli aura instance get x --organization-id org" in err
    assert "[dry-run] Would write AURA_INSTANCE_ID to" in err
    assert "[dry-run] Would write NEO4J_URI to" in err


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        (Completed(1, "", "Error: unauthorized\n"), "exit code 1"),
        (Completed(0, "not json\n"), "did not print JSON"),
    ],
)
def test_create_reuse_saves_the_id_when_get_fails(  # type: ignore[no-untyped-def]
    make_ctx, shell, env, tmp_path, capsys, reply, error
) -> None:
    shell.responses[LIST] = _ok({"data": [{"name": "semantic-pharma", "id": INSTANCE}]})
    shell.responses[GET] = reply
    with pytest.raises(InfraError, match=error):
        run_scored(make_ctx(env), "create")
    assert read_env_file(tmp_path / ".env") == {"AURA_INSTANCE_ID": INSTANCE}
    assert "WARN: Saved AURA_INSTANCE_ID" in capsys.readouterr().err


def test_create_main_exits_1_when_reuse_get_fails(make_ctx, shell, env) -> None:  # type: ignore[no-untyped-def]
    shell.responses[LIST] = _ok({"data": [{"name": "semantic-pharma", "id": INSTANCE}]})
    shell.responses[GET] = Completed(1, "", "Error: unauthorized\n")
    ctx = make_ctx(env)
    assert cli.main(["neo4j", "aura", "create", "--yes"], lambda **_: ctx) == 1


def test_create_reuse_skips_an_instance_without_an_id(make_ctx, shell, env) -> None:  # type: ignore[no-untyped-def]
    shell.responses[LIST] = _ok({"data": [{"name": "semantic-pharma", "id": None}]})
    shell.responses[CREATE] = _created()
    run_scored(make_ctx(env), "create")
    assert _calls(shell, *CREATE)


NAMED = {"name": "semantic-pharma", "id": INSTANCE}


@pytest.mark.parametrize(
    "reply", [{"data": "semantic-pharma"}, "semantic-pharma", 3, {"data": True}]
)
def test_create_stops_when_the_list_is_not_a_list(make_ctx, shell, env, reply) -> None:  # type: ignore[no-untyped-def]
    """A list reply that is not a list of instances is not read as no instances."""
    shell.responses[LIST] = _ok(reply)
    shell.responses[CREATE] = _created()
    with pytest.raises(InfraError, match="did not print a list of instances"):
        run_scored(make_ctx(env), "create")
    assert not _calls(shell, *CREATE)


def test_create_stops_on_two_instances_with_the_name(  # type: ignore[no-untyped-def]
    make_ctx, shell, env, tmp_path
) -> None:
    twin = {"name": "semantic-pharma", "id": "e5f6a7b8"}
    shell.responses[LIST] = _ok({"data": [NAMED, {"name": "other", "id": "x"}, twin]})
    with pytest.raises(InfraError) as caught:
        run_scored(make_ctx(env), "create")
    assert str(caught.value) == (
        "2 Aura instances are named semantic-pharma: a1b2c3d4, e5f6a7b8. "
        "Delete one or set AURA_INSTANCE_NAME, then run create again"
    )
    assert not (_calls(shell, *CREATE) or _calls(shell, *GET))
    assert not (tmp_path / ".env").exists()


def test_create_reuses_the_recorded_instance(make_ctx, shell, env, tmp_path) -> None:  # type: ignore[no-untyped-def]
    shell.responses[LIST] = _ok({"data": [NAMED]})
    shell.responses[GET] = _ok({"data": {"id": INSTANCE, "connection_url": AURA_URI}})
    assert run_scored(make_ctx({**env, "AURA_INSTANCE_ID": INSTANCE}), "create") == 0
    assert not _calls(shell, *CREATE)
    assert read_env_file(tmp_path / ".env")["AURA_INSTANCE_ID"] == INSTANCE


def test_create_stops_when_the_name_has_another_id(  # type: ignore[no-untyped-def]
    make_ctx, shell, env, tmp_path
) -> None:
    shell.responses[LIST] = _ok({"data": [NAMED]})
    with pytest.raises(InfraError) as caught:
        run_scored(make_ctx({**env, "AURA_INSTANCE_ID": "e5f6a7b8"}), "create")
    assert str(caught.value) == (
        "The Aura instance named semantic-pharma has id a1b2c3d4, but "
        "AURA_INSTANCE_ID is e5f6a7b8. Correct AURA_INSTANCE_ID or "
        "AURA_INSTANCE_NAME, then run create again"
    )
    assert not (_calls(shell, *CREATE) or _calls(shell, *GET))
    assert not (tmp_path / ".env").exists()


@pytest.mark.parametrize(
    "listed",
    [[], [{"name": "renamed", "id": INSTANCE}], [{"name": "semantic-pharma"}]],
)
def test_create_makes_no_second_instance_when_one_is_recorded(  # type: ignore[no-untyped-def]
    make_ctx, shell, env, tmp_path, listed
) -> None:
    shell.responses[LIST] = _ok({"data": listed})
    shell.responses[CREATE] = _created()
    with pytest.raises(InfraError) as caught:
        run_scored(make_ctx({**env, "AURA_INSTANCE_ID": INSTANCE}), "create")
    assert str(caught.value) == (
        "AURA_INSTANCE_ID is a1b2c3d4, but no Aura instance named semantic-pharma "
        "is listed. create makes no second instance. Check the recorded one with "
        "pharma-infra neo4j aura show, or empty AURA_INSTANCE_ID, then run create "
        "again"
    )
    assert not _calls(shell, *CREATE)
    assert not (tmp_path / ".env").exists()


def test_create_asks_before_replacing_local_settings(  # type: ignore[no-untyped-def]
    make_ctx, cloud, env, asker, tmp_path
) -> None:
    update_env(LOCAL, tmp_path / ".env")
    asker.answer = "no"
    with pytest.raises(InfraError, match="Stopped by user"):
        run_scored(make_ctx(env, assume_yes=False), "create")
    assert "NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD" in asker.prompts[0]
    assert "local Docker" in asker.prompts[0]
    assert not _calls(cloud, *CREATE)
    assert read_env_file(tmp_path / ".env") == LOCAL


def test_create_replaces_local_settings_after_yes(  # type: ignore[no-untyped-def]
    make_ctx, cloud, env, asker, tmp_path
) -> None:
    update_env({**LOCAL, "OTHER": "kept"}, tmp_path / ".env")
    run_scored(make_ctx(env, assume_yes=False), "create")
    assert len(asker.prompts) == 2
    values = read_env_file(tmp_path / ".env")
    assert values["NEO4J_URI"] == AURA_URI
    assert values["NEO4J_PASSWORD"] == PASSWORD
    assert values["OTHER"] == "kept"


def test_create_without_local_settings_asks_once(make_ctx, cloud, env, asker) -> None:  # type: ignore[no-untyped-def]
    run_scored(make_ctx(env, assume_yes=False), "create")
    assert len(asker.prompts) == 1
    assert "Aura Free costs nothing" in asker.prompts[0]


def test_create_professional_needs_a_region(make_ctx, cloud, env) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(InfraError, match="AURA_REGION"):
        run_scored(make_ctx({**env, "AURA_TIER": "professional"}), "create")
    assert not _calls(cloud, *CREATE)


def test_create_professional_passes_the_size(make_ctx, cloud, env, asker) -> None:  # type: ignore[no-untyped-def]
    settings = {**env, "AURA_TIER": "professional", "AURA_REGION": "eastus"}
    run_scored(make_ctx(settings, assume_yes=False), "create")
    create = _calls(cloud, *CREATE)[0]
    assert create[-7:] == ["--cloud-provider", "azure", "--region", "eastus",
                           "--memory", "4GB", "--vector-optimized"]  # fmt: skip
    assert "$65 per GB per month" in asker.prompts[0]


def test_create_defaults_to_professional_4gb(make_ctx, cloud, env) -> None:  # type: ignore[no-untyped-def]
    settings = {k: v for k, v in env.items() if k != "AURA_TIER"}
    aura.run(make_ctx({**settings, "AURA_REGION": "us-west-2"}), "create")
    create = _calls(cloud, *CREATE)[0]
    assert _after(create, "--type") == "professional"
    assert _after(create, "--memory") == "4GB"


def test_create_free_is_not_vector_optimized(make_ctx, cloud, env) -> None:  # type: ignore[no-untyped-def]
    aura.run(make_ctx(env), "create")
    assert "--vector-optimized" not in _calls(cloud, *CREATE)[0]
    assert not _calls(cloud, *GET)


def test_create_checks_that_vector_is_enabled(make_ctx, cloud, env) -> None:  # type: ignore[no-untyped-def]
    settings = {**env, "AURA_TIER": "professional", "AURA_REGION": "eastus"}
    aura.run(make_ctx(settings), "create")
    get = _calls(cloud, *GET)[0]
    assert get[4] == INSTANCE


def test_create_stops_when_vector_is_not_enabled(  # type: ignore[no-untyped-def]
    make_ctx, cloud, env, tmp_path
) -> None:
    cloud.responses[GET] = _ok({"data": {"id": INSTANCE, "vector_optimized": False}})
    settings = {**env, "AURA_TIER": "professional", "AURA_REGION": "eastus"}
    with pytest.raises(InfraError, match="vector"):
        aura.run(make_ctx(settings), "create")
    # The login was saved before the check, so the password is not lost.
    assert read_env_file(tmp_path / ".env")["NEO4J_PASSWORD"] == PASSWORD


def test_create_reuse_warns_when_vector_is_off(  # type: ignore[no-untyped-def]
    make_ctx, shell, env, capsys
) -> None:
    shell.responses[LIST] = _ok({"data": [{"id": INSTANCE, "name": "semantic-pharma"}]})
    shell.responses[GET] = _ok(
        {
            "data": {
                "id": INSTANCE,
                "connection_url": AURA_URI,
                "vector_optimized": False,
            }
        }
    )
    settings = {**env, "AURA_TIER": "professional", "AURA_REGION": "eastus"}
    assert run_scored(make_ctx(settings), "create") == 0
    assert "vector" in capsys.readouterr().err


def test_create_reuse_reads_the_recorded_get_reply(  # type: ignore[no-untyped-def]
    make_ctx, shell, env, capsys, tmp_path
) -> None:
    """A recorded reply holds vector_optimized and no connection_url, so the
    URI is built from the id."""
    shell.responses[LIST] = _ok({"data": [{"id": INSTANCE, "name": "semantic-pharma"}]})
    shell.responses[GET] = _ok(RECORDED_GET)
    settings = {**env, "AURA_TIER": "professional", "AURA_REGION": "eastus"}
    assert run_scored(make_ctx(settings), "create") == 0
    err = capsys.readouterr().err
    assert "not vector-optimized" not in err
    assert "printed no connection_url" in err
    uri = f"neo4j+s://{RECORDED_GET['data']['id']}.databases.neo4j.io"
    assert read_env_file(tmp_path / ".env")["NEO4J_URI"] == uri


def test_create_stops_on_a_get_reply_of_the_wrong_shape(  # type: ignore[no-untyped-def]
    make_ctx, cloud, env, tmp_path
) -> None:
    cloud.responses[GET] = _ok({"data": {"name": "no id"}})
    settings = {**env, "AURA_TIER": "professional", "AURA_REGION": "eastus"}
    with pytest.raises(InfraError, match="unexpected reply"):
        aura.run(make_ctx(settings), "create")
    assert read_env_file(tmp_path / ".env")["NEO4J_PASSWORD"] == PASSWORD


def test_create_passes_the_client_credential(make_ctx, cloud, env) -> None:  # type: ignore[no-untyped-def]
    run_scored(make_ctx({**env, "AURA_CLIENT_CREDENTIAL": "client"}), "create")
    assert _calls(cloud, *LIST)[0][4:10] == [*SCOPE, "--credential", "client"]


def test_create_stops_on_json_of_the_wrong_shape(  # type: ignore[no-untyped-def]
    make_ctx, shell, env, tmp_path
) -> None:
    shell.responses[LIST] = _ok({"data": []})
    shell.responses[CREATE] = _ok({"data": {"id": 5}})
    with pytest.raises(InfraError) as caught:
        run_scored(make_ctx(env), "create")
    assert "did not print an instance as JSON" in str(caught.value)
    _assert_saved_output(
        tmp_path, str(caught.value), json.dumps({"data": {"id": 5}}) + "\n"
    )


def test_create_error_never_quotes_the_output(  # type: ignore[no-untyped-def]
    make_ctx, shell, env, tmp_path, capsys
) -> None:
    shell.responses[LIST] = _ok({"data": []})
    shell.responses[CREATE] = Completed(0, f"password: {PASSWORD}\n")
    with pytest.raises(InfraError) as caught:
        run_scored(make_ctx(env), "create")
    assert PASSWORD not in str(caught.value)
    assert caught.value.__cause__ is None
    assert "did not print an instance as JSON" in str(caught.value)
    assert "may exist now" in str(caught.value)
    captured = capsys.readouterr()
    assert PASSWORD not in captured.out + captured.err
    assert not (tmp_path / ".env").exists()
    _assert_saved_output(tmp_path, str(caught.value), f"password: {PASSWORD}\n")


def _assert_saved_output(tmp_path: Path, message: str, text: str) -> None:
    """One mode 600 output file next to .env, named in ``message``."""
    (saved,) = tmp_path.glob(".aura-create-*.json")
    assert str(saved) in message
    assert "password" in message
    assert "Copy NEO4J_URI, NEO4J_USERNAME and NEO4J_PASSWORD" in message
    assert saved.read_text() == text
    assert stat.S_IMODE(saved.stat().st_mode) == 0o600


class _FixedTime(datetime):
    """``datetime.now`` frozen, so two saves land in the same second."""

    @classmethod
    def now(cls, tz=None):  # type: ignore[no-untyped-def]
        return datetime(2026, 11, 24, tzinfo=UTC)


def test_save_output_takes_a_new_name_on_a_clash(  # type: ignore[no-untyped-def]
    make_ctx, shell, env, tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(aura, "datetime", _FixedTime)
    taken = tmp_path / ".aura-create-20261124T000000Z.json"
    taken.write_text("earlier")
    shell.responses[LIST] = _ok({"data": []})
    shell.responses[CREATE] = Completed(0, f"password: {PASSWORD}\n")
    with pytest.raises(InfraError) as caught:
        run_scored(make_ctx(env), "create")
    assert taken.read_text() == "earlier"
    (saved,) = tmp_path.glob(".aura-create-20261124T000000Z-*.json")
    assert str(saved) in str(caught.value)
    assert saved.read_text() == f"password: {PASSWORD}\n"
    assert stat.S_IMODE(saved.stat().st_mode) == 0o600


def test_save_output_failure_names_the_reason_not_the_output(  # type: ignore[no-untyped-def]
    make_ctx, shell, env, tmp_path, capsys
) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("")
    settings = {**env, ENV_FILE_VAR: str(blocker / ".env")}
    shell.responses[LIST] = _ok({"data": []})
    shell.responses[CREATE] = Completed(0, f"password: {PASSWORD}\n")
    with pytest.raises(InfraError) as caught:
        run_scored(make_ctx(settings), "create")
    message = str(caught.value)
    assert message.startswith("Could not save the neo4j-cli aura instance create")
    assert "(File exists)" in message
    assert "may exist now" in message
    assert PASSWORD not in message
    captured = capsys.readouterr()
    assert PASSWORD not in captured.out + captured.err


@pytest.mark.parametrize(
    ("body", "missing"),
    [
        ({"id": INSTANCE, "connection_url": AURA_URI}, "password"),
        ({"id": INSTANCE, "connection_url": None, "password": PASSWORD},
         "connection_url"),
        ({"data": {"password": PASSWORD}}, "id, connection_url"),
    ],
)  # fmt: skip
def test_create_never_writes_a_missing_field(  # type: ignore[no-untyped-def]
    make_ctx, shell, env, tmp_path, capsys, body, missing
) -> None:
    shell.responses[LIST] = _ok({"data": []})
    shell.responses[CREATE] = _ok(body)
    with pytest.raises(InfraError, match=f"printed no {missing}\\.") as caught:
        run_scored(make_ctx(env), "create")
    assert not (tmp_path / ".env").exists()
    assert PASSWORD not in str(caught.value)
    captured = capsys.readouterr()
    assert PASSWORD not in captured.out + captured.err
    _assert_saved_output(tmp_path, str(caught.value), json.dumps(body) + "\n")


def test_create_failure_saves_stdout(make_ctx, shell, env, tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    shell.responses[LIST] = _ok({"data": []})
    shell.responses[CREATE] = Completed(1, PASSWORD, "quota reached\n")
    with pytest.raises(InfraError, match="exit code 1") as caught:
        run_scored(make_ctx(env), "create")
    assert PASSWORD not in str(caught.value)
    captured = capsys.readouterr()
    assert PASSWORD not in captured.out + captured.err
    assert "quota reached" in captured.err
    assert not (tmp_path / ".env").exists()
    _assert_saved_output(tmp_path, str(caught.value), PASSWORD)


def test_create_failure_without_stdout_saves_nothing(  # type: ignore[no-untyped-def]
    make_ctx, shell, env, tmp_path
) -> None:
    shell.responses[LIST] = _ok({"data": []})
    shell.responses[CREATE] = Completed(1, "\n", "quota reached\n")
    with pytest.raises(InfraError) as caught:
        run_scored(make_ctx(env), "create")
    assert str(caught.value) == "neo4j-cli failed with exit code 1"
    assert not list(tmp_path.glob(".aura-create-*"))


def test_create_through_the_cli_never_prints_the_password(  # type: ignore[no-untyped-def]
    make_ctx, cloud, env, capsys
) -> None:
    ctx = make_ctx(env)
    assert cli.main(["neo4j", "aura", "create", "--yes"], lambda **_: ctx) == 0
    captured = capsys.readouterr()
    assert PASSWORD not in captured.out + captured.err


def test_create_dry_run_changes_nothing(make_ctx, shell, env, tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    assert run_scored(make_ctx(env, dry_run=True), "create") == 0
    assert shell.calls == []
    assert not (tmp_path / ".env").exists()
    assert not list(tmp_path.glob(".aura-create-*"))
    captured = capsys.readouterr()
    assert "+ neo4j-cli aura instance create --organization-id org" in captured.err
    assert "[dry-run] Would write AURA_INSTANCE_ID, NEO4J_PASSWORD" in captured.err
    assert "<secret>" not in captured.out + captured.err
    assert "AURA_INSTANCE_ID=<instance-id>" in captured.out
