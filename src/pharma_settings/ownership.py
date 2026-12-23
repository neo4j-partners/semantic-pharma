"""``PHARMA_DEPLOYMENT_ID`` and the marker that shows who owns a live resource.

A command changes or deletes a live resource only when it can prove that the
resource belongs to this deployment. The proof is a marker in the resource's
comment or description, ``[semantic-pharma deployment=<id>]``, whose ID is this
deployment's, and target settings that match the resource. There are three
outcomes:

- ``owned``: the marker holds this deployment's ID and every target matches.
- ``not owned``: the marker holds another ID, or a target differs.
- ``cannot tell``: the marker is missing or malformed, or a setting that the
  check needs is unset.

Only ``owned`` may go on. This module reads only the values it is given. It
never loads the settings file and never calls a platform.
"""

from __future__ import annotations

import os
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

DEPLOYMENT_ID_VAR = "PHARMA_DEPLOYMENT_ID"

_ID = re.compile(r"[0-9a-f]{32}")
_MARKER_START = "[semantic-pharma deployment="
_MARKER = re.compile(re.escape(_MARKER_START) + rf"({_ID.pattern})\]")
_NEW_ID_HINT = "32 lowercase hex characters, for example from: openssl rand -hex 16"


class Ownership(StrEnum):
    OWNED = "owned"
    NOT_OWNED = "not owned"
    CANNOT_TELL = "cannot tell"


class DeploymentIdError(ValueError):
    """``PHARMA_DEPLOYMENT_ID`` holds something other than a deployment ID."""


@dataclass(frozen=True, slots=True)
class Verdict:
    """Who owns a resource, and why when the answer is not ``owned``."""

    ownership: Ownership
    reason: str = ""


OWNED = Verdict(Ownership.OWNED)


def new_deployment_id() -> str:
    """A random deployment ID."""
    return uuid.uuid4().hex


def deployment_id(env: Mapping[str, str] = os.environ) -> str | None:
    """This deployment's ID, or None when the setting is unset or empty.

    Any other value raises DeploymentIdError. The message never shows the value.
    """
    value = env.get(DEPLOYMENT_ID_VAR, "")
    if not value:
        return None
    if not _ID.fullmatch(value):
        raise DeploymentIdError(
            f"{DEPLOYMENT_ID_VAR} must be 32 lowercase hex characters, or unset"
        )
    return value


def marker(own_id: str) -> str:
    """The text that marks a resource as part of deployment ``own_id``."""
    return f"{_MARKER_START}{own_id}]"


def with_marker(text: str, own_id: str) -> str:
    """``text`` for a new resource, with the marker at the end."""
    return f"{text} {marker(own_id)}"


def _judge_marker(text: str | None, own_id: str | None) -> Verdict:
    found = _MARKER.findall(text or "")
    starts = (text or "").count(_MARKER_START)
    if not starts:
        return Verdict(Ownership.CANNOT_TELL, "it has no ownership marker")
    if starts != 1 or len(found) != 1:
        return Verdict(Ownership.CANNOT_TELL, "its ownership marker is malformed")
    if own_id is None:
        return Verdict(Ownership.CANNOT_TELL, f"{DEPLOYMENT_ID_VAR} is not set")
    if found[0] != own_id:
        return Verdict(
            Ownership.NOT_OWNED, "its ownership marker names another deployment"
        )
    return OWNED


def compare(what: str, actual: str | None, expected: str, setting: str) -> Verdict:
    """Compare one target of a resource with this deployment's ``setting``.

    Case is folded, since Azure and Fabric IDs differ only by case. The reason
    names the setting and never shows a value.
    """
    if not expected:
        return Verdict(Ownership.CANNOT_TELL, f"{setting} is not set")
    if not actual:
        return Verdict(Ownership.CANNOT_TELL, f"the platform reported no {what}")
    if actual.casefold() != expected.casefold():
        return Verdict(Ownership.NOT_OWNED, f"its {what} does not match {setting}")
    return OWNED


def judge(text: str | None, own_id: str | None, *targets: Verdict) -> Verdict:
    """Combine the marker in ``text`` with the ``targets`` that ``compare`` gave.

    One ``not owned`` decides, then one ``cannot tell``. The reason lists every
    check with the deciding outcome.
    """
    verdicts = (_judge_marker(text, own_id), *targets)
    for outcome in (Ownership.NOT_OWNED, Ownership.CANNOT_TELL):
        reasons = [v.reason for v in verdicts if v.ownership is outcome]
        if reasons:
            return Verdict(outcome, ", and ".join(reasons))
    return OWNED


def refusal(what: str, field: str, verdict: Verdict, own_id: str | None) -> str:
    """Why ``what`` stays untouched, and what a person can do about it.

    ``field`` is the text field that holds the marker, such as ``comment``.
    """
    if verdict.ownership is Ownership.NOT_OWNED:
        return (
            f"{what} does not belong to this deployment: {verdict.reason}. "
            "Point the settings at this deployment's own resources."
        )
    if own_id is None:
        fix = (
            f"set {DEPLOYMENT_ID_VAR} to {_NEW_ID_HINT}. Then add "
            f"{marker(f'<{DEPLOYMENT_ID_VAR}>')} with that ID to its {field}"
        )
    else:
        fix = f"make sure its {field} holds exactly one marker: {marker(own_id)}"
    return (
        f"Cannot tell whether {what} belongs to this deployment: {verdict.reason}. "
        f"Check it by hand on the platform. If it is yours, {fix}, and set every "
        "setting named above."
    )
