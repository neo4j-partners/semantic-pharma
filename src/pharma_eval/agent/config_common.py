"""Environment checks for the agent commands."""

import os

from pharma_eval.warehouse.config import ConfigError


def require_env(name: str) -> str:
    """Return an environment variable or raise ConfigError naming it."""
    value = os.environ.get(name)
    if not value:
        raise ConfigError(f"environment variable {name} is not set")
    return value
