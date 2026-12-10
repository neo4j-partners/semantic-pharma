# Local development runbook

This runbook builds everything that runs on your laptop. You generate the data set and the golden answers, compile the Databricks and Neo4j layers, preview the cloud steps as dry runs and run a fake eval.

![Pipeline](../images/pipeline.svg)

For the design, read `../architecture.md` and `../pipeline.md`. For the two layers, read `../knowledge-layers.md`. For scoring, read `../evaluation.md`.

## Before you start

- **Cost:** Every step here is free. No step calls Azure, Databricks, Fabric, Neo4j Aura or a model.
- **uv:** You need `uv` on your `PATH`. Every command runs through `uv run`.
- **Python:** The project accepts Python 3.13 or 3.14. `.python-version` asks for 3.14. `uv` downloads it when your machine lacks it.
- **Clone:** You need a clone of the repo. Run every command from the repo root, because the default paths are relative to it.
- **Docker:** Docker is optional. Only the Docker tests need it. See `running-tests.md`.

The cloud work lives in other runbooks:

- Fabric and Databricks setup, loads and deploys: `fabric-databricks.md`.
- The Neo4j Aura graph: `neo4j-aura.md`.
- The real eval runs and scoring: `run-eval.md`.

## Steps

### 1. Install the environment

`uv sync` creates `.venv/` and installs the project with its `dev` group. The second command checks that the console scripts work.

```bash
uv sync
uv run pharma-data -h
```

### 2. Generate the data set

`pharma-data generate` writes 29 Databricks tables and 14 Fabric tables as parquet under `data/`. It also writes the reference sets and `data/manifest.json`. The defaults are `--seed 42` and `--out data`, and the run takes a few seconds.

```bash
uv run pharma-data generate
```

The command prints the output folder and the `manifest_hash`. The same seed always writes the same bytes and the same hash. Keep the default seed. The eval refuses to run when the golden answers come from another manifest. `data/` is gitignored.

### 3. Compute the golden answers

`pharma-data golden` reads `data/` and writes the answer key with DuckDB. The defaults are `--data data` and `--out eval/golden`.

```bash
uv run pharma-data golden
```

The command writes `eval/golden/golden_answers.json` and `eval/golden/check_rule_changes.md`. With seed 42 the files match the committed ones, so `git status` stays clean.

### 4. Validate the shared knowledge

`pharma-knowledge validate` checks every name in `semantic/shared/knowledge/` against the manifest. It prints the errors, the warnings and a count, and exits 0 when there are no errors. Add `--quiet` to hide the warnings.

```bash
uv run pharma-knowledge validate --manifest data/manifest.json
```

### 5. Import the reference sets

`pharma-knowledge import-reference` checks the reference sets in `data/knowledge/` against the manifest. It then copies them to `semantic/shared/knowledge/reference/` with an `index.json`. `pharma-neo build` reads these files.

```bash
uv run pharma-knowledge import-reference
```

The `reference/` folder is committed. Run the import again only after the data changes. A clean `git status` afterwards shows that your data matches the committed sets.

### 6. Write the table contract

`pharma-knowledge contracts` validates the knowledge first. It then writes `contracts/tables.json` with one entry per table. The default output folder is `contracts`.

```bash
uv run pharma-knowledge contracts --manifest data/manifest.json
```

### 7. Compile the Databricks layer

`pharma-dbx compile` turns the shared knowledge and the manifest into the arm D artifacts: the SQL, the metric views, the Genie space and the deploy plan. `--data data` makes it read the reference rows from `data/knowledge/`. The output goes to the gitignored `data/semantic/databricks`, and the live deploy reads its plan from there. The second command prints the layer snapshot hash of that folder.

```bash
uv run pharma-dbx compile --manifest data/manifest.json --data data --out data/semantic/databricks
uv run pharma-dbx snapshot --dir data/semantic/databricks
```

Never compile `data/` into `semantic/databricks/`. The committed tree there is compiled from the test fixtures on purpose, and a test checks it against them. The two compiles differ only in the manifest hash, the reference rows and the prior decision. Both give the same layer snapshot hash.

### 8. Preview the Databricks deploy

`pharma-dbx deploy --dry-run` prints every SQL statement and API call in the plan and makes no call. The step count goes to stderr. This block writes the full plan, the `metadata` phase alone and the ABAC governance variant to three files.

```bash
PLAN=data/semantic/databricks/deploy_plan.json
uv run pharma-dbx deploy --plan "$PLAN" --dry-run > /tmp/deploy-plan.sql
uv run pharma-dbx deploy --plan "$PLAN" --dry-run --only metadata > /tmp/deploy-metadata.sql
uv run pharma-dbx deploy --plan "$PLAN" --dry-run --governance abac > /tmp/deploy-abac.sql
```

- **Phases:** `--only` takes `build`, `metadata` or `knowledge`.
- **Governance:** The default is `direct`. The `abac` section first creates the governed tag `pharma_governance`, which its policies match.

The live deploy is in `fabric-databricks.md`.

### 9. Preview the Neo4j build

`pharma-neo build --dry-run` builds the load plan from `data/`, the manifest and the shared knowledge. It prints the expected count for each node label and relationship type. It never connects to Neo4j.

```bash
uv run pharma-neo build --dry-run
```

The Cypher files in `semantic/neo4j/` are written by hand. `semantic/neo4j/README.md` describes them. The real `build`, `check`, `snapshot` and `serve` commands need a Neo4j database. See `neo4j-aura.md`.

### 10. Preview the cloud resources

Every `pharma-infra` command takes `--dry-run` after the command name. A dry run prints each `az`, `fab` or SQL command and runs none of them. Lookups return placeholders, and a dry run writes no smoke log.

```bash
uv run pharma-infra fabric capacity show --dry-run
uv run pharma-infra fabric workspace show --dry-run
uv run pharma-infra fabric smoke-load --dry-run
uv run pharma-infra fabric load --dry-run
uv run pharma-infra fabric principals show --dry-run
uv run pharma-infra databricks smoke-federation --dry-run
```

`pharma-infra` reads the root `.env` when that file exists, so the printed commands show your real names and ids. To see placeholders instead, put `PHARMA_ENV_FILE=.env.sample` in front of a command, for example `PHARMA_ENV_FILE=.env.sample uv run pharma-infra fabric capacity show --dry-run`. A `PHARMA_ENV_FILE` that names a missing file stops the command with an error. The real commands are in `fabric-databricks.md`.

### 11. Run the fake eval

`pharma-eval dry-run` runs arms W, D and N on one dev question from `eval/questions/dev.yaml`. It uses fake SQL backends, a fake Genie client and a fake model, then validates the run records. `--results-dir` is required.

```bash
uv run pharma-eval dry-run --results-dir /tmp/dry
```

The command writes `runs.jsonl`, `raw/` and `transcripts/` under the results folder. The cost on each line comes from fake token counts. No API call happens. `--arms` picks other arms from W, D, N, K and G.

### 12. Run the tests

A plain run leaves out the Docker tests and takes 3 to 5 minutes. `running-tests.md` covers the Docker tests, single tests, lint, type checks and the CI list.

```bash
uv run pytest
```

## Where outputs land

| Command | Output | In git |
| --- | --- | --- |
| `pharma-data generate` | `data/databricks/`, `data/fabric/dbo/`, `data/knowledge/`, `data/manifest.json` | No |
| `pharma-data golden` | `eval/golden/golden_answers.json`, `eval/golden/check_rule_changes.md` | Yes |
| `pharma-knowledge import-reference` | `semantic/shared/knowledge/reference/` | Yes |
| `pharma-knowledge contracts` | `contracts/tables.json` | Yes |
| `pharma-dbx compile --out data/semantic/databricks` | `data/semantic/databricks/` | No |
| `pharma-eval dry-run` | The `--results-dir` folder | No |
| `pharma-dbx deploy --dry-run`, `pharma-neo build --dry-run`, `pharma-infra ... --dry-run` | The terminal, or the file you redirect to | No |

## Check it worked

```bash
git --no-pager status --short -- eval/golden contracts semantic
uv run pharma-knowledge validate --manifest data/manifest.json --quiet
uv run pharma-dbx snapshot --dir data/semantic/databricks
uv run pharma-dbx snapshot --dir semantic/databricks
```

- **Git:** The status line prints nothing. Your data matches the committed golden answers, contracts and reference sets.
- **Knowledge:** The validate command exits 0.
- **Snapshots:** The two snapshot commands print the same hash.

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `pharma-knowledge` or `pharma-dbx` reports that `data/manifest.json` is missing | The data set has not been generated yet. `data/` is not in git. | Run `uv run pharma-data generate`. |
| `pharma-neo: imported reference sets missing: ...` | `pharma-neo build` reads `semantic/shared/knowledge/reference/`, and that folder is missing. | Run `uv run pharma-knowledge import-reference`, or restore it with `git checkout semantic/shared/knowledge/reference`. |
| `pharma-dbx compile` stops with `ReferenceImportError: ... no imported rows` | Without `--data`, compile reads the imported reference files. Those files are missing. | Add `--data data`, or run `uv run pharma-knowledge import-reference` first. |
| `git status` shows changes in `eval/golden/` after `pharma-data golden` | The data set came from a seed other than 42. | Run `uv run pharma-data generate` with the default seed, then `uv run pharma-data golden`. |
| `git status` shows changes in `semantic/databricks/` after a compile | The compile wrote real-data output into the fixture tree. | Run `git checkout semantic/databricks`, then compile again with `--out data/semantic/databricks`. |
| A `pharma-infra` dry run prints real resource names | The command read the root `.env`. | Put `PHARMA_ENV_FILE=.env.sample` in front of the command. |
| `uv sync` cannot find a matching Python | The project accepts only Python 3.13 or 3.14. | Run `uv python install 3.14`, then `uv sync`. |
| "OpenSSL library could not be loaded" on macOS | The Fabric ODBC driver loads only OpenSSL 1.0, 1.1 or 3. | See "Fabric SQL and OpenSSL 4" below. |

## TLS on macOS

Two TLS fixes keep the live steps working on a Mac. Certificate checks stay on in both.

### Aura certificate

- **Error:** A connection to Aura fails with `self-signed certificate in certificate chain`.
- **Cause:** Python's default CA file, `/private/etc/ssl/cert.pem`, lacks SSL.com TLS RSA Root CA 2022. That root signs Aura's certificate. The `certifi` bundle has it.
- **Fix:** `connect()` in `src/pharma_semantic/neo4j/graph.py` trusts the certifi bundle for every `+s` URI. You need no setting.
- **Rule:** Never use `neo4j+ssc://`. Never turn off certificate checks.

### Fabric SQL and OpenSSL 4

Opening Fabric SQL fails with `OpenSSL library could not be loaded, make sure OpenSSL 1.0, 1.1, or 3.0 is installed`. The ODBC driver bundled in `mssql-python` opens only the unversioned `libssl.dylib` and `libcrypto.dylib` in `/opt/homebrew/opt/openssl/lib`. Homebrew now points that folder to openssl@4, and the driver rejects OpenSSL 4.

`src/pharma_infra/core/openssl.py` runs before each live Fabric step. It refuses unless `libssl.dylib` loads as OpenSSL 3. Pick one of the two fixes below.

**Quick fix:** Set `DYLD_LIBRARY_PATH` in the shell that runs the Fabric step. A git-ignored `.envrc` can set it for you through direnv. Keep secrets out of `.envrc`. macOS strips `DYLD_*` variables when a command runs through a protected binary such as `/bin/zsh`, so this fix does not reach every command.

```bash
export DYLD_LIBRARY_PATH="$(brew --prefix openssl@3)/lib"
```

**Lasting fix:** Point the unversioned openssl@4 links to the openssl@3 files. This changes files in the Homebrew Cellar. Installed programs load the versioned `.4` files, so they are not affected.

```bash
OPENSSL3_LIB="$(brew --prefix openssl@3)/lib"
OPENSSL4_LIB="$(brew --prefix openssl@4)/lib"
ln -sfn "$OPENSSL3_LIB/libssl.dylib" "$OPENSSL4_LIB/libssl.dylib"
ln -sfn "$OPENSSL3_LIB/libcrypto.dylib" "$OPENSSL4_LIB/libcrypto.dylib"
```

**Check:** The link must name openssl@3, for example `/opt/homebrew/opt/openssl@3/lib/libssl.dylib`.

```bash
readlink "$(brew --prefix openssl@4)/lib/libssl.dylib"
```

**Upgrade risk:** A `brew upgrade`, `brew reinstall` or `brew link --overwrite` of openssl@4 restores the old links. Fabric SQL then fails again. Run the lasting fix again.

**Undo:** This block restores the openssl@4 links.

```bash
OPENSSL4_LIB="$(brew --prefix openssl@4)/lib"
ln -sfn libssl.4.dylib "$OPENSSL4_LIB/libssl.dylib"
ln -sfn libcrypto.4.dylib "$OPENSSL4_LIB/libcrypto.dylib"
```
