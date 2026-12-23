# Set up the Neo4j Aura graph

This runbook creates the Aura instance for arm N, loads the knowledge layer into it, checks the counts and takes a snapshot. Run every command from the repository root.

![Knowledge compile](../images/knowledge-compile.svg)

## Quick start

Each block acts on both instances. Add `--only scored` or `--only dev` to act on one. Add `--dry-run` to print the `neo4j-cli` commands and call nothing. The steps below explain each block.

Create both instances, write both logins to `.env` and record both database ids:

```bash
uv run pharma-infra neo4j aura create
```

Show the status and run a query on both:

```bash
uv run pharma-infra neo4j aura show
uv run pharma-infra neo4j aura smoke
```

Record the database ids again after a login changed:

```bash
uv run pharma-infra neo4j aura record-ids
```

Pause both instances to stop the Aura cost. `stop` is the same action. One confirm covers both:

```bash
uv run pharma-infra neo4j aura pause
```

Resume both. The command records the database ids again:

```bash
uv run pharma-infra neo4j aura resume
```

Delete both instances and their data after one confirm:

```bash
uv run pharma-infra neo4j aura delete
```

Act on one instance only:

```bash
uv run pharma-infra neo4j aura pause --only dev
uv run pharma-infra neo4j aura resume --only scored
```

Rebuild instance 2 and check it. The block needs `SCRATCH` and the ids from `record-ids`:

```bash
: "${SCRATCH:?set SCRATCH to your scratch folder}"
PHARMA_NEO4J_INSTANCE=dev uv run pharma-neo build --expect-db-id "$(cat "$SCRATCH/aura-2.dbid")"
PHARMA_NEO4J_INSTANCE=dev uv run pharma-neo check
```

Reset instance 1 to the frozen run commit, as [Reset instance 1](#reset-instance-1) explains:

```bash
: "${SCRATCH:?set SCRATCH to your scratch folder}"
PHARMA_NEO4J_INSTANCE=scored uv run pharma-neo reset --expect-db-id "$(cat "$SCRATCH/aura-1.dbid")"
```

## Before you start

- **Standing rule:** The project keeps two Aura instances. Both stay running through a scored run. `aura pause`, `aura resume` and `aura delete` exist. Each asks once, for both instances, before it acts. Run them only when the plan for the run calls for it.
- **Tools:** You need `uv` and the `neo4j-cli` binary on your `PATH`. `pharma-infra neo4j aura` stops with an error when `neo4j-cli` is missing. Each action acts on both instances at once. `--only scored` or `--only dev` picks one. Every action but `smoke` and `record-ids` refuses when the two instances share a name or a recorded id, also with `--only`. [local-dev.md](local-dev.md) sets up the Python environment.
- **Aura login:** You need an Aura API client id and secret from the Aura console. `neo4j-cli` stores them as an `aura-client` credential. You also need your Aura organization id and project id.
- **Data:** `data/manifest.json` and the parquet files under `data/` must exist. Step 6 writes them.
- **Warehouse load:** The graph build does not need the Databricks and Fabric load. The eval run needs it, because arm N runs warehouse SQL on both platforms. See [fabric-databricks.md](fabric-databricks.md).
- **Scratch folder:** The id steps write files under `SCRATCH`. Set it to your scratch folder, outside the repository.
- **TLS:** Python's default CA file lacks the SSL.com 2022 root, so the driver trusts the certifi bundle. Never use `neo4j+ssc`, and never turn off certificate checks. "TLS on macOS" in [local-dev.md](local-dev.md#tls-on-macos) explains the fix.
- **Cost:** Step 4 creates a paid instance on the Professional tier. Steps 5 and 10 to 14 touch the live instance and cost nothing extra. The rates are in [Cost](#cost).

### Settings

Every command reads the root `.env` when it starts. A variable set in the shell wins over the file. Copy `.env.sample` to `.env` if the file does not exist yet.

| Variable | Used for |
|---|---|
| `AURA_ORGANIZATION_ID`, `AURA_PROJECT_ID` | The Aura organization and project. `create` requires both. The other actions pass them when they are set. Otherwise `neo4j-cli` uses its `aura workspace use` default. |
| `AURA_TIER` | `free` or `professional`. The default is `professional`, created vector-optimized. `create` stops if a new instance does not report the vector-optimized configuration. A second `create` finds that instance by name, only warns, and records its ids, so delete it and create it again, or enable the configuration in the console. |
| `AURA_INSTANCE_NAME` | The name of instance 1. The default is `semantic-pharma`. |
| `AURA_CLOUD_PROVIDER` | The cloud for Professional. The default is `azure`. |
| `AURA_REGION` | The region for Professional, for example `eastus`. Professional requires it. |
| `AURA_MEMORY` | The Professional memory size. The default is `4GB`. |
| `AURA_CLIENT_CREDENTIAL` | A stored `aura-client` credential. Leave it empty to use the default credential. |
| `AURA_DBMS_CREDENTIAL` | The stored Bolt profile of instance 1 that `aura smoke` uses. The default is `semantic-pharma-aura`. |
| `AURA_INSTANCE_ID` | The id of instance 1. `create` writes it. `show`, `pause`, `resume` and `delete` need it. `delete` empties it. |
| `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD` | The login of instance 1. `create` writes all three and never prints the password. |
| `NEO4J_DATABASE` | The database. The default is `neo4j`. |
| `TWO_AURA_INSTANCE_ID` | The id of instance 2. `create` writes it, and `delete` empties it. |
| `TWO_AURA_INSTANCE_NAME` | The name of instance 2. The default is `semantic-pharma-dev`. |
| `TWO_AURA_DBMS_CREDENTIAL` | The stored Bolt profile of instance 2. The default is `semantic-pharma-dev-aura`. |
| `TWO_NEO4J_URI`, `TWO_NEO4J_USERNAME`, `TWO_NEO4J_PASSWORD`, `TWO_NEO4J_DATABASE` | The login of instance 2. Only the dev selector reads them. `create` writes the first three. |
| `PHARMA_NEO4J_INSTANCE` | The instance selector. `scored` or unset reads `NEO4J_*`, which is instance 1. `dev` reads `TWO_NEO4J_*`, which is instance 2, with no fallback. Set it in the shell only. `pharma-neo` refuses it from `.env`. |

### Key facts

- **Instance command:** `uv run pharma-infra neo4j aura` creates, shows, pauses, resumes, smoke-tests and deletes both Aura instances through `neo4j-cli`. It also records their database ids.
- **Graph command:** `uv run pharma-neo` builds the graph, checks it, resets it, snapshots it and serves the tools.
- **Graph source:** The graph comes from the shared knowledge in `semantic/shared/knowledge/` and the generated data in `data/`, read through `data/manifest.json`. `pharma-neo build` reads the local parquet files. It does not query Databricks or Fabric.
- **Graph size:** The plan holds about 480 nodes and 800 relationships. This size fits Aura Free.
- **Cypher files:** `semantic/neo4j/schema.cypher` and `semantic/neo4j/load.cypher` are written by hand and reviewed. The build fills only the label slots of `load.cypher`.
- **Table metadata:** The Table and Column nodes come from `data/manifest.json`. A live reader over the warehouse `information_schema` is planned but not built.
- **Tool data path:** The `get_context`, `describe_object`, `join_path` and `check_policy` tools read only the graph. `query_metric`, `trace_supply_exposure` and `shortest_bom_path` also run SQL on the warehouse. `get_reference` reads the graph for an imported set and the warehouse for a warehouse set.
- **Base tools:** Arm N also gets the base tools `list_tables`, `describe_table` and `run_sql`, which arm W has.
- **Safe reruns:** Every load statement uses `MERGE` on a key. Running `build` twice gives the same graph.
- **Every build starts from empty:** After the `db.info()` id check, each build deletes every node and relationship in the target database, whatever its label, then loads the plan. Nothing from an earlier build stays.

## Create and load the graph

### 1. Store the Aura API client

Use the credentials file that the Aura console exports. The first credential you add becomes the default.

```bash
AURA_CREDS_FILE="$HOME/Downloads/aura-client-creds.txt"  # the file the Aura console exported
neo4j-cli credential aura-client add --name semantic-pharma --env "$AURA_CREDS_FILE" --rw
```

### 2. Fill the Aura settings

Set `AURA_ORGANIZATION_ID` and `AURA_PROJECT_ID` in `.env`. Set `AURA_REGION` for the default Professional tier (`AURA_TIER=free` selects Free). `env check` lists the `.env.sample` names that `.env` lacks, and it prints no value.

```bash
uv run pharma-infra env check
```

### 3. Preview the create

The dry run prints each `neo4j-cli` command and calls nothing.

```bash
uv run pharma-infra neo4j aura create --dry-run
```

### 4. Create the instance

The command creates instance 1 and instance 2 in parallel. When `.env` already holds `NEO4J_*` or `TWO_NEO4J_*` values, the command names them and asks before it replaces them. It then shows the cost once for both instances and asks you to type `yes`. It waits until both instances run. For each instance it writes the id, the URI, the username and the password to `.env` with mode 600, and it never prints a password. Instance 2 uses the `TWO_` names. It then stores one `neo4j-cli` Bolt profile for each instance, named by `AURA_DBMS_CREDENTIAL` and `TWO_AURA_DBMS_CREDENTIAL`, one instance at a time. A stored profile with that name is replaced. neo4j-cli does not store them itself: it saves a taken name as `<name>-1`, and two saves at the same moment lose one. When an instance already exists, `create` stores its profile from `.env`, but only when `.env` holds its password and its `NEO4J_URI` points at that instance. The command never makes a second instance beside a recorded one, and it stops on duplicate names. When one instance fails, the other still finishes. The command reports both results at the end and exits 1. After both succeed, it records the database ids, as step 10 describes.

**Cost:** Aura Professional bills roughly $65 per GB per month for each instance while it runs, so two instances cost roughly twice that. Aura Free is $0.

```bash
uv run pharma-infra neo4j aura create
```

- **Reply format:** Every `neo4j-cli aura` call asks for `--format json`, and `pharma_infra.neo4j.aura_replies` validates each reply with Pydantic. The command stops with the names of the fields that are wrong and never quotes the reply. The `toon` format is made for models to read and is not used.
- **Saved output:** When the create output cannot be parsed or lacks a field, the command saves it to a `.aura-create-<UTC time>.json` file next to `.env`. It does the same when `neo4j-cli` fails after it prints output. The file has mode 600, and git ignores it. The command then stops with an error that names the file.
- **Recover the login:** Copy `NEO4J_URI`, `NEO4J_USERNAME` and `NEO4J_PASSWORD` from that file into `.env`, with the `TWO_` prefix for instance 2. Run `uv run pharma-infra neo4j aura create` again to save the instance id. Then delete the file.

### 5. Check the instance

`show` prints the status and the connection URL of each instance. `smoke` runs a query through the Bolt profile of each instance. Each line starts with the instance role.

**Cost:** Both commands only read the instances.

```bash
uv run pharma-infra neo4j aura show
uv run pharma-infra neo4j aura smoke
```

### 6. Generate the data

Skip this step when `data/manifest.json` exists. The default seed is 42, and the default output folder is `data/`.

```bash
uv run pharma-data generate
```

### 7. Validate the shared knowledge

The command must report `0 errors`. Warnings are allowed.

```bash
uv run pharma-knowledge validate --manifest data/manifest.json
```

### 8. Import the reference sets

The command checks each file hash in the manifest. It then writes one JSON file per set and an `index.json` to `semantic/shared/knowledge/reference/`. `pharma-neo build` stops with an error when the sets are missing.

```bash
uv run pharma-knowledge import-reference
```

### 9. Preview the build

The dry run prints the expected count per label and relationship. It also lists skipped dangling links. It does not connect.

```bash
uv run pharma-neo build --dry-run
```

### 10. Record the instance ids

`pharma-neo build` and `pharma-neo reset` wipe an instance only when its `db.info()` id equals the id you pass. The `record-ids` action writes each instance's id to its own file under `SCRATCH`, at mode 600, and prints no id. Instance 2's id goes to `aura-2.dbid`, and instance 1's id goes to `aura-1.dbid`. The action removes both files and exits 1 when a read fails or the two ids match, because then both selectors reach the same database. `create` and `resume` run it after they succeed. Run it again whenever `.env` changes a Neo4j login. `--only` records one instance. It also reads the other instance, when it can, and refuses when the other instance's database or its id file holds the same id. It writes the selected instance's file only. `SCRATCH` is the shell variable when you set it. Otherwise it is the folder beside the main checkout, named `<checkout>-scratch`, also from a linked worktree.

**Cost:** The action runs one read-only query on each instance.

```bash
uv run pharma-infra neo4j aura record-ids
```

### 11. Build the graph

The build reads the `db.info()` id first and refuses before any write unless it equals the id in `aura-1.dbid` from step 10. It then deletes every node and relationship, so a swap of constraint names or a change of an id loads cleanly and no old data stays. The build applies `semantic/neo4j/schema.cypher` next. The schema step drops the old constraint names before it creates the current ones. The build then runs the statements from `semantic/neo4j/load.cypher` in batches of 1,000 rows. Last, it prunes the nodes the plan no longer holds, and it prints the number of statements it ran.

**Cost:** The build writes to the live instance. It costs nothing extra.

```bash
: "${SCRATCH:?set SCRATCH to your scratch folder}"
uv run pharma-neo build --expect-db-id "$(cat "$SCRATCH/aura-1.dbid")"
```

The build prints `build: instance unset, database id ...` first. The output names the database id, so keep it out of shared logs.

### 12. Run the graph checks

The checks compare every label and relationship count with the plan. They also compare the table and column nodes with the table catalog. The command prints `N of N count checks pass` and exits 0 when all pass.

**Cost:** The checks only read the instance.

```bash
uv run pharma-neo check
```

### 13. Call one tool

The stdio server reads one JSON request per line and prints one JSON result per line. A result with `"error": null` means the tool works. The tools are `get_context`, `get_reference`, `check_policy`, `join_path` and `describe_object`.

**Cost:** The call only reads the instance.

```bash
echo '{"tool": "get_reference", "input": {"set_name": "channels"}}' | uv run pharma-neo serve
```

### 14. Write the snapshot

The command writes `semantic/neo4j/snapshot/layer.cypher` and prints `<sha256>  <path>`. The same graph always gives the same hash. Git ignores the snapshot folder.

**Cost:** The snapshot only reads the instance.

```bash
uv run pharma-neo snapshot
```

## Two instances

- **Instance 1:** Instance 1 is in `NEO4J_*`. It holds the scored, frozen arm N layer. Only the [reset](#reset-instance-1) writes to it.
- **Instance 2:** Instance 2 is in `TWO_NEO4J_*`. It takes every dev, integration and test write. Set `PHARMA_NEO4J_INSTANCE=dev` in the shell to reach it. Never set `dev` for scored work.
- **Docker tests:** The Docker tests keep their own throwaway container. They use neither instance.
- **Tier:** The tier of both instances is unknown. When `AURA_TIER` is empty, the tier defaults to Professional. A Free instance can pause itself when idle.
- **Paused instance:** A paused instance fails `pharma-neo check`. Run `uv run pharma-infra neo4j aura resume`. On instance 1, run the [reset](#reset-instance-1) again before the next scored phase.

## Reset instance 1

Run this reset before each scored phase. Only this reset writes to Aura instance 1, and one session owns each reset window. The reset refuses unless `db.info()` returns the id you recorded for instance 1. It then wipes the graph, builds it from the current commit and writes the snapshot, all on one connection. Record the id once, as [step 10](#10-record-the-instance-ids) shows. Aura bills the same whether or not you run this.

```bash
: "${SCRATCH:?set SCRATCH to your scratch folder}"
git --no-pager log -1 --format=%H
PHARMA_NEO4J_INSTANCE=scored uv run pharma-neo reset --expect-db-id "$(cat "$SCRATCH/aura-1.dbid")"
uv run pharma-neo check
```

- **Output:** The reset prints `reset: instance scored, database id ...`, then `ran N statements`, then `<sha256>  semantic/neo4j/snapshot/layer.cypher`. The output names the database id, so keep it out of shared logs.
- **N hash:** That sha256 is the hash of the arm N layer. Record it with your run notes. Every later reset in the same batch must print the same hash. A mismatch stops the batch.
- **Selector:** `PHARMA_NEO4J_INSTANCE` must be set in the shell. `pharma-neo` refuses it from `.env`.
- **Commit:** Run the reset from the frozen run commit.

## Rebuild on instance 2

A dev rebuild runs against instance 2. The build refuses unless `db.info()` returns the id in `aura-2.dbid`, then deletes every node and relationship and loads the graph again. Re-run step 8 first when `data/` changed. Skip it when only the knowledge YAML changed. The snapshot goes to `SCRATCH`, so the scored snapshot file stays as it is.

**Cost:** The rebuild writes to instance 2. It costs nothing extra.

```bash
: "${SCRATCH:?set SCRATCH to your scratch folder}"
PHARMA_NEO4J_INSTANCE=dev uv run pharma-neo build --expect-db-id "$(cat "$SCRATCH/aura-2.dbid")"
PHARMA_NEO4J_INSTANCE=dev uv run pharma-neo check
PHARMA_NEO4J_INSTANCE=dev uv run pharma-neo snapshot --out "$SCRATCH/dev-layer.cypher"
```

The script `scripts/dev/rebuild_dev_graph.py` runs these three commands in order. It reads the id from `aura-2.dbid`, sets `PHARMA_NEO4J_INSTANCE=dev` for the three commands only, and stops at the first one that fails. It prints one line per step and no id. The output of each step goes to a mode 600 log in `dev-rebuild/` under `SCRATCH`.

```bash
uv run python scripts/dev/rebuild_dev_graph.py
```

### Start instance 2 from an empty graph

A reset deletes every node and relationship, then builds the graph again, all on one connection. The constraints stay. Run it after a swap of constraint names or a change of an id. The reset refuses unless `db.info()` returns the id in `aura-2.dbid`. A dev reset needs `--out` outside `semantic/neo4j/snapshot/`.

**Cost:** The reset writes to instance 2. It costs nothing extra.

```bash
: "${SCRATCH:?set SCRATCH to your scratch folder}"
PHARMA_NEO4J_INSTANCE=dev uv run pharma-neo reset --expect-db-id "$(cat "$SCRATCH/aura-2.dbid")" \
  --out "$SCRATCH/dev-layer.cypher"
PHARMA_NEO4J_INSTANCE=dev uv run pharma-neo check
```

The reset prints `reset: instance dev, database id ...`, then `ran N statements`, then the snapshot hash. The output names the database id, so keep it out of shared logs.

## What lands where

| Place | What it holds |
|---|---|
| Aura instance | The graph, in the database `neo4j` or in `NEO4J_DATABASE`. |
| `.env` | The Aura ids, `AURA_INSTANCE_ID` and `TWO_AURA_INSTANCE_ID`, and both logins, `NEO4J_*` and `TWO_NEO4J_*`, at mode 600. `pharma-neo` and the eval harness read it to connect arm N. |
| `neo4j-cli` config | The `aura-client` credential and the Bolt profile that `create` stored for each instance. |
| `semantic/shared/knowledge/reference/` | The imported reference sets and `index.json`. The index records the manifest hash the rows came from. |
| `semantic/neo4j/snapshot/layer.cypher` | The snapshot of instance 1. Git ignores it. |
| `infra/smoke/logs/` | One log per smoke test. |
| `$SCRATCH/aura-1.dbid`, `$SCRATCH/aura-2.dbid` | The database id of each instance, for the reset gate. |

## Cost

These figures come from `pharma-infra neo4j aura --help`. Each rate applies per instance. Check the current Aura pricing before you create a Professional instance.

| Tier | Rate | Notes |
|---|---|---|
| Aura Free | $0. | It pauses itself when idle. A pause during an eval batch causes infra failures. |
| Aura Professional | Roughly $65 per GB per month while it runs. | The default 4GB instance costs roughly $260 per month. A paused instance can still bill at a reduced rate. |

The Aura cost runs while an instance runs. `pharma-infra neo4j aura pause` and `delete` stop it for one or both instances. Both ask first. List the Aura hours separately, as tier unknown.

## Check it worked

- **Instances:** `uv run pharma-infra neo4j aura show` prints both instances as running. The Aura console shows the same.
- **Counts:** `pharma-neo check` prints `N of N count checks pass` and exits 0 on each instance.
- **Tools:** A `pharma-neo serve` request returns a result with `"error": null`.
- **Snapshot:** Two snapshots of the same graph print the same hash.
- **Ids:** Step 10 printed `recorded aura-1.dbid and aura-2.dbid`.

```bash
uv run pharma-neo check
PHARMA_NEO4J_INSTANCE=dev uv run pharma-neo check
uv run pharma-neo snapshot
```

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `pharma-neo: missing environment variables: NEO4J_PASSWORD` | `.env` has no `NEO4J_PASSWORD`, or the shell sets it to an empty value. With `dev`, the `TWO_NEO4J_*` names are the ones missing. | Set the name in `.env`. For instance 1, `uv run pharma-infra neo4j aura create` writes it. Run `uv run pharma-infra env check` to list the names the shell overrides. |
| `pharma-neo: set PHARMA_NEO4J_INSTANCE in the shell, not in the settings file` | `.env` sets the selector. | Remove `PHARMA_NEO4J_INSTANCE` from `.env`. Set it on the command line. |
| `reset needs PHARMA_NEO4J_INSTANCE=scored or dev` | The selector is unset. | Put `PHARMA_NEO4J_INSTANCE=scored` or `PHARMA_NEO4J_INSTANCE=dev` before the command. |
| `database id '...' is not --expect-db-id '...'` | The selector reaches another database than the id file names, or the id file is stale. Nothing was wiped. | Check the `NEO4J_*` and `TWO_NEO4J_*` values. Run step 10 again only when you are sure the login is right. |
| `reset refuses a localhost URI` | The selected login points at a local Neo4j. | Point the selected login at the Aura instance. |
| `a dev reset needs --out outside semantic/neo4j/snapshot/` | A dev reset would overwrite the scored snapshot. | Pass `--out "$SCRATCH/dev-layer.cypher"`. |
| `imported reference sets missing: ...` | The reference import has not run. | Run `uv run pharma-knowledge import-reference`. |
| The build reports a missing parquet file | `data/` is missing or does not match the manifest. | Run `uv run pharma-data generate`, or pass `--data` and `--manifest`. |
| `import-reference` reports a hash error | A file in `data/knowledge/` changed after the manifest was written. | Regenerate the data with `uv run pharma-data generate`. |
| `Confirmation needed and stdin is not a terminal` | `pharma-infra` needs a `yes` answer and has no terminal. | Run the command again with `--yes`. |
| `create` fails and asks for `AURA_REGION` | The Professional tier needs a region. | Set `AURA_REGION` in `.env`, for example `eastus`. |
| `create` prints `already exists with id ...` | An instance with the same name exists. The command saves `AURA_INSTANCE_ID` to `.env` first. When the `neo4j-cli aura instance get` lookup fails, it warns, exits 1 and leaves `NEO4J_URI` unchanged. Otherwise it writes `NEO4J_URI` from the lookup when `.env` has none, and it keeps a different `NEO4J_URI` with a warning. A recorded `instance get` reply for a running instance has no `connection_url`. The command then warns and builds `NEO4J_URI` from the id as `neo4j+s://<id>.databases.neo4j.io`. The same rule applies: it writes the URI only when `.env` has none. It never writes the password. | Set `NEO4J_PASSWORD` from where the first create saved it: the `.env` it wrote, or a `.aura-create-*.json` file. Without the password, reset it in the Aura console. |
| `create` prints `... Aura instances are named ...` | Two or more instances have the name in `AURA_INSTANCE_NAME`. The command makes nothing and writes nothing. | Delete the extra instance in the Aura console, or set another `AURA_INSTANCE_NAME`. |
| `create` prints `AURA_INSTANCE_ID is ...` or `TWO_AURA_INSTANCE_ID is ...` | `.env` records an instance id, and the named instance is missing or has another id. The command makes no second instance and writes nothing. | Check the recorded instance with `pharma-infra neo4j aura show`. Correct the id or the name setting, or empty the id setting to make a new instance. |
| `aura smoke` fails | The instance paused itself, or its Bolt profile is missing. | Run `uv run pharma-infra neo4j aura resume`. Run `neo4j-cli credential dbms list` to see the stored profiles. Run `uv run pharma-infra neo4j aura create` again: it stores each profile from `.env` and creates nothing. |
| `pharma-neo` exits 2 with a connection error | The instance paused itself, or the URI is wrong. | Run `uv run pharma-infra neo4j aura resume`, and check the URI in `.env`. On instance 1, run the [reset](#reset-instance-1) again before the next scored phase. |
| `check` prints `MISMATCH` lines | The graph and the current plan differ. A build may have stopped midway, or `data/` changed after the build. | Run the build in step 11 again, then `uv run pharma-neo check`. On instance 1, use the [reset](#reset-instance-1) instead. |
| A syntax error near `CYPHER 25` | The Neo4j server is older than Cypher 25 support. | Use Aura or a current Neo4j image. See [local-dev.md](local-dev.md) for the Docker test. |
| The eval run cannot connect arm N | The harness reads `NEO4J_URI`, `NEO4J_USERNAME` and `NEO4J_PASSWORD` from `.env`, and a value set in the shell wins. | Check the `NEO4J_*` values in `.env`. Run `uv run pharma-infra env check` to list the names the shell overrides. |

## Notes

- **Delete:** `pharma-infra neo4j aura delete` deletes both instances after one confirm. `--only dev` deletes instance 2 alone. `teardown all --delete-aura` deletes instance 1 only. [teardown.md](teardown.md) covers every other resource.
- **Related docs:** [Architecture](../architecture.md), [pipeline](../pipeline.md), [knowledge layers](../knowledge-layers.md), [evaluation](../evaluation.md), [running-tests.md](running-tests.md) and [the offline demo in README.md](../../README.md#the-offline-demo).
