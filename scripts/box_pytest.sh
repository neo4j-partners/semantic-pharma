#!/usr/bin/env bash
# Run pytest from the checkout this script lives in. Arguments go to pytest.
#
# CI's Offline checks job and the [tests] command in orchestrator.toml call it.
# In a sandwright box the checkout is /work. On a CI runner it is the workspace.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

exec uv run pytest "$@" < /dev/null
