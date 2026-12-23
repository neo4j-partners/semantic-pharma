"""``pharma-infra databricks catalogs`` with a fake Unity Catalog API.

``create`` and ``delete`` change a catalog only when its comment carries this
deployment's marker. Both catalogs are checked before the first change.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest
from databricks.sdk.errors import NotFound, PermissionDenied
from databricks.sdk.service.catalog import CatalogInfo, VolumeType

from pharma_infra import cli
from pharma_infra.core.context import InfraConfigError, InfraError
from pharma_infra.databricks import catalogs
from pharma_settings import read_env_file, update_env
from pharma_settings.ownership import DEPLOYMENT_ID_VAR, deployment_id, marker

DEMO_SCHEMAS = ["biz", "core", "mart", "raw_3p", "ref", "sandbox", "staging"]
SEMANTIC_SCHEMAS = ["metrics", "ref", "tools", "memory"]
EVERYTHING = {
    "pharma_demo",
    "pharma_semantic",
    "pharma_demo.staging.parquet",
    *(f"pharma_demo.{s}" for s in DEMO_SCHEMAS),
    *(f"pharma_semantic.{s}" for s in SEMANTIC_SCHEMAS),
}

OURS = "0123456789abcdef0123456789abcdef"
OWNED_ENV = {DEPLOYMENT_ID_VAR: OURS}
BAD_COMMENTS = {
    "not owned": marker("f" * 32),
    "no marker": "semantic-pharma demo data (C1)",
    "malformed marker": marker(OURS)[:-1],
    "no comment": None,
}


@dataclass
class FakeUC:
    """A metastore: the full names that exist, and every change made.

    Every object carries this deployment's marker unless ``comments`` or
    ``errors`` names it.
    """

    existing: set[str] = field(default_factory=set)
    comments: dict[str, str | None] = field(default_factory=dict)
    errors: dict[str, Exception] = field(default_factory=dict)
    calls: list[tuple[Any, ...]] = field(default_factory=list)

    def _get(self, name: str) -> Any:
        if name in self.errors:
            raise self.errors[name]
        if name not in self.existing:
            raise NotFound(f"{name} does not exist")
        return CatalogInfo(name=name, comment=self.comments.get(name, marker(OURS)))

    def client(self) -> Any:
        def create_catalog(name: str, **kwargs: Any) -> None:
            self.calls.append(("catalog", name, kwargs))

        return SimpleNamespace(
            catalogs=SimpleNamespace(
                get=self._get,
                create=create_catalog,
                delete=lambda name, force: self.calls.append(("drop", name, force)),
            ),
            schemas=SimpleNamespace(
                get=self._get,
                create=lambda name, catalog: self.calls.append(
                    ("schema", f"{catalog}.{name}")
                ),
            ),
            volumes=SimpleNamespace(
                read=self._get,
                create=lambda *args, **kwargs: self.calls.append(
                    ("volume", args, kwargs)
                ),
            ),
        )


@pytest.fixture
def uc() -> FakeUC:
    return FakeUC()


def test_create_makes_everything(make_ctx, uc, tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert catalogs.run(make_ctx(workspace=uc.client()), "create") == 0
    stored = read_env_file(tmp_path / ".env")
    own_id = deployment_id(stored)
    assert own_id is not None
    comment = f"semantic-pharma demo data (C1) {marker(own_id)}"
    demo = {"comment": comment, "storage_root": None}
    assert uc.calls[0] == ("catalog", "pharma_demo", demo)
    assert [c[1] for c in uc.calls if c[0] == "schema"] == [
        *(f"pharma_demo.{s}" for s in DEMO_SCHEMAS),
        *(f"pharma_semantic.{s}" for s in SEMANTIC_SCHEMAS),
    ]
    assert uc.calls[8][:2] == ("catalog", "pharma_semantic")
    assert uc.calls[8][2]["comment"].endswith(marker(own_id))
    assert uc.calls[-1] == (
        "volume",
        ("pharma_demo", "staging", "parquet", VolumeType.MANAGED),
        {"comment": "Parquet staging for the Databricks loader"},
    )
    assert (
        stored["PHARMA_STAGING_VOLUME_PATH"] == "/Volumes/pharma_demo/staging/parquet"
    )


def test_create_skips_what_exists(make_ctx, uc) -> None:  # type: ignore[no-untyped-def]
    uc.existing = set(EVERYTHING)
    catalogs.run(make_ctx(OWNED_ENV, workspace=uc.client()), "create")
    assert uc.calls == []


def test_create_keeps_a_set_deployment_id(make_ctx, uc, tmp_path) -> None:  # type: ignore[no-untyped-def]
    catalogs.run(make_ctx(OWNED_ENV, workspace=uc.client()), "create")
    assert uc.calls[0][2]["comment"].endswith(marker(OURS))
    assert DEPLOYMENT_ID_VAR not in read_env_file(tmp_path / ".env")


def test_create_never_replaces_an_id_that_the_shell_hides(  # type: ignore[no-untyped-def]
    make_ctx, uc, tmp_path
) -> None:
    update_env({DEPLOYMENT_ID_VAR: OURS}, tmp_path / ".env")
    ctx = make_ctx({DEPLOYMENT_ID_VAR: ""}, workspace=uc.client())
    with pytest.raises(InfraConfigError, match=DEPLOYMENT_ID_VAR):
        catalogs.run(ctx, "create")
    assert uc.calls == []
    assert read_env_file(tmp_path / ".env")[DEPLOYMENT_ID_VAR] == OURS


def test_create_stops_on_a_malformed_id(make_ctx, uc) -> None:  # type: ignore[no-untyped-def]
    ctx = make_ctx({DEPLOYMENT_ID_VAR: "not-an-id"}, workspace=uc.client())
    with pytest.raises(InfraConfigError, match=DEPLOYMENT_ID_VAR):
        catalogs.run(ctx, "create")
    assert uc.calls == []


@pytest.mark.parametrize("action", ["create", "delete"])
@pytest.mark.parametrize("name", ["pharma_demo", "pharma_semantic"])
@pytest.mark.parametrize("comment", BAD_COMMENTS.values(), ids=BAD_COMMENTS)
def test_one_catalog_without_our_marker_stops_every_change(  # type: ignore[no-untyped-def]
    make_ctx, uc, action, name, comment
) -> None:
    uc.existing = {"pharma_demo", "pharma_semantic"}
    uc.comments = {name: comment}
    with pytest.raises(InfraError, match=f"catalog {name} ") as caught:
        catalogs.run(make_ctx(OWNED_ENV, workspace=uc.client()), action)
    assert "This command changed nothing." in str(caught.value)
    assert uc.calls == []


def test_a_refusal_lists_every_refused_catalog(make_ctx, uc) -> None:  # type: ignore[no-untyped-def]
    uc.existing = {"pharma_demo", "pharma_semantic"}
    uc.comments = {"pharma_demo": None, "pharma_semantic": marker("f" * 32)}
    with pytest.raises(InfraError) as caught:
        catalogs.run(make_ctx(OWNED_ENV, workspace=uc.client()), "delete")
    message = str(caught.value)
    assert "Cannot tell whether catalog pharma_demo" in message
    assert "catalog pharma_semantic does not belong" in message


@pytest.mark.parametrize("action", ["create", "delete"])
def test_without_a_deployment_id_an_existing_catalog_is_refused(  # type: ignore[no-untyped-def]
    make_ctx, uc, tmp_path, action
) -> None:
    uc.existing = {"pharma_demo"}
    with pytest.raises(InfraError, match=DEPLOYMENT_ID_VAR):
        catalogs.run(make_ctx(workspace=uc.client()), action)
    assert uc.calls == []
    assert not (tmp_path / ".env").exists()


@pytest.mark.parametrize("action", ["create", "delete"])
@pytest.mark.parametrize("name", ["pharma_demo", "pharma_semantic"])
def test_a_failed_catalog_read_is_not_a_missing_catalog(  # type: ignore[no-untyped-def]
    make_ctx, uc, tmp_path, action, name
) -> None:
    uc.existing = {"pharma_demo", "pharma_semantic"} - {name}
    uc.errors = {name: PermissionDenied("no access")}
    with pytest.raises(PermissionDenied):
        catalogs.run(make_ctx(OWNED_ENV, workspace=uc.client()), action)
    assert uc.calls == []
    assert not (tmp_path / ".env").exists()


def test_create_uses_the_storage_root(make_ctx, uc) -> None:  # type: ignore[no-untyped-def]
    env = {"DATABRICKS_CATALOG_STORAGE_ROOT": "abfss://uc@acct.dfs.core.windows.net/"}
    catalogs.run(make_ctx(env, workspace=uc.client()), "create")
    roots = [c[2]["storage_root"] for c in uc.calls if c[0] == "catalog"]
    assert roots == [
        "abfss://uc@acct.dfs.core.windows.net/pharma_demo",
        "abfss://uc@acct.dfs.core.windows.net/pharma_semantic",
    ]


def test_show_prints_both_catalogs(make_ctx, uc, capsys) -> None:  # type: ignore[no-untyped-def]
    uc.existing = set(EVERYTHING)
    assert catalogs.run(make_ctx(workspace=uc.client()), "show") == 0
    captured = capsys.readouterr()
    assert '"name": "pharma_demo"' in captured.out
    assert '"name": "pharma_semantic"' in captured.out
    assert captured.err.count(": present") == len(EVERYTHING)
    assert ": missing" not in captured.err


def test_show_reports_everything_missing_then_fails(make_ctx, uc, capsys) -> None:  # type: ignore[no-untyped-def]
    gone = {"pharma_demo", "pharma_demo.ref", "pharma_semantic.tools"}
    uc.existing = EVERYTHING - gone
    with pytest.raises(InfraError, match="Missing: ") as raised:
        catalogs.run(make_ctx(workspace=uc.client()), "show")
    captured = capsys.readouterr()
    assert '"name": "pharma_semantic"' in captured.out
    assert '"name": "pharma_demo"' not in captured.out
    assert "Catalog pharma_demo: missing" in captured.err
    assert "Schema pharma_demo.ref: missing" in captured.err
    assert "Schema pharma_semantic.tools: missing" in captured.err
    assert "Volume pharma_demo.staging.parquet: present" in captured.err
    assert captured.err.count(": present") == len(EVERYTHING) - len(gone)
    assert all(name in str(raised.value) for name in gone)


def test_delete_drops_semantic_then_demo(make_ctx, uc, asker, tmp_path) -> None:  # type: ignore[no-untyped-def]
    uc.existing = {"pharma_demo", "pharma_semantic"}
    path = "/Volumes/pharma_demo/staging/parquet"
    update_env({"PHARMA_STAGING_VOLUME_PATH": path}, tmp_path / ".env")
    ctx = make_ctx(OWNED_ENV, workspace=uc.client(), assume_yes=False)
    catalogs.run(ctx, "delete")
    assert uc.calls == [
        ("drop", "pharma_semantic", True),
        ("drop", "pharma_demo", True),
    ]
    assert "every schema, table and volume" in asker.prompts[0]
    assert read_env_file(tmp_path / ".env")["PHARMA_STAGING_VOLUME_PATH"] == ""


def test_delete_warns_when_the_shell_still_sets_the_path(  # type: ignore[no-untyped-def]
    make_ctx, uc, tmp_path, capsys
) -> None:
    uc.existing = {"pharma_demo", "pharma_semantic"}
    update_env({"PHARMA_STAGING_VOLUME_PATH": "/Volumes/file"}, tmp_path / ".env")
    ctx = make_ctx(
        {**OWNED_ENV, "PHARMA_STAGING_VOLUME_PATH": "/Volumes/shell"},
        workspace=uc.client(),
    )
    catalogs.run(ctx, "delete")
    stored = read_env_file(tmp_path / ".env")
    assert stored["PHARMA_STAGING_VOLUME_PATH"] == "/Volumes/file"
    err = capsys.readouterr().err
    warns = [line for line in err.splitlines() if "WARN" in line]
    assert warns == [
        f"WARN: PHARMA_STAGING_VOLUME_PATH in {tmp_path / '.env'} holds a "
        "different volume path. Keeping it.",
        "WARN: PHARMA_STAGING_VOLUME_PATH is still set in your shell. "
        "Unset it there too.",
    ]
    assert "/Volumes/file" not in err


def test_dry_run_delete_writes_nothing(make_ctx, tmp_path, capsys) -> None:  # type: ignore[no-untyped-def]
    path = "/Volumes/pharma_demo/staging/parquet"
    update_env({"PHARMA_STAGING_VOLUME_PATH": path}, tmp_path / ".env")
    before = (tmp_path / ".env").read_text()
    assert catalogs.run(make_ctx(dry_run=True), "delete") == 0
    assert (tmp_path / ".env").read_text() == before
    assert "Would write PHARMA_STAGING_VOLUME_PATH" in capsys.readouterr().err


def test_delete_does_not_warn_for_a_path_from_the_file(  # type: ignore[no-untyped-def]
    make_ctx, uc, tmp_path, capsys
) -> None:
    path = "/Volumes/pharma_demo/staging/parquet"
    update_env({"PHARMA_STAGING_VOLUME_PATH": path}, tmp_path / ".env")
    catalogs.run(make_ctx(workspace=uc.client()), "delete")
    assert "WARN" not in capsys.readouterr().err


def test_delete_skips_a_missing_catalog(make_ctx, uc, capsys) -> None:  # type: ignore[no-untyped-def]
    uc.existing = {"pharma_demo"}
    catalogs.run(make_ctx(OWNED_ENV, workspace=uc.client()), "delete")
    assert uc.calls == [("drop", "pharma_demo", True)]
    assert "Catalog pharma_semantic does not exist." in capsys.readouterr().err


def test_delete_stops_when_the_user_says_no(make_ctx, uc, asker, tmp_path) -> None:  # type: ignore[no-untyped-def]
    asker.answer = "no"
    uc.existing = {"pharma_demo", "pharma_semantic"}
    with pytest.raises(InfraError, match="Stopped by user"):
        catalogs.run(make_ctx(workspace=uc.client(), assume_yes=False), "delete")
    assert uc.calls == []
    assert not (tmp_path / ".env").exists()


@pytest.mark.parametrize("action", ["create", "show", "delete"])
def test_dry_run_calls_nothing(make_ctx, tmp_path, capsys, action) -> None:  # type: ignore[no-untyped-def]
    # No workspace client: any API call would fail on None.
    assert catalogs.run(make_ctx(dry_run=True), action) == 0
    assert not (tmp_path / ".env").exists()
    captured = capsys.readouterr()
    checks = captured.err.count("is not checked. If it exists, a live run requires")
    assert checks == (0 if action == "show" else 2)
    if action == "create":
        assert f"Would write {DEPLOYMENT_ID_VAR} to" in captured.err
        assert "+ create managed volume pharma_demo.staging.parquet" in captured.err
    if action == "delete":
        assert "+ delete catalog pharma_demo with everything in it" in captured.err
    if action == "show":
        assert json.loads(captured.out.split("}")[0] + "}") == {"name": "pharma_demo"}


def test_cli_rejects_extra_arguments() -> None:
    args = cli.build_parser().parse_args(["databricks", "catalogs", "show"])
    assert (args.command, args.action) == ("catalogs", "show")
    for argv in (["show", "extra"], ["stop"]):
        with pytest.raises(SystemExit):
            cli.build_parser().parse_args(["databricks", "catalogs", *argv])
