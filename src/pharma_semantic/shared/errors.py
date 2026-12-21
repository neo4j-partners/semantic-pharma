"""The error base that every package's config errors share."""

from __future__ import annotations


class ConfigError(ValueError):
    """A config file, setting or environment variable is missing or malformed.

    ``pharma_load.config.ConfigError`` and
    ``pharma_semantic.neo4j.config.SettingsError`` subclass it, so a caller can
    catch both as one type.
    """
