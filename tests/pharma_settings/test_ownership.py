"""``PHARMA_DEPLOYMENT_ID`` and the ownership marker on live resources."""

from __future__ import annotations

import pytest

from pharma_settings.ownership import (
    DEPLOYMENT_ID_VAR,
    OWNED,
    DeploymentIdError,
    Ownership,
    Verdict,
    compare,
    deployment_id,
    judge,
    marker,
    new_deployment_id,
    refusal,
    with_marker,
)

OURS = "0123456789abcdef0123456789abcdef"
THEIRS = "f" * 32


@pytest.mark.parametrize("env", [{}, {DEPLOYMENT_ID_VAR: ""}])
def test_an_unset_or_empty_id_is_none(env: dict[str, str]) -> None:
    assert deployment_id(env) is None


def test_a_new_id_is_random_and_valid() -> None:
    first, second = new_deployment_id(), new_deployment_id()
    assert first != second
    assert deployment_id({DEPLOYMENT_ID_VAR: first}) == first


@pytest.mark.parametrize(
    "value",
    [OURS[:-1], OURS + "0", OURS.upper(), f" {OURS}", f"{OURS}\n", "x'; DROP TABLE t"],
)
def test_a_malformed_id_raises_and_is_never_shown(value: str) -> None:
    with pytest.raises(DeploymentIdError) as caught:
        deployment_id({DEPLOYMENT_ID_VAR: value})
    assert DEPLOYMENT_ID_VAR in str(caught.value)
    assert value not in str(caught.value)


def test_a_written_marker_reads_back_as_owned() -> None:
    text = with_marker("Demo data (C1)", OURS)
    assert text == f"Demo data (C1) [semantic-pharma deployment={OURS}]"
    assert judge(text, OURS) == OWNED


def test_a_marker_inside_edited_text_still_counts() -> None:
    assert judge(f"note {marker(OURS)} added later", OURS) == OWNED


def test_another_deployments_marker_is_not_owned() -> None:
    assert judge(marker(THEIRS), OURS).ownership is Ownership.NOT_OWNED


@pytest.mark.parametrize(
    "text",
    [
        None,
        "",
        "semantic-pharma demo data (C1)",
        OURS,
        marker(OURS)[:-1],
        marker(OURS[:-1]),
        marker(OURS.upper()),
        marker(OURS) + marker(OURS),
        marker(OURS) + marker(THEIRS),
        marker(OURS) + marker("broken"),
    ],
)
def test_a_missing_or_unclear_marker_cannot_tell(text: str | None) -> None:
    assert judge(text, OURS).ownership is Ownership.CANNOT_TELL


@pytest.mark.parametrize("text", [None, marker(OURS)])
def test_without_our_own_id_no_marker_proves_anything(text: str | None) -> None:
    assert judge(text, None).ownership is Ownership.CANNOT_TELL


def test_compare_ignores_case_and_never_shows_the_values() -> None:
    assert compare("workspace", "AB-1", "ab-1", "FABRIC_WORKSPACE_ID") == OWNED
    differs = compare("workspace", "ab-2", "ab-1", "FABRIC_WORKSPACE_ID")
    assert differs.ownership is Ownership.NOT_OWNED
    assert "FABRIC_WORKSPACE_ID" in differs.reason
    assert "ab-1" not in differs.reason
    assert "ab-2" not in differs.reason


@pytest.mark.parametrize(("actual", "expected"), [("ab-1", ""), (None, "ab-1")])
def test_compare_cannot_tell_when_a_side_is_missing(
    actual: str | None, expected: str
) -> None:
    verdict = compare("workspace", actual, expected, "FABRIC_WORKSPACE_ID")
    assert verdict.ownership is Ownership.CANNOT_TELL


DIFFERS = Verdict(Ownership.NOT_OWNED, "target differs")
UNKNOWN = Verdict(Ownership.CANNOT_TELL, "target unknown")


@pytest.mark.parametrize(
    ("text", "targets", "expected"),
    [
        (marker(OURS), (OWNED, OWNED), Ownership.OWNED),
        (marker(OURS), (OWNED, DIFFERS), Ownership.NOT_OWNED),
        (marker(OURS), (OWNED, UNKNOWN), Ownership.CANNOT_TELL),
        (marker(OURS), (UNKNOWN, DIFFERS), Ownership.NOT_OWNED),
        (marker(THEIRS), (OWNED, UNKNOWN), Ownership.NOT_OWNED),
        ("no marker", (OWNED, OWNED), Ownership.CANNOT_TELL),
        ("no marker", (DIFFERS,), Ownership.NOT_OWNED),
    ],
)
def test_the_marker_and_every_target_must_agree(
    text: str, targets: tuple[Verdict, ...], expected: Ownership
) -> None:
    assert judge(text, OURS, *targets).ownership is expected


def test_the_reason_lists_every_deciding_check() -> None:
    reason = judge("no marker", OURS, UNKNOWN, OWNED).reason
    assert "no ownership marker" in reason
    assert "target unknown" in reason


def test_a_refusal_gives_the_exact_marker_to_add() -> None:
    message = refusal("Catalog c", "comment", judge("", OURS), OURS)
    assert "Catalog c" in message
    assert "comment" in message
    assert marker(OURS) in message


def test_a_refusal_without_an_id_says_how_to_set_one() -> None:
    message = refusal("Catalog c", "comment", judge("", None), None)
    assert DEPLOYMENT_ID_VAR in message
    assert "openssl rand -hex 16" in message


def test_a_refusal_for_another_deployment_never_offers_the_marker() -> None:
    message = refusal("Catalog c", "comment", judge(marker(THEIRS), OURS), OURS)
    assert "does not belong" in message
    assert marker(OURS) not in message
    assert THEIRS not in message
