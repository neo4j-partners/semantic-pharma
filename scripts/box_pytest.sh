#!/usr/bin/env bash
# Run pytest from the path the B3 harness expects.
#
# eval/config/batches/b3.yaml and the guard tests name
# ~/projects/neo4j-field/semantic-pharma-b3. In a sandwright box the repo is at
# /work, and on a CI runner it is in the workspace, so the suite runs from a
# fresh copy at that path. On the laptop the repo already is that path, so
# pytest runs in place. Arguments go to pytest.
set -euo pipefail

src="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
dest="$HOME/projects/neo4j-field/semantic-pharma-b3"
marker="$dest.box-pytest-copy"
aura="$HOME/projects/neo4j-field/semantic-pharma/runs-local/aura1-db-id.txt"

if [ "$src" = "$(cd "$dest" 2>/dev/null && pwd -P || true)" ]; then
  cd "$src"
else
  if [ -e "$dest" ] && [ ! -e "$marker" ]; then
    echo "box_pytest: $dest exists and this script didn't make it; not replacing it" >&2
    exit 2
  fi
  rm -rf "$dest"
  mkdir -p "$dest"
  tar -C "$src" --exclude=./.venv -cf - . | tar -C "$dest" -xf -
  : > "$marker"
  cd "$dest"
fi

# Some tests read this file's path. Create it empty only if it is missing.
mkdir -p "$(dirname "$aura")"
[ -e "$aura" ] || : > "$aura"

exec uv run pytest "$@" < /dev/null
