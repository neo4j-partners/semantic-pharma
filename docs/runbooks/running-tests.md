# Running the tests

This runbook shows how to run the test suite and the other offline checks on a laptop. Every command here is free. None of them needs a cloud account, a key or a network connection to a service.

## Key facts

- **Size:** The suite holds about 4,540 tests. A full run takes 3 to 5 minutes on a laptop.
- **Docker tests:** 13 tests start a local Neo4j container. A plain run leaves them out.
- **No network:** pytest-socket blocks every connection except to `localhost`. A test cannot reach Azure, Databricks, Fabric, Aura or a model by mistake.
- **No real settings:** `tests/conftest.py` gives every test an empty env file and removes the `AZURE_*`, `DATABRICKS_*`, `ARM_*`, `FAB_*`, `MSI_*` and `IDENTITY_*` variables. It also refuses to build a live AI Gateway client and refuses to fetch an Azure token.
- **Configuration:** `pyproject.toml` configures pytest, ruff and mypy, so the commands need no extra flags.

## Prerequisites

- The project installed with step 1 of `local-dev.md`. That runbook also lists the uv and Python versions.
- Docker, only for the Docker tests.

## Run the whole suite

```bash
uv run pytest
```

The run ends with a line such as `4542 passed, 13 deselected`. The 13 deselected tests are the Docker tests.

Add `-q` for shorter output. Add `--durations=10` to list the ten slowest tests.

## Run part of the suite

Run only what you changed while you work. Run the whole suite once, before you push.

| What to run | Command |
| --- | --- |
| One folder | `uv run pytest tests/pharma_eval` |
| One file | `uv run pytest tests/pharma_eval/test_plan.py` |
| One test, by node id | `uv run pytest tests/pharma_eval/test_plan.py::test_committed_plans_name_no_absolute_path` |
| One case of a parametrized test | `uv run pytest "tests/pharma_eval/test_arm_runtime_inputs.py::test_each_arm_reads_no_repo_file_outside_its_pins[N]"` |
| Tests whose name matches a word | `uv run pytest -k genie` |
| Only the tests that failed last time | `uv run pytest --lf` |
| Stop at the first failure | `uv run pytest -x` |

Quote a node id that holds square brackets. zsh reads the brackets as a file pattern otherwise.

## Test folders

Each folder under `tests/` matches a package or folder of the repo.

| Folder | What it tests |
| --- | --- |
| `tests/pharma_data` | The fictional data set and the golden answers |
| `tests/pharma_load` | Loading the data into Databricks and Fabric, with DuckDB fakes |
| `tests/pharma_semantic_shared` | The shared knowledge and the checks that both layers carry the same facts |
| `tests/pharma_semantic_databricks` | The Databricks layer and the arm D tools |
| `tests/pharma_semantic_neo4j` | The Neo4j layer and the arm N tools |
| `tests/pharma_eval` | The agent, the run plans and the scoring |
| `tests/pharma_infra` | The cloud setup commands, with fake shells and clients |
| `tests/pharma_settings` | Settings and Databricks profiles |
| `tests/scripts` | The scripts in `scripts/`, including the live scripts, with fakes |

The files at the top of `tests/` check the guards themselves: the network block, the env scrub and the recorded Azure fixtures.

## Run the Docker tests

Start Docker first. Then run:

```bash
uv run pytest -m docker
```

The tests share one Neo4j container and remove it at the end. `PHARMA_NEO4J_TEST_IMAGE` picks another image. They touch no cloud resource. They skip with "Docker is not available" when no Docker daemon is running.

Start no other container while they run. A second container can run the Docker host out of memory.

To run every test, Docker tests included, clear the marker filter:

```bash
uv run pytest -m ""
```

## Run the lint, format and type checks

```bash
uv run ruff check
uv run ruff format --check
uv run mypy
```

`uv run ruff format` without `--check` rewrites the files in place.

## Run the offline preflight

The script runs `pytest`, `ruff check`, `ruff format --check`, `mypy` and `lint-imports` in that order. It stops at the first one that fails and exits with that step's code, or 124 when a step times out. Each step has its own timeout and runs with stdin closed. It prints one line per step and writes each step's output to a mode 600 log in `dev-preflight/` under `SCRATCH`. Run it before any live step.

```bash
uv run python scripts/dev/preflight.py
```

## Run the same checks as CI

The "Offline checks" job in `.github/workflows/ci.yml` runs on every push to `main` and on every pull request. A pull request into `main` needs it to pass. This is the full list in CI order:

```bash
uv lock --check
uv run deptry .
uv run lint-imports
uv run ruff check
uv run python scripts/check_ruff_baseline.py
uv run ruff format --check
uv run mypy
uv run python scripts/check_mypy_overrides.py
uv run mypy --strict scripts/check_ruff_baseline.py scripts/check_mypy_overrides.py
uv run pytest -m "not docker"
```

- **`uv lock --check`:** This check fails when `uv.lock` does not match `pyproject.toml`.
- **`deptry`:** This check fails when an import has no declared dependency, or a declared dependency is unused.
- **`lint-imports`:** This check fails when an import breaks a rule in `[tool.importlinter]`.
- **`check_ruff_baseline.py`:** This script fails when a per-file ignore in `pyproject.toml` no longer matches any finding.
- **`check_mypy_overrides.py`:** This script checks the mypy overrides in `pyproject.toml` the same way.

CI also runs `pip-audit` against PyPI's advisory service. It is the one step that needs the network, so it runs only in CI.

CI starts pytest through `scripts/box_pytest.sh`, and so do sandwright's boxes. The script runs `uv run pytest` from its own checkout with the arguments you pass, so either command works on the laptop.

## Run the checks before each commit

pre-commit runs the fast checks from the list above before each commit. It leaves out pytest and the vulnerability audit. Install it once per clone:

```bash
uv run pre-commit install
```

Run it on every file without a commit:

```bash
uv run pre-commit run --all-files
```

## Known slow tests

Two `lakehouse-get` cases of `tests/pharma_infra/test_fabric_workspace.py::test_a_failed_create_step_saves_only_what_exists` take about 30 seconds each. Every other test takes under 5 seconds.

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| uv warns that `VIRTUAL_ENV` does not match the project environment | Another virtual environment is active in the shell. | Run `deactivate`, or `unset VIRTUAL_ENV`, then run the command again. |
| A test fails with `SocketBlockedError` or `SocketConnectBlockedError` | The test, or the code it calls, opened a network connection. | Give the test a fake client. Do not widen `--allow-hosts`. |
| A test fails with `LiveClientInTests` or `RealCredentialError` | The test reached a real client or asked for a real Azure token. The guard in `tests/conftest.py` stopped it. | Patch a fake client or credential into the test. |
| The Docker tests skip | No Docker daemon is running. | Start Docker, or leave them out with `-m "not docker"`. |
| `zsh: no matches found` for a node id | zsh read the square brackets in the id as a file pattern. | Put the node id in quotes. |
