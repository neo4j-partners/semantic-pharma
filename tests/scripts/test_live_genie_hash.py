"""Behavior of scripts/live/genie_hash.py on fakes: G's live space hash check
before G's block and at the batch close. No live call."""

import importlib
import json
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest
from databricks.sdk.errors import DatabricksError
from databricks.sdk.service.dashboards import GenieSpace

from pharma_infra.core.context import Context

REPO = Path(__file__).resolve().parents[2]
SPACE_ID = "01f1fake0space0id"
SPACE = GenieSpace(SPACE_ID, "fake", serialized_space=json.dumps({}))
Run = tuple[object, list[str], str]
Runner = Callable[..., Run]


class Genie:
    """A fake genie API: get_space returns ``space`` or raises ``error``."""

    def __init__(self, space: GenieSpace, error: Exception | None) -> None:
        self.space, self.error, self.calls = space, error, 0

    def get_space(self, space_id: str, include_serialized_space: bool) -> GenieSpace:
        assert (space_id, include_serialized_space) == (SPACE_ID, True)
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.space


class Workspace:
    def __init__(self, genie: Genie) -> None:
        self.genie = genie


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.syspath_prepend(str(REPO / "scripts" / "live"))
    for name in ("genie_hash", "r5_probes", "genie_baseline"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    return importlib.import_module("genie_hash")


@pytest.fixture
def run(
    script: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> Runner:
    """Run main on a fake workspace. ``pinned`` is the space's own hash unless
    given, and the ruling prefix is the pin's own; ``refuse`` makes the guard
    refuse."""

    def runner(
        *,
        argv: tuple[str, ...] = (),
        env: dict[str, str] | None = None,
        pinned: str = "",
        error: Exception | None = None,
        refuse: bool = False,
    ) -> Run:
        genie = Genie(SPACE, error)
        steps: list[str] = []
        settings = {"PHARMA_GENIE_SPACE_ID": SPACE_ID} if env is None else env

        def ready() -> None:
            steps.append("ready")
            if refuse:
                sys.exit("live script refused: not ready")

        def create(**kw: object) -> Context:
            steps.append("settings")
            return Context(env=settings, make_workspace=lambda e: Workspace(genie))

        pin = pinned or script.r5_probes.genie_baseline.space_sha256(SPACE)
        monkeypatch.setattr(script, "PINNED_SHA256", pin)
        monkeypatch.setattr(script.r5_probes, "PINNED_PREFIX", pin[:8])
        monkeypatch.setattr(script.guard, "require_ready", ready)
        monkeypatch.setattr(script.Context, "create", create)
        monkeypatch.setattr(sys, "argv", ["genie_hash.py", *argv])
        with pytest.raises(SystemExit) as stop:
            script.main()
        steps += ["read"] * genie.calls
        out = capsys.readouterr()
        return stop.value.code, steps, out.out + out.err

    return runner


def test_the_pin_is_the_r5_ruling_hash(script: ModuleType) -> None:
    assert script.PINNED_SHA256.startswith(script.r5_probes.PINNED_PREFIX)
    assert len(script.PINNED_SHA256) == 64
    assert int(script.PINNED_SHA256, 16) >= 0


def test_an_equal_hash_passes_with_one_read(run: Runner) -> None:
    code, steps, out = run()
    assert code == 0
    assert steps == ["ready", "settings", "read"]
    assert out.splitlines()[-1] == "genie read-back pass: hash equal"
    assert SPACE_ID not in out


def test_a_different_hash_fails_naming_both_prefixes(
    run: Runner, script: ModuleType
) -> None:
    pinned = script.r5_probes.PINNED_PREFIX + "0" * 56
    code, steps, out = run(pinned=pinned)
    live = script.r5_probes.genie_baseline.space_sha256(SPACE)
    assert code == 1
    assert steps == ["ready", "settings", "read"]
    last = out.splitlines()[-1]
    assert last.startswith("genie read-back FAIL: read-back hash differs")
    assert live[:8] in last
    assert pinned[:8] in last
    assert "update_time" in last
    assert SPACE_ID not in out


def test_a_failed_read_fails_by_type_only(run: Runner) -> None:
    code, _, out = run(error=DatabricksError(f"no space {SPACE_ID} on host-x"))
    assert code == 1
    assert out.splitlines()[-1] == (
        "genie read-back FAIL: read failed: DatabricksError"
    )
    assert SPACE_ID not in out
    assert "host-x" not in out


@pytest.mark.parametrize("argv", [("--space", SPACE_ID), ("x",)])
def test_any_argument_is_refused_before_the_guard(
    run: Runner, argv: tuple[str, ...]
) -> None:
    code, steps, _ = run(argv=argv)
    assert code == "genie hash refused: the script takes no arguments"
    assert steps == []


def test_the_guard_refuses_before_any_read(run: Runner) -> None:
    code, steps, _ = run(refuse=True)
    assert code == "live script refused: not ready"
    assert steps == ["ready"]


def test_an_unset_space_id_is_refused_before_any_read(run: Runner) -> None:
    code, steps, _ = run(env={})
    assert isinstance(code, str)
    assert code.startswith("genie hash refused: ")
    assert "PHARMA_GENIE_SPACE_ID" in code
    assert steps == ["ready", "settings"]


def test_a_pin_off_the_ruling_prefix_raises_before_the_guard(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps: list[str] = []
    monkeypatch.setattr(script, "PINNED_SHA256", "0" * 64)
    monkeypatch.setattr(script.guard, "require_ready", lambda: steps.append("ready"))
    monkeypatch.setattr(sys, "argv", ["genie_hash.py"])
    with pytest.raises(ValueError, match="does not start with d428dfd1"):
        script.main()
    assert steps == []
