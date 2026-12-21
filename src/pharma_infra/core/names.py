"""C1 defaults and the fixed schema and role names shared by infra commands.

Physical names come from the environment at command execution. Schema and
benchmark role identifiers stay fixed.
"""

from __future__ import annotations

from pharma_settings.resources import BENCHMARK_ROLES, DEFAULT_NAMES

PHARMA_DEMO_CATALOG = DEFAULT_NAMES.data_catalog
PHARMA_SEMANTIC_CATALOG = DEFAULT_NAMES.semantic_catalog
PHARMA_DEMO_SCHEMAS = ("biz", "core", "mart", "raw_3p", "ref", "sandbox")
PHARMA_SEMANTIC_SCHEMAS = ("metrics", "ref", "tools", "memory")
PHARMA_ROLES = BENCHMARK_ROLES

# The Databricks loader reads PHARMA_STAGING_VOLUME_PATH, built from these.
STAGING_SCHEMA = "staging"
STAGING_VOLUME = "parquet"

# Smoke-test objects. pharma-infra teardown smoke removes every one of them.
SMOKE_SCHEMA = "p1_smoke"
