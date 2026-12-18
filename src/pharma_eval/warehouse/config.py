"""Shared configuration validation and endpoint normalization."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from pharma_semantic.shared import errors


class ConfigError(errors.ConfigError):
    """Raised when a config file is malformed or an environment variable is unset."""


def _load_yaml(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must hold a mapping")
    return data


def normalize_host(value: str) -> str:
    """The bare workspace host: no scheme, no path and no trailing slash."""
    host = value.strip()
    for scheme in ("https://", "http://"):
        if host.lower().startswith(scheme):
            host = host[len(scheme) :]
    host = host.rstrip("/")
    if not host or "/" in host:
        raise ConfigError(f"Databricks host {value!r} is not a workspace host or URL")
    return host
