"""The db id files that pharma-neo build and reset check before they wipe."""

from __future__ import annotations

import stat
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path

import pytest

from pharma_infra import cli
from pharma_infra.core.context import Context, InfraError
from pharma_infra.neo4j import aura_ids
from pharma_infra.neo4j.aura_instances import BOTH, DEV, SCORED, AuraInstance
from pharma_settings.neo4j_instance import Neo4jInstance

from .conftest import ContextFactory

SCORED_DB = "db-scored-0001"
DEV_DB = "db-dev-0002"


def _reader(ids: Mapping[str, str | Exception]) -> aura_ids.Reader:
    """A reader that answers each instance by its label."""

    def read(env: Mapping[str, str], instance: AuraInstance) -> str:
        answer = ids.get(instance.label, InfraError(f"{instance.label}: unreadable"))
        if isinstance(answer, Exception):
            raise answer
        return answer

    return read


def _checkout(tmp_path: Path) -> Path:
    root = tmp_path / "semantic-pharma"
    (root / ".git").mkdir(parents=True)
    return root


def _worktree(tmp_path: Path, name: str = "aura-tools") -> tuple[Path, Path]:
    """A linked worktree of a main checkout. Returns (main, worktree)."""
    main = _checkout(tmp_path)
    (main / ".git" / "worktrees" / name).mkdir(parents=True)
    tree = main / ".claude" / "worktrees" / name
    tree.mkdir(parents=True)
    (tree / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / name}\n")
    return main, tree


def test_the_scratch_default_sits_beside_a_plain_checkout(tmp_path: Path) -> None:
    root = _checkout(tmp_path)
    assert aura_ids.scratch_dir({}, root) == tmp_path / "semantic-pharma-scratch"


def test_the_scratch_default_in_a_worktree_is_the_main_checkouts_folder(
    tmp_path: Path,
) -> None:
    main, tree = _worktree(tmp_path)
    assert aura_ids.scratch_dir({}, tree) == main.parent / "semantic-pharma-scratch"


def test_the_scratch_variable_wins(tmp_path: Path) -> None:
    _, tree = _worktree(tmp_path)
    named = tmp_path / "elsewhere"
    assert aura_ids.scratch_dir({"SCRATCH": str(named)}, tree) == named


def test_a_gitdir_pointer_outside_worktrees_raises(tmp_path: Path) -> None:
    tree = tmp_path / "odd"
    tree.mkdir()
    (tree / ".git").write_text(f"gitdir: {tmp_path / 'somewhere' / 'else'}\n")
    with pytest.raises(InfraError, match="Set SCRATCH"):
        aura_ids.scratch_dir({}, tree)


def test_a_folder_that_is_no_checkout_raises(tmp_path: Path) -> None:
    with pytest.raises(InfraError, match="not a git checkout"):
        aura_ids.scratch_dir({}, tmp_path / "missing")


def test_record_ids_writes_one_private_file_per_instance(
    make_ctx: ContextFactory,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    folder = tmp_path / "scratch"
    ctx = make_ctx({"SCRATCH": str(folder)})
    read = _reader({"scored": SCORED_DB, "dev": DEV_DB})
    assert aura_ids.record_ids(ctx, BOTH, read=read) == 0
    for name, db_id in (("aura-1.dbid", SCORED_DB), ("aura-2.dbid", DEV_DB)):
        path = folder / name
        assert path.read_text().strip() == db_id
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    shown = capsys.readouterr()
    assert SCORED_DB not in shown.out + shown.err
    assert DEV_DB not in shown.out + shown.err
    assert "aura-1.dbid, aura-2.dbid" in shown.err


def test_record_ids_for_one_instance_writes_its_file_only(
    make_ctx: ContextFactory, tmp_path: Path
) -> None:
    folder = tmp_path / "scratch"
    ctx = make_ctx({"SCRATCH": str(folder)})
    aura_ids.record_ids(ctx, (DEV,), read=_reader({"dev": DEV_DB}))
    assert [p.name for p in folder.iterdir()] == ["aura-2.dbid"]


def test_record_ids_replaces_an_older_file_at_mode_600(
    make_ctx: ContextFactory, tmp_path: Path
) -> None:
    folder = tmp_path / "scratch"
    folder.mkdir()
    old = folder / "aura-1.dbid"
    old.write_text("stale\n")
    old.chmod(0o644)
    ctx = make_ctx({"SCRATCH": str(folder)})
    aura_ids.record_ids(ctx, (SCORED,), read=_reader({"scored": SCORED_DB}))
    assert old.read_text().strip() == SCORED_DB
    assert stat.S_IMODE(old.stat().st_mode) == 0o600


def test_a_failed_read_removes_both_files_and_raises(
    make_ctx: ContextFactory, tmp_path: Path
) -> None:
    folder = tmp_path / "scratch"
    folder.mkdir()
    for name in ("aura-1.dbid", "aura-2.dbid"):
        (folder / name).write_text("stale\n")
    ctx = make_ctx({"SCRATCH": str(folder)})
    read = _reader({"scored": SCORED_DB, "dev": InfraError("dev: the id read failed")})
    with pytest.raises(InfraError, match="No id file kept"):
        aura_ids.record_ids(ctx, BOTH, read=read)
    assert list(folder.iterdir()) == []


def test_the_same_database_removes_both_files_and_raises(
    make_ctx: ContextFactory, tmp_path: Path
) -> None:
    folder = tmp_path / "scratch"
    folder.mkdir()
    (folder / "aura-1.dbid").write_text("stale\n")
    ctx = make_ctx({"SCRATCH": str(folder)})
    read = _reader({"scored": SCORED_DB, "dev": SCORED_DB})
    with pytest.raises(InfraError, match=r"same database\. No id file kept"):
        aura_ids.record_ids(ctx, BOTH, read=read)
    assert list(folder.iterdir()) == []


def test_the_error_never_holds_an_id(make_ctx: ContextFactory, tmp_path: Path) -> None:
    ctx = make_ctx({"SCRATCH": str(tmp_path / "scratch")})
    read = _reader({"scored": SCORED_DB, "dev": SCORED_DB})
    with pytest.raises(InfraError) as caught:
        aura_ids.record_ids(ctx, BOTH, read=read)
    assert SCORED_DB not in str(caught.value)


def test_a_dry_run_reads_and_writes_nothing(
    make_ctx: ContextFactory, tmp_path: Path
) -> None:
    folder = tmp_path / "scratch"
    ctx = make_ctx({"SCRATCH": str(folder)}, dry_run=True)
    assert aura_ids.record_ids(ctx, BOTH, read=_reader({})) == 0
    assert not folder.exists()


class _Graph:
    def __init__(self, rows: list[dict[str, object]]) -> None:
        self.rows = rows

    def read(self, query: str) -> list[dict[str, object]]:
        assert "db.info()" in query
        return self.rows


def _connect(
    seen: list[str], rows: list[dict[str, object]]
) -> Callable[[object], AbstractContextManager[_Graph]]:
    @contextmanager
    def connect(settings: object) -> Iterator[_Graph]:
        seen.append(getattr(settings, "uri"))  # noqa: B009
        yield _Graph(rows)

    return connect


ENV = {
    "NEO4J_URI": "neo4j+s://aaaa1111.databases.neo4j.io",
    "NEO4J_USERNAME": "neo4j",
    "NEO4J_PASSWORD": "pw-one",
    "TWO_NEO4J_URI": "neo4j+s://bbbb2222.databases.neo4j.io",
    "TWO_NEO4J_USERNAME": "neo4j",
    "TWO_NEO4J_PASSWORD": "pw-two",
}


@pytest.mark.parametrize(
    ("instance", "uri"), [(SCORED, ENV["NEO4J_URI"]), (DEV, ENV["TWO_NEO4J_URI"])]
)
def test_each_instance_reads_its_own_names(
    monkeypatch: pytest.MonkeyPatch, instance: AuraInstance, uri: str
) -> None:
    seen: list[str] = []
    monkeypatch.setattr(aura_ids, "connect", _connect(seen, [{"id": "abc123"}]))
    assert aura_ids.read_db_id(ENV, instance) == "abc123"
    assert seen == [uri]


def test_a_settings_error_becomes_an_infra_error_without_the_message() -> None:
    env = {k: v for k, v in ENV.items() if k != "TWO_NEO4J_PASSWORD"}
    with pytest.raises(InfraError) as caught:
        aura_ids.read_db_id(env, DEV)
    assert str(caught.value) == "dev: the id read failed (SettingsError)"


@pytest.mark.parametrize("rows", [[], [{"id": "a"}, {"id": "b"}], [{"id": ""}]])
def test_rows_that_are_not_one_id_raise(
    monkeypatch: pytest.MonkeyPatch, rows: list[dict[str, object]]
) -> None:
    monkeypatch.setattr(aura_ids, "connect", _connect([], rows))
    with pytest.raises(InfraError, match="did not return one id"):
        aura_ids.read_db_id(ENV, SCORED)


def test_record_ids_is_an_aura_action_that_needs_no_neo4j_cli(
    monkeypatch: pytest.MonkeyPatch, make_ctx: ContextFactory
) -> None:
    seen: list[tuple[Neo4jInstance, ...]] = []

    def record(ctx: Context, instances: Sequence[AuraInstance]) -> int:
        seen.append(tuple(i.role for i in instances))
        return 0

    monkeypatch.setattr(aura_ids, "record_ids", record)
    ctx = make_ctx()
    assert cli.main(["neo4j", "aura", "record-ids"], lambda **_: ctx) == 0
    only_dev = ["neo4j", "aura", "record-ids", "--only", "dev"]
    assert cli.main(only_dev, lambda **_: ctx) == 0
    assert seen == [(Neo4jInstance.SCORED, Neo4jInstance.DEV), (Neo4jInstance.DEV,)]


def test_record_ids_failure_exits_nonzero(
    monkeypatch: pytest.MonkeyPatch, make_ctx: ContextFactory
) -> None:
    def fail(ctx: Context, instances: Sequence[AuraInstance]) -> int:
        raise InfraError("A read failed. No id file kept")

    monkeypatch.setattr(aura_ids, "record_ids", fail)
    ctx = make_ctx()
    assert cli.main(["neo4j", "aura", "record-ids"], lambda **_: ctx) == 1


def test_record_ids_for_one_instance_refuses_the_others_recorded_id(
    make_ctx: ContextFactory, tmp_path: Path
) -> None:
    folder = tmp_path / "scratch"
    folder.mkdir()
    (folder / "aura-1.dbid").write_text(f"{SCORED_DB}\n")
    ctx = make_ctx({"SCRATCH": str(folder)})
    with pytest.raises(InfraError, match="scored instance has the same database id"):
        aura_ids.record_ids(ctx, (DEV,), read=_reader({"dev": SCORED_DB}))
    assert not (folder / "aura-2.dbid").exists()


def test_record_ids_for_one_instance_allows_a_different_recorded_id(
    make_ctx: ContextFactory, tmp_path: Path
) -> None:
    folder = tmp_path / "scratch"
    folder.mkdir()
    (folder / "aura-1.dbid").write_text(f"{SCORED_DB}\n")
    ctx = make_ctx({"SCRATCH": str(folder)})
    aura_ids.record_ids(ctx, (DEV,), read=_reader({"dev": DEV_DB}))
    assert (folder / "aura-2.dbid").read_text().strip() == DEV_DB


def test_record_ids_for_one_instance_refuses_when_the_other_reaches_the_same_db(
    make_ctx: ContextFactory, tmp_path: Path
) -> None:
    """No file for the other instance exists. Its settings reach the same database."""
    folder = tmp_path / "scratch"
    ctx = make_ctx({"SCRATCH": str(folder)})
    read = _reader({"scored": SCORED_DB, "dev": SCORED_DB})
    with pytest.raises(InfraError, match="scored instance has the same database id"):
        aura_ids.record_ids(ctx, (DEV,), read=read)
    assert not (folder / "aura-2.dbid").exists()


def test_record_ids_for_one_instance_writes_only_its_own_file_after_the_cross_read(
    make_ctx: ContextFactory, tmp_path: Path
) -> None:
    folder = tmp_path / "scratch"
    ctx = make_ctx({"SCRATCH": str(folder)})
    read = _reader({"scored": SCORED_DB, "dev": DEV_DB})
    aura_ids.record_ids(ctx, (DEV,), read=read)
    assert [p.name for p in folder.iterdir()] == ["aura-2.dbid"]


def test_an_unreadable_recorded_file_raises_infra_error(
    make_ctx: ContextFactory, tmp_path: Path
) -> None:
    folder = tmp_path / "scratch"
    folder.mkdir()
    other = folder / "aura-1.dbid"
    other.write_text(SCORED_DB)
    other.chmod(0)
    old = folder / "aura-2.dbid"
    old.write_text("stale\n")
    ctx = make_ctx({"SCRATCH": str(folder)})
    try:
        with pytest.raises(InfraError, match=r"Could not read aura-1\.dbid"):
            aura_ids.record_ids(ctx, (DEV,), read=_reader({"dev": DEV_DB}))
        assert not old.exists()
    finally:
        other.chmod(0o600)
