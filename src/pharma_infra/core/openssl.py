"""Refuse a live Fabric step when the Homebrew libssl is not OpenSSL 3.

The bundled msodbcsql18 driver opens this libssl and needs OpenSSL 3.
"""

import ctypes
import sys

from pharma_infra.core.context import InfraError

LIBSSL = "/opt/homebrew/opt/openssl/lib/libssl.dylib"
FIX = (
    "Repoint libssl.dylib and libcrypto.dylib in /opt/homebrew/opt/openssl/lib "
    "to openssl@3. See docs/runbooks/local-dev.md, section 'TLS on macOS'."
)


def require_openssl3() -> None:
    """Raise ``InfraError`` on macOS unless ``LIBSSL`` loads as OpenSSL 3."""
    if sys.platform != "darwin":
        return
    try:
        version_num = ctypes.CDLL(LIBSSL).OpenSSL_version_num
    except OSError as err:
        raise InfraError(f"cannot load {LIBSSL}: {err}. {FIX}") from err
    version_num.restype = ctypes.c_ulong
    major = version_num() >> 28
    if major != 3:
        raise InfraError(f"found OpenSSL {major} at {LIBSSL}, need 3. {FIX}")
