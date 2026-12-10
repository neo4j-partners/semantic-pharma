"""The repo files a snippet opens, traced in a fresh interpreter [n-pin-inputs seq
M2, arm-runtime-inputs rule 3]. test_n_layer_inputs.py and
test_arm_runtime_inputs.py both use it."""

from __future__ import annotations

import json
import subprocess  # noqa: TID251 - seq M1 traces a fresh interpreter
import sys
from pathlib import Path

HOOK = """import json, os, sys
_opened = []
sys.addaudithook(lambda e, a: _opened.append(os.path.abspath(os.fsdecode(a[0])))
                 if e == "open" and isinstance(a[0], (str, bytes)) else None)
_out = None
"""


def traced(root: Path, snippet: str, *args: str) -> tuple[set[str], object]:
    """Run ``snippet`` in a fresh interpreter, with an open() audit hook installed
    before any import. Return the repo-relative paths it opened and the JSON value
    it left in ``_out``. No cache or import from this process can hide a read
    [seq M2 ruling on SHOULD-1]."""
    code = HOOK + snippet + "print(json.dumps([_opened, _out]))\n"
    run = subprocess.run(  # noqa: S603
        [sys.executable, "-I", "-B", "-c", code, *args],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
        stdin=subprocess.DEVNULL,
    )
    assert run.returncode == 0, run.stderr
    opened, out = json.loads(run.stdout.splitlines()[-1])
    paths = {Path(p) for p in opened}
    rel = {p.relative_to(root).as_posix() for p in paths if p.is_relative_to(root)}
    return rel, out


def opened_repo_files(root: Path, snippet: str, *args: str) -> set[str]:
    """The repo-relative paths ``snippet`` opened, as ``traced`` gives them."""
    return traced(root, snippet, *args)[0]
