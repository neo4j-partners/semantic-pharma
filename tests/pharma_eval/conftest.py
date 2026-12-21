"""Shared fixtures. Every client here is a fake; no test touches a network."""

from __future__ import annotations

from pathlib import Path

import pytest

from pharma_eval.warehouse.principals import Principal
from pharma_settings.roles import Role

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def root() -> Path:
    return ROOT


@pytest.fixture
def principal() -> Principal:
    return Principal(role=Role.FIELD_SALES, name="sp-test-field-sales")
