"""Recognize rate limits from the agent model and warehouse clients."""

from __future__ import annotations

from pharma_eval.warehouse.errors import (
    MAX_CAUSES,
    TOO_MANY_REQUESTS,
    _http_status,
    _snowflake_status,
)


def _rate_limited(exc: BaseException) -> bool:
    from databricks.sql import exc as dbsql
    from snowflake.connector import errors as sf

    from pharma_eval.agent.llm import LLMError

    if isinstance(exc, LLMError):
        return exc.status == TOO_MANY_REQUESTS
    if isinstance(exc, dbsql.RequestError):
        return exc.context.get("http-code") == TOO_MANY_REQUESTS
    if isinstance(exc, sf.TooManyRequests):
        return True
    if isinstance(exc, sf.Error):
        return _snowflake_status(exc) == TOO_MANY_REQUESTS
    return _http_status(exc) == TOO_MANY_REQUESTS


def is_rate_limit(exc: BaseException) -> bool:
    """True when exc, or an error it was raised from, is an HTTP 429 refusal."""
    current: BaseException | None = exc
    for _ in range(MAX_CAUSES):
        if current is None:
            return False
        if _rate_limited(current):
            return True
        current = current.__cause__
    return False
