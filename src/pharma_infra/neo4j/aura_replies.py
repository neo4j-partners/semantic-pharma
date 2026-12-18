"""The JSON that ``neo4j-cli aura instance`` prints, as typed models.

Each reply is either ``{"data": ...}`` or the bare value. Every parser here
unwraps that, validates the rest and raises InfraError when the shape is wrong.
The errors name the fields that failed and never quote the reply, which can hold
the initial password.

``neo4j-cli`` also prints ``--format toon``. That format is made for models to
read, not for programs, so every call asks for ``--format json``.
"""

from __future__ import annotations

import json

from pydantic import BaseModel, ConfigDict, ValidationError

from pharma_infra.core.context import InfraError


class _Reply(BaseModel):
    """A reply object. Fields the code does not read are ignored."""

    model_config = ConfigDict(extra="ignore", frozen=True, strict=True)


class InstanceInfo(_Reply):
    """``instance get``. A recorded reply from a running instance holds no
    ``connection_url``, so it stays optional."""

    id: str
    name: str | None = None
    status: str | None = None
    connection_url: str | None = None
    vector_optimized: bool | None = None


class InstanceSummary(_Reply):
    """One item of ``instance list``."""

    id: str | None = None
    name: str | None = None


class CreatedInstance(_Reply):
    """``instance create``. The password is shown once, here."""

    id: str | None = None
    connection_url: str | None = None
    username: str | None = None
    password: str | None = None


class DbmsCredential(_Reply):
    """One item of ``neo4j-cli credential dbms list``. The reply also holds the
    password, which is never read."""

    name: str
    uri: str | None = None


def _unwrap(payload: object) -> object:
    """``.data // .``: the ``data`` member when it is set, else the whole reply."""
    if isinstance(payload, dict) and payload.get("data") not in (None, False):
        return payload["data"]
    return payload


def _fields(err: ValidationError) -> str:
    """The names of the failed fields, never their values."""
    errors = err.errors(include_input=False, include_url=False)
    return ", ".join(
        ".".join(str(part) for part in e["loc"]) or "reply" for e in errors
    )


def _load(text: str, what: str) -> object:
    try:
        return _unwrap(json.loads(text))
    except json.JSONDecodeError as err:
        raise InfraError(f"{what} did not print JSON ({err.msg})") from None


def _model[M: _Reply](model: type[M], payload: object, what: str) -> M:
    try:
        return model.model_validate(payload)
    except ValidationError as err:
        raise InfraError(
            f"{what} printed an unexpected reply (check: {_fields(err)})"
        ) from None


def parse_info(text: str) -> InstanceInfo:
    """The reply of ``instance get``."""
    what = "neo4j-cli aura instance get"
    return _model(InstanceInfo, _load(text, what), what)


def parse_instances(text: str) -> list[InstanceSummary]:
    """The reply of ``instance list``. A reply that is not a list of instances
    raises, so it is never read as no instances."""
    what = "neo4j-cli aura instance list"
    items = _load(text, what)
    if isinstance(items, dict):
        items = list(items.values())
    if not isinstance(items, list):
        raise InfraError(f"{what} did not print a list of instances")
    return [_model(InstanceSummary, item, what) for item in items]


def parse_credentials(text: str) -> list[DbmsCredential]:
    """The reply of ``credential dbms list``. A reply that is not a list raises,
    so it is never read as no credentials. JSON ``null`` is an empty list, as
    Go prints a nil slice."""
    what = "neo4j-cli credential dbms list"
    items = _load(text, what)
    if items is None:
        return []
    if not isinstance(items, list):
        raise InfraError(f"{what} did not print a list of credentials")
    return [_model(DbmsCredential, item, what) for item in items]


def parse_created(text: str) -> CreatedInstance | None:
    """The reply of ``instance create``, or None when it is not a JSON instance.
    The caller keeps the raw output, which may hold the only copy of the
    password."""
    try:
        payload = _unwrap(json.loads(text))
    except json.JSONDecodeError:
        return None
    try:
        return CreatedInstance.model_validate(payload)
    except ValidationError:
        return None
