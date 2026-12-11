"""The one rule that tells an infrastructure failure from a model mistake.

An infrastructure failure is a dropped connection, a timeout reaching the platform,
an HTTP 5xx, a 429 that is still there after the client's own retries, or a
Databricks CLI token refresh that could not reach the network.
The tool raises InfraError, the registry lets it through, and the runner ends the
run with infra_error set. Scoring leaves that run out, and the runner tries it again.

Everything else stays a tool error the model sees: bad SQL, an unknown table, a
permission denial, a read-only guard rejection, a tool input error, or a statement
that ran past the statement time limit.

Every backend calls is_infra_failure: the Databricks SQL backend that all three arms
share, the Genie client, the arm D tools through the SQL backend, and the
arm N Neo4j tools. The model client raises LLMError for these failures, which the
runner treats as infra. A request the AI Gateway refuses with any other 4xx raises
LLMRequestError instead, and the batch stops. A 400 or 413 whose text says the prompt
is too long is neither: the agent loop ends only that run, with stop_reason
context_too_long, and scoring gives it 0.

is_rate_limit tells a 429 apart by its status, for the load stop above 1 worker: a
Databricks SDK error, a SQL connector request error's http-code, LLMError's status, or
the Snowflake driver's TooManyRequests.

The Snowflake driver raises one class per retryable HTTP status, and keeps the class
when its own retries run out or sign-in rewrites the error. Its errno is the fallback:
290000 plus the HTTP status, or one of the driver's own connection codes. A statement
that ran past STATEMENT_TIMEOUT_IN_SECONDS is a ProgrammingError with the server's
code 630, which is_statement_timeout finds.
"""

from __future__ import annotations

import contextlib
import re
from functools import cache

# HTTP statuses that mean the platform failed, not the request.
TOO_MANY_REQUESTS = 429
SERVER_ERROR = 500

# The Databricks SDK turns every failed `databricks auth token` call into a plain
# IOError with this prefix, whatever the cause. The CLI is written in Go, so a network
# failure carries one of Go's network error texts, and a sign-in server that failed on
# its side shows as Go's oauth2 error with a 5xx status. Any other CLI failure, such
# as an expired login, stays a sign-in failure.
CLI_TOKEN_ERROR = "cannot get access token"
GO_NETWORK_ERRORS = (
    "dial tcp",
    "no such host",
    "connection refused",
    "connection reset",
    "network is unreachable",
    "i/o timeout",
    "tls handshake timeout",
    "context deadline exceeded",
    # A connection closed mid-request: Go reports io.ErrUnexpectedEOF as
    # "unexpected EOF". io.EOF has its own pattern below.
    "unexpected eof",
    "broken pipe",
    "http2: client connection lost",
)
GO_OAUTH_SERVER_ERROR = re.compile(r"oauth2: cannot fetch token: 5\d\d\b")
# Go's URL error quotes the URL, so io.EOF reads `Post "<url>": EOF`. The quote and
# the end check keep a name such as profile eof-prod from matching.
GO_URL_EOF = re.compile(r'": eof(?![\w-])')

# The Snowflake driver's errno for an HTTP status is this base plus the status, and its
# codes for a lost connection: closed, request failed and connect timeout
# (snowflake.connector.errorcode).
SNOWFLAKE_HTTP_ERRNO = 290000
HTTP_STATUSES = range(100, 600)
SNOWFLAKE_CONNECTION_ERRNOS = frozenset({250002, 250003, 251011})
# The server's code for a statement past its statement or warehouse timeout.
SNOWFLAKE_STATEMENT_TIMEOUT = 630

MAX_CAUSES = 10

# The Databricks SDK ends a 401 or 403 message, and a sign-in setup error, with
# ". Config: host=..., client_id=..., profile=..." and then ". Env: ...". It masks
# secrets, but the rest names the tenant, the principal and the profile. The model and
# the transcripts get the message without it.
SDK_DEBUG_INFO = re.compile(r"\. (?:Config|Env): .*\Z", re.DOTALL)


class InfraError(Exception):
    """A platform could not be reached or failed on its side. The run ends here."""


@cache
def _network_types() -> tuple[type[BaseException], ...]:
    """Exception types that always mean the connection or transport failed.

    The drivers are imported lazily, as the backends do, so a missing optional
    driver only removes its own types.
    """
    found: list[type[BaseException]] = [InfraError, ConnectionError, TimeoutError]
    with contextlib.suppress(ImportError):
        import requests

        found += [requests.ConnectionError, requests.Timeout]
    with contextlib.suppress(ImportError):
        from databricks.sql import exc as dbsql

        # RequestError covers retries that ran out, lost sessions and network
        # errors. A failed statement is ServerOperationError instead.
        found += [dbsql.InterfaceError, dbsql.OperationalError]
    with contextlib.suppress(ImportError):
        from neo4j.exceptions import (
            ConnectionAcquisitionTimeoutError,
            ServiceUnavailable,
            SessionExpired,
        )

        found += [ServiceUnavailable, SessionExpired, ConnectionAcquisitionTimeoutError]
    with contextlib.suppress(ImportError):
        from snowflake.connector import errors as sf

        # OperationalError covers lost requests, sign-in retries that ran out and TLS
        # failures. A failed statement is ProgrammingError instead. The rest are the
        # retryable 5xx and 429 classes, and 408 for a request that timed out.
        found += [
            sf.OperationalError,
            sf.InternalServerError,
            sf.BadGatewayError,
            sf.ServiceUnavailableError,
            sf.GatewayTimeoutError,
            sf.RequestTimeoutError,
            sf.TooManyRequests,
        ]
    return tuple(found)


def _http_status(exc: BaseException) -> int | None:
    """The HTTP status of a Databricks SDK error, or None for any other error."""
    from databricks.sdk.errors import STATUS_CODE_MAPPING, DatabricksError

    if not isinstance(exc, DatabricksError):
        return None
    # Each status has its own class and the finer classes subclass it, for
    # example ResourceExhausted under TooManyRequests.
    for status, error_type in STATUS_CODE_MAPPING.items():
        if isinstance(exc, error_type):
            return status
    return None


def _snowflake_status(exc: BaseException) -> int | None:
    """The HTTP status in a Snowflake driver error's errno, or None."""
    from snowflake.connector.errors import Error as SnowflakeError

    if not isinstance(exc, SnowflakeError):
        return None
    status = exc.errno - SNOWFLAKE_HTTP_ERRNO
    return status if status in HTTP_STATUSES else None


def _snowflake_infra(exc: BaseException) -> bool:
    from snowflake.connector.errors import Error as SnowflakeError

    if not isinstance(exc, SnowflakeError):
        return False
    status = _snowflake_status(exc)
    return exc.errno in SNOWFLAKE_CONNECTION_ERRNOS or (
        status is not None and (status == TOO_MANY_REQUESTS or status >= SERVER_ERROR)
    )


def is_statement_timeout(exc: BaseException) -> bool:
    """True when the Snowflake server canceled a statement at its time limit."""
    from snowflake.connector.errors import ProgrammingError

    return (
        isinstance(exc, ProgrammingError) and exc.errno == SNOWFLAKE_STATEMENT_TIMEOUT
    )


def _cli_token_network_error(exc: BaseException) -> bool:
    if not isinstance(exc, OSError):
        return False
    text = str(exc).lower()
    return text.startswith(CLI_TOKEN_ERROR) and (
        any(marker in text for marker in GO_NETWORK_ERRORS)
        or GO_URL_EOF.search(text) is not None
        or GO_OAUTH_SERVER_ERROR.search(text) is not None
    )


def _is_infra(exc: BaseException) -> bool:
    if (
        isinstance(exc, _network_types())
        or _cli_token_network_error(exc)
        or _snowflake_infra(exc)
    ):
        return True
    status = _http_status(exc)
    return status is not None and (
        status == TOO_MANY_REQUESTS or status >= SERVER_ERROR
    )


def is_infra_failure(exc: BaseException) -> bool:
    """True when exc, or an error it was raised from, is an infrastructure failure.

    The cause chain matters because the Databricks SDK raises TimeoutError or
    RuntimeError from the last 429 or 503 when its own retries run out.
    """
    current: BaseException | None = exc
    for _ in range(MAX_CAUSES):
        if current is None:
            return False
        if _is_infra(current):
            return True
        current = current.__cause__
    return False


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


def error_text(exc: BaseException) -> str:
    """The error message without the Databricks SDK's config dump."""
    return SDK_DEBUG_INFO.sub(".", str(exc))


def infra_error(where: str, exc: BaseException) -> InfraError:
    """An InfraError that names the platform and keeps the original error class."""
    return InfraError(f"{where}: {type(exc).__name__}: {error_text(exc)}")
