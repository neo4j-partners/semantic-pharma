"""A CI probe for task 0.13. It fails on purpose and must never merge."""

import pytest


def test_ci_probe_fails_on_purpose() -> None:
    pytest.fail("CI probe: this failure must block the Offline checks result")
