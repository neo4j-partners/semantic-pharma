"""The live script guard: it refuses only when scripts/live/ has a local change."""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

_LIVE = Path(__file__).resolve().parents[2] / "scripts" / "live"


def _guard(
    mp: pytest.MonkeyPatch, status: str
) -> tuple[ModuleType, list[tuple[str, ...]]]:
    spec = importlib.util.spec_from_file_location("live_guard", _LIVE / "guard.py")
    assert spec is not None and spec.loader is not None
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    calls: list[tuple[str, ...]] = []

    def git(*args: str) -> str:
        calls.append(args)
        return status if args[0] == "status" else "some-branch"

    mp.setattr(guard, "git", git)
    return guard, calls


def test_a_clean_scripts_folder_passes_in_any_checkout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    guard, calls = _guard(monkeypatch, "")
    guard.require_ready()
    assert guard.failures() == []
    assert calls[-1] == ("status", "--porcelain", "--", "scripts/live")


def test_a_local_change_in_scripts_live_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    guard, _ = _guard(monkeypatch, " M scripts/live/bench.py")
    with pytest.raises(SystemExit) as caught:
        guard.require_ready()
    assert str(caught.value) == "live script refused: scripts/live/ has a local change"
