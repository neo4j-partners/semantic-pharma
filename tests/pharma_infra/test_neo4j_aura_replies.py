"""The typed models of the neo4j-cli aura instance replies."""

from __future__ import annotations

import json

import pytest

from pharma_infra.core.context import InfraError
from pharma_infra.neo4j import aura_replies

from ._aura_fakes import RECORDED_GET


def _text(payload: object) -> str:
    return json.dumps(payload)


def test_the_recorded_get_reply_is_read() -> None:
    info = aura_replies.parse_info(_text(RECORDED_GET))
    assert (info.id, info.name, info.status) == ("0a1b2c3d", "aws-context", "running")
    assert info.vector_optimized is True
    assert info.connection_url is None


def test_a_bare_get_reply_is_read_like_a_wrapped_one() -> None:
    bare = aura_replies.parse_info(_text(RECORDED_GET["data"]))
    assert bare == aura_replies.parse_info(_text(RECORDED_GET))


def test_a_get_reply_without_the_vector_field_is_none_not_false() -> None:
    info = aura_replies.parse_info(_text({"data": {"id": "x1"}}))
    assert info.vector_optimized is None


def test_a_get_reply_without_an_id_raises_and_names_the_field() -> None:
    with pytest.raises(InfraError, match=r"unexpected reply \(check: id\)"):
        aura_replies.parse_info(_text({"data": {"name": "n"}}))


def test_a_vector_field_that_is_text_raises() -> None:
    reply = {"data": {"id": "x1", "vector_optimized": "true"}}
    with pytest.raises(InfraError, match="vector_optimized"):
        aura_replies.parse_info(_text(reply))


def test_an_error_never_quotes_the_reply() -> None:
    reply = {"data": {"id": 5, "password": "hunter2-secret"}}
    with pytest.raises(InfraError) as caught:
        aura_replies.parse_info(_text(reply))
    assert "hunter2-secret" not in str(caught.value)


def test_text_that_is_not_json_raises() -> None:
    with pytest.raises(InfraError, match="did not print JSON"):
        aura_replies.parse_info("data:\n  id: 0a1b2c3d\n")


def test_a_list_reply_is_read_as_a_list_or_a_mapping() -> None:
    items = [{"id": "a", "name": "one"}, {"id": "b", "name": "two"}]
    expected = [("a", "one"), ("b", "two")]
    as_list = aura_replies.parse_instances(_text({"data": items}))
    as_map = aura_replies.parse_instances(
        _text({"data": dict(zip("ab", items, strict=True))})
    )
    assert [(i.id, i.name) for i in as_list] == expected
    assert as_map == as_list


def test_an_empty_list_is_no_instances() -> None:
    assert aura_replies.parse_instances(_text({"data": []})) == []


@pytest.mark.parametrize("reply", ['"text"', "7", "true"])
def test_a_list_reply_that_is_not_a_list_raises(reply: str) -> None:
    with pytest.raises(InfraError, match="did not print a list of instances"):
        aura_replies.parse_instances(reply)


def test_a_list_item_that_is_not_an_object_raises() -> None:
    with pytest.raises(InfraError, match="unexpected reply"):
        aura_replies.parse_instances(_text({"data": ["a"]}))


def test_a_created_reply_holds_the_login() -> None:
    body = {"id": "i1", "connection_url": "neo4j+s://i1", "username": "neo4j",
            "password": "pw"}  # fmt: skip
    for payload in ({"data": body}, body):
        created = aura_replies.parse_created(_text(payload))
        assert created is not None
        assert (created.id, created.password) == ("i1", "pw")


@pytest.mark.parametrize("text", ["not json", "[1]", '{"data": {"id": 5}}'])
def test_a_created_reply_of_the_wrong_shape_is_none(text: str) -> None:
    assert aura_replies.parse_created(text) is None


# The shape of `neo4j-cli credential dbms list --format json` (v1.20.0), as
# printed on 2026-12-17, with the password and instance id replaced.
RECORDED_CREDENTIALS = [
    {"database_name": "neo4j", "default": False, "embed_credential": "",
     "name": "semantic-pharma-aura-1", "password": "hunter2-secret",
     "uri": "neo4j+s://4e5f6a7b.databases.neo4j.io", "username": "neo4j"},
]  # fmt: skip


def test_the_recorded_credential_list_is_read() -> None:
    [item] = aura_replies.parse_credentials(_text(RECORDED_CREDENTIALS))
    assert (item.name, item.uri) == (
        "semantic-pharma-aura-1",
        "neo4j+s://4e5f6a7b.databases.neo4j.io",
    )
    assert "hunter2-secret" not in repr(item)


@pytest.mark.parametrize("reply", ["[]", "null"])
def test_an_empty_credential_list_is_no_credentials(reply: str) -> None:
    assert aura_replies.parse_credentials(reply) == []


@pytest.mark.parametrize("reply", ['"text"', '{"name": "x"}', "7"])
def test_a_credential_list_that_is_not_a_list_raises(reply: str) -> None:
    with pytest.raises(InfraError, match="did not print a list of credentials"):
        aura_replies.parse_credentials(reply)


def test_a_credential_without_a_name_raises_and_never_quotes_it() -> None:
    reply = [{"uri": "bolt://x", "password": "hunter2-secret"}]
    with pytest.raises(InfraError, match=r"check: name") as caught:
        aura_replies.parse_credentials(_text(reply))
    assert "hunter2-secret" not in str(caught.value)
