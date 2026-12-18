"""Shared transport failures and warehouse statement errors."""

from __future__ import annotations

import re

import requests
from databricks.sdk import errors as sdk_errors
from databricks.sql import exc as dbsql
from neo4j.exceptions import (
    ConnectionAcquisitionTimeoutError,
    ServiceUnavailable,
    SessionExpired,
)
from snowflake.connector import errors as sf

# HTTP statuses that mean the platform failed, not the request.
TOO_MANY_REQUESTS = 429
SERVER_ERROR = 500

# The Databricks SDK turns every failed `databricks auth token` call into a plain
# IOError with this prefix, whatever the cause. The CLI is written in Go, so a network
# failure carries one of Go's network error texts, and a sign-in server that failed on
# its side shows as Go's oauth2 error with a 5xx status. Any other CLI failure, such
# as an expired login, stays a sign-in failure.
CLI_FAILURE_PREFIX = "cannot get access token"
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

    def __init__(self, message: str, *, statement_id: str | None = None) -> None:
        super().__init__(message)
        self.statement_id = statement_id


NETWORK_ERRORS = (
    InfraError,
    ConnectionError,
    TimeoutError,
    requests.ConnectionError,
    requests.Timeout,
    dbsql.InterfaceError,
    dbsql.OperationalError,
    ServiceUnavailable,
    SessionExpired,
    ConnectionAcquisitionTimeoutError,
    sf.OperationalError,
    sf.InternalServerError,
    sf.BadGatewayError,
    sf.ServiceUnavailableError,
    sf.GatewayTimeoutError,
    sf.RequestTimeoutError,
    sf.TooManyRequests,
)


def _http_status(exc: BaseException) -> int | None:
    """The HTTP status of a Databricks SDK error, or None for any other error."""

    if not isinstance(exc, sdk_errors.DatabricksError):
        return None
    # Each status has its own class and the finer classes subclass it, for
    # example ResourceExhausted under TooManyRequests.
    try:
        mapping = sdk_errors.STATUS_CODE_MAPPING
    except AttributeError as error:
        raise ImportError("Databricks SDK lacks STATUS_CODE_MAPPING") from error
    for status, error_type in mapping.items():
        if isinstance(exc, error_type):
            return status
    return None


def _snowflake_status(exc: BaseException) -> int | None:
    """The HTTP status in a Snowflake driver error's errno, or None."""

    if not isinstance(exc, sf.Error):
        return None
    status = exc.errno - SNOWFLAKE_HTTP_ERRNO
    return status if status in HTTP_STATUSES else None


def _snowflake_infra(exc: BaseException) -> bool:
    if not isinstance(exc, sf.Error):
        return False
    status = _snowflake_status(exc)
    return exc.errno in SNOWFLAKE_CONNECTION_ERRNOS or (
        status is not None and (status == TOO_MANY_REQUESTS or status >= SERVER_ERROR)
    )


def is_statement_timeout(exc: BaseException) -> bool:
    """True when the Snowflake server canceled a statement at its time limit."""

    return (
        isinstance(exc, sf.ProgrammingError)
        and exc.errno == SNOWFLAKE_STATEMENT_TIMEOUT
    )


def _cli_token_network_error(exc: BaseException) -> bool:
    if not isinstance(exc, OSError):
        return False
    text = str(exc).lower()
    return text.startswith(CLI_FAILURE_PREFIX) and (
        any(marker in text for marker in GO_NETWORK_ERRORS)
        or GO_URL_EOF.search(text) is not None
        or GO_OAUTH_SERVER_ERROR.search(text) is not None
    )


def _is_infra(exc: BaseException) -> bool:
    if (
        isinstance(exc, NETWORK_ERRORS)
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


def error_text(exc: BaseException) -> str:
    """The error message without the Databricks SDK's config dump."""
    return SDK_DEBUG_INFO.sub(".", str(exc))


def infra_error(where: str, exc: BaseException) -> InfraError:
    """An InfraError that names the platform and keeps the original error class."""
    return InfraError(f"{where}: {type(exc).__name__}: {error_text(exc)}")
