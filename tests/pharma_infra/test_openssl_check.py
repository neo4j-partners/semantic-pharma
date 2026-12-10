import ctypes
import sys
from unittest.mock import Mock, call

import pytest

from pharma_infra.core import openssl
from pharma_infra.core.context import InfraError

FIX = ("openssl@3", "libcrypto.dylib", "docs/runbooks/local-dev.md", "TLS on macOS")
CASES = [
    ("linux", 4 << 28, ""),
    ("darwin", 0x30500010, ""),
    ("darwin", 4 << 28, "found OpenSSL 4"),
    ("darwin", None, "image not found"),
]


@pytest.mark.parametrize(("platform", "num", "refusal"), CASES)
def test_require_openssl3(
    monkeypatch: pytest.MonkeyPatch, platform: str, num: int | None, refusal: str
) -> None:
    lib = Mock(**{"OpenSSL_version_num.return_value": num})
    load = Mock(return_value=lib, side_effect=None if num else OSError(refusal))
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(ctypes, "CDLL", load)
    if refusal:
        with pytest.raises(InfraError) as caught:
            openssl.require_openssl3()
        assert all(part in str(caught.value) for part in (refusal, *FIX)), caught.value
    else:
        openssl.require_openssl3()
    assert load.call_args_list == [call(openssl.LIBSSL)] * (platform == "darwin")
    restype_set = lib.OpenSSL_version_num.restype is ctypes.c_ulong
    assert restype_set == (platform == "darwin" and num is not None)
