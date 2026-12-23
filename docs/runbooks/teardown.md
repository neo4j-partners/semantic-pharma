# Stop paid resources and tear down the deployment

This runbook stops the cloud bill at the end of each working day, and deletes every resource when the project ends. Run every command from the repository root.

## Before you start

- **Tools:** You need `uv`, the Azure CLI signed in with `az login`, and the Databricks CLI with a login for the `DATABRICKS_CONFIG_PROFILE` profile.
- **Settings:** The commands read the root `.env`. A variable set in the shell wins over the file.
- **Prompts:** Each command prints what it does and asks for confirmation. Add `--yes` to skip the question.
- **Dry runs:** Every command takes `--dry-run`. A dry run prints each command and runs nothing.
- **Aura:** Both Aura instances stay running. No step here touches Aura unless you pass `--delete-aura`. `pharma-infra neo4j aura pause` and `delete` exist and ask first.
- **Shared warehouse:** No command stops or deletes the shared warehouse `1ad956697a680c71`.
- **Cost:** The daily stop ends the hourly charges of the capacity and the warehouse. The full delete stops every charge. It resumes a paused capacity first, which bills for the few minutes the teardown takes.

## Separate deployment targets

Use a dedicated `PHARMA_ENV_FILE` for a deployment that writes to renamed resources. Before loading, deploying, changing grants or tearing down, compare the effective settings and CLI overrides with the deployment inventory.

- **Databricks inventory:** Record the workspace and profile, the data, layer and foreign catalogs, the staging volume, the warehouse and Genie ids, the federation connection and credential, and the four principal and group names.
- **Fabric inventory:** Record the workspace and Lakehouse names and ids, the capacity, the SQL endpoint and the role identities. The OneLake API loader checks both names against their ids before it writes, when `FABRIC_WORKSPACE_NAME` is set.
- **Aura inventory:** Record the Aura instance id, URI, database and deployment identity.
- **Overrides:** `pharma-infra env check` lists the shell overrides. Inspect the load manifest targets, the compiled deploy plan and its resource settings, and the grants and teardown dry runs where available.
- **Ownership marker:** Record `PHARMA_DEPLOYMENT_ID`. The Unity Catalog deletes need it, and they refuse an object whose comment does not hold it.
- **Shared resources:** When the capacity or another resource is shared, use the single delete commands for the resources this deployment owns. `teardown all` includes the configured Fabric capacity.
- **Access:** Check that each identity reaches its own resources and lacks access to the main deployment. Keep the inventory with the run records.
- **Shared pilot:** Run a pilot on shared resources without the load, deploy, grants or teardown commands.

## Daily stop checklist

Run this at the end of every working session and as soon as a batch ends.

### 1. Suspend the Fabric capacity

**Cost:** The F2 capacity bills about $0.36 per hour while active. Suspend stops the bill.

```bash
uv run pharma-infra fabric capacity suspend
uv run pharma-infra fabric capacity show
```

The state reads `Paused`.

### 2. Stop the warehouse

Both commands act on the warehouse in `DATABRICKS_WAREHOUSE_ID`. When the id is empty, they act on the warehouse named in `DATABRICKS_WAREHOUSE_NAME`. `warehouse stop` refuses the shared warehouse `1ad956697a680c71`, because other work uses it. Skip the stop for it. It stops by its own auto-stop, so check `auto_stop_mins` in the `show` output.

**Cost:** A 2X-Small serverless warehouse bills about $3 per hour while it runs. A warehouse that `warehouse create` made also stops after 5 idle minutes.

```bash
uv run pharma-infra databricks warehouse stop
uv run pharma-infra databricks warehouse show
```

The `state` field in the JSON reads `STOPPED` or `STOPPING`.

**Aura:** Leave both Aura instances running unless the plan says otherwise. Both instances keep billing at their tier's rate. `uv run pharma-infra neo4j aura pause` stops the cost after one confirm for both, and `resume` brings both back.

## Delete everything

This procedure deletes every resource and all cloud data. Run it only after scoring is done. Results in `eval/results/` and `runs-local/` stay on your disk.

### 1. Save the results

Git ignores `eval/results/` and `runs-local/`. The phase results live in `runs-local/`. Copy both somewhere safe before you start.

```bash
STAMP="$(date +%Y%m%d)"
cp -R eval/results "$HOME/semantic-pharma-results-$STAMP"
cp -R runs-local "$HOME/semantic-pharma-runs-local-$STAMP"
```

### 2. Resume the Fabric capacity

The Fabric principal delete needs the workspace, and Fabric calls need an active capacity.

**Cost:** The capacity bills about $0.36 per hour until step 5 deletes it.

```bash
uv run pharma-infra fabric capacity resume
```

### 3. Delete the Fabric role principals

This step is optional, because `teardown all` in step 5 also deletes them. Run it to delete only the Fabric principals, or to read the dry run first. It removes the workspace roles first, so run it before the workspace goes away. It then deletes the apps and the `pharma-fabric-sps` group and empties their keys in `.env`. It needs `az` signed in as a user. Under a service principal `az login` it fails, and `teardown all` then reports that step as failed and runs the rest.

**Cost:** Entra objects and workspace roles are free.

```bash
uv run pharma-infra fabric principals delete --dry-run
uv run pharma-infra fabric principals delete
```

### 4. Delete the arm D Genie space

`teardown all` trashes only the smoke Genie space. It leaves the Genie space that `pharma-dbx deploy` created. This step makes the same `genie trash-space` call for the arm D space. Set `GENIE_SPACE_ID` to the `PHARMA_GENIE_SPACE_ID` value from `.env`.

```bash
GENIE_SPACE_ID="..."  # PHARMA_GENIE_SPACE_ID from .env
databricks genie trash-space "$GENIE_SPACE_ID"
```

### 5. Run the full teardown

First decide about Aura. Without `--delete-aura` the teardown keeps both instances. With it, the teardown deletes instance 1 only. Then read the dry run, and run the real teardown. It asks you to type `delete everything`.

**Cost:** The teardown stops every charge except Aura.

```bash
uv run pharma-infra teardown all --dry-run
uv run pharma-infra teardown all
```

Before the first delete, the teardown checks that both UC catalogs, the storage credential, the OneLake connection and the foreign catalog belong to this deployment. An object made before the ownership marker existed has no marker, and the teardown stops on it. Follow [Mark an existing object](fabric-databricks.md#mark-an-existing-object) first.

The teardown deletes, in order: the smoke objects, the Aura instance only with `--delete-aura`, the OneLake federation objects and access connector, the Databricks role principals and groups, the Fabric role principals with the `pharma-fabric-sps` group, both UC catalogs, the SQL warehouse, the Fabric workspace with the Lakehouse, and the Fabric capacity. Each step runs the owning command's `delete`. A failed step does not stop the others. The command lists every failed step at the end and exits 1.

- **Aura kept:** Without `--delete-aura`, the run and the dry run print `WARN: Step skipped: Aura instance: Aura is kept. Pass --delete-aura to delete it.` The summary lists that skip. `--delete-aura` deletes instance 1 only. The teardown's one confirm covers it, so there is no second prompt. Instance 2 stays until `uv run pharma-infra neo4j aura delete --only dev`. With an empty `AURA_INSTANCE_ID` it stops with exit 2 before anything runs.
- **Target settings:** The teardown first reads the Fabric target from the settings. When `FABRIC_WORKSPACE_ID` is set and `FABRIC_WORKSPACE_NAME` is not, it stops with exit 2 and sends no request. When `FABRIC_WORKSPACE_ID` is unset, it logs one line and skips the target check.
- **Ownership check:** It then reads the two UC catalogs, the storage credential, the connection and the foreign catalog. It stops when one belongs to another deployment, when it cannot tell, or when Databricks cannot be read. It also stops when `PHARMA_DEPLOYMENT_ID` is empty and one of these objects exists. The message starts with `Teardown stopped before any delete.` and names each refused object. An object that does not exist passes the check.
- **Fabric only:** The ownership message also lists the commands that delete the Fabric resources alone, in order. Use them when Databricks is already gone or cannot be reached. They leave the Databricks resources in place.
- **Capacity after an ownership stop:** The check runs before the teardown resumes the capacity, so the stop does not suspend a capacity that you resumed in step 2. Run `uv run pharma-infra fabric capacity suspend` when you do not go on at once.
- **Resume:** It then reads the capacity state and resumes a paused capacity. A failed state read stops the teardown with exit 1. A failed resume is a failed step, and the teardown goes on.
- **Target check:** The `Verify Fabric target` step reads the workspace by `FABRIC_WORKSPACE_ID` and the Lakehouse by `FABRIC_LAKEHOUSE_ID`. The ids match in any case. The display names must match `FABRIC_WORKSPACE_NAME` and `FABRIC_LAKEHOUSE_NAME` exactly. A mismatch stops the whole teardown with exit 1, and the message ends `Nothing was deleted.` A failed read, such as a 404, is a failed step, and the deletes still run.
- **Undo the resume:** A capacity that the teardown resumed is suspended again when the teardown stops early, keeps the workspace, or fails to delete the capacity. A Ctrl-C also suspends it. After a failed resume, the stop reads the capacity state once and suspends it only when it is not `Paused`. When the capacity is not found, it logs `The Fabric capacity was not found. Nothing to suspend.` When the state read fails, the message ends `Run: pharma-infra fabric capacity suspend. Nothing was deleted.` Run that command by hand.
- **Half-built setup:** When `FABRIC_WORKSPACE_ID` is set and `FABRIC_LAKEHOUSE_ID` is unset, the target check reads the workspace alone. The ownership check needs `FABRIC_LAKEHOUSE_ID` when the foreign catalog exists, and it stops the teardown without it. The smoke objects step is skipped with `WARN: Step skipped: Smoke objects: FABRIC_LAKEHOUSE_ID unset. The local smoke parquet in <temp folder>/semantic-pharma-smoke is not removed.` Delete the folder the WARN names by hand. The `Smoke Genie space` step still trashes the one smoke Genie space in `GENIE_PARENT_PATH`. The workspace step deletes the Fabric smoke files and table with the workspace. The UC catalogs step drops the smoke schema with its catalog.
- **Kept workspace:** When `FABRIC_WORKSPACE_ID` names a workspace with another name, the workspace step keeps it and fails. The capacity step is then skipped, and the capacity is kept. The run prints `WARN: Step skipped: Fabric capacity: the Fabric workspace was kept. Fix FABRIC_WORKSPACE_ID or FABRIC_WORKSPACE_NAME, then rerun pharma-infra teardown all.` The target check normally stops the teardown first. This skip shows when that check could not read the workspace, or the name changed after it.
- **Shared warehouse:** `warehouse delete` deletes only the warehouse in `DATABRICKS_WAREHOUSE_ID`, and only when it has the tag `project=semantic-pharma`. It never deletes the shared warehouse `1ad956697a680c71`. A reused shared warehouse stays, and the SQL warehouse step reports a failure.
- **Dry-run exit codes:** A dry run's exit 0 does not mean the real run passes. A dry run sends no request and fills a missing setting with a placeholder. It does not check ownership, and it prints one line for each object that the real run checks. With `FABRIC_WORKSPACE_ID` set and `FABRIC_WORKSPACE_NAME` unset, the dry run warns and exits 0, but the real run stops with exit 2. A dry run reads no Fabric target, so a target mismatch shows as exit 0. With no `FABRIC_WORKSPACE_ID`, the dry run exits 1, because the workspace delete step needs the id. Read the dry run's WARN and `Step failed` lines, not only its exit code.

### 6. Delete failed steps by hand

Run the owning command for each step that `teardown all` listed as failed. Run only the lines you need.

**Cost:** Each delete stops the charge of the resource it removes.

```bash
uv run pharma-infra databricks federation delete
uv run pharma-infra databricks principals delete
uv run pharma-infra fabric principals delete
uv run pharma-infra databricks catalogs delete
uv run pharma-infra databricks warehouse delete
uv run pharma-infra fabric capacity resume
uv run pharma-infra fabric workspace delete
uv run pharma-infra fabric capacity delete
```

- **Ownership check:** `databricks federation delete` and `databricks catalogs delete` check all their objects before the first delete. When one check fails, the command changes nothing.
- **Principals delete:** `databricks principals delete` deletes a role principal only when its application id matches `PHARMA_DBX_<ROLE>_CLIENT_ID` in `.env`. It deletes a role group only when the group is empty or holds only principals being deleted. It empties a role's three keys in `.env` only when that role's principal was deleted or did not exist. A kept principal, its group and its keys stay, and the command prints a WARN.
- **Duplicate names:** Every `principals` action stops when two groups or two principals share a role name. Delete or rename the extra ones by hand.
- **Catalogs delete:** `catalogs delete` empties `PHARMA_STAGING_VOLUME_PATH` in `.env` only when the `.env` value is the staging volume path. A different path stays, with a WARN.
- **Warehouse delete:** `warehouse delete` empties `DATABRICKS_WAREHOUSE_ID` after it deletes the warehouse, or when the warehouse is already `DELETED` or `DELETING`. It empties the id in `.env` only when the `.env` value is that warehouse. A different id stays, with a WARN.
- **Warehouse not found:** When the warehouse is not in the workspace, `warehouse delete` keeps `DATABRICKS_WAREHOUSE_ID`. It prints a WARN that names the id and the host, and it exits 0. Check the host, then empty the id by hand.
- **Shell setting:** After a delete, the command warns when your shell still sets `DATABRICKS_WAREHOUSE_ID`. Run `unset DATABRICKS_WAREHOUSE_ID` to clear it.
- **Workspace delete:** `fabric workspace delete` deletes the workspace by `FABRIC_WORKSPACE_ID` only. It never looks the workspace up by name. Before the delete, it checks that the workspace's display name matches `FABRIC_WORKSPACE_NAME` exactly, and a different name stops it with exit 1. It does not need `FABRIC_LAKEHOUSE_ID`. A paused capacity makes it fail, so resume the capacity first.
- **Find the workspace id:** Empty `FABRIC_WORKSPACE_ID` and run the read-only `uv run pharma-infra fabric workspace show`, or look in the Fabric portal. `show` prints `FABRIC_WORKSPACE_ID` even when the Lakehouse is missing, before it fails. `fabric workspace create` writes the id to `.env` as soon as the workspace exists, so a failed Lakehouse create still leaves it there.

## Check it worked

Run the block below. After the daily stop, the capacity reads `Paused` and the warehouse reads `STOPPED` or `STOPPING`. After the full delete, the two `show` commands find no resource. `env check` lists any old credential file that still exists. Delete each one by hand.

After the daily stop, the portals show this:

- **Azure portal:** The Fabric capacity shows the status Paused.
- **Databricks workspace:** SQL Warehouses shows the warehouse in `DATABRICKS_WAREHOUSE_ID` as Stopped.
- **Aura console:** Both Aura instances show Running. If one shows Paused, it paused itself or you paused it. Run `uv run pharma-infra neo4j aura resume`, and run the [arm N reset](neo4j-aura.md#reset-instance-1) before the next scored phase.

After the full delete, the portals show this:

- **Azure portal:** The resource group holds no Fabric capacity and no `pharma-onelake-connector`. The teardown keeps the resource group itself. Delete it by hand if nothing else uses it.
- **Microsoft Entra admin center:** App registrations shows no `pharma-sp-*` app. Groups shows no `pharma-fabric-sps`.
- **Fabric portal:** The workspace is gone.
- **Databricks account console:** Service principals shows no `pharma-sp-*`. Groups shows no role group. A principal or group that `principals delete` kept still shows, and its WARN names it.
- **Databricks workspace:** Catalog Explorer shows no `pharma_demo`, `pharma_semantic` or `supply_demo`. SQL Warehouses shows no `pharma-serverless`. A reused shared warehouse is still there. Genie shows no semantic-pharma space.
- **Aura console:** Both Aura instances are still there. The teardown deletes instance 1 only with `--delete-aura`, and never deletes instance 2.

```bash
uv run pharma-infra fabric capacity show
uv run pharma-infra databricks warehouse show
uv run pharma-infra env check
```

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `pharma-infra teardown all` exits 1 | One or more steps failed. | Run the owning command for each listed step by hand, as step 6 shows. A resource left running keeps billing. |
| `ERROR: Teardown stopped before any delete. Cannot tell whether ... belongs to this deployment` from `teardown all` | The object has no ownership marker, the marker is malformed, or a setting that the check needs is empty. Nothing was deleted. | Check that the object is yours, then follow [Mark an existing object](fabric-databricks.md#mark-an-existing-object). |
| `ERROR: Teardown stopped before any delete. ... does not belong to this deployment` from `teardown all` | The marker holds another ID, or the object points at another target. Nothing was deleted. | Point the settings in `.env` at this deployment's own resources. Leave the object alone. |
| `ERROR: Teardown stopped before any delete.` with a Databricks read error | Databricks cannot be read, so the ownership check has no answer. Nothing was deleted. | Fix the Databricks login or access and run the teardown again. To delete the Fabric resources alone, run the commands that the message lists. |
| The Fabric workspace delete fails | The capacity is paused. | `teardown all` resumes it by itself. When you delete by hand, run `uv run pharma-infra fabric capacity resume` first. |
| The capacity still reads `Active` after a teardown crash | The process was killed after it resumed the capacity, so the undo never ran. | Run `uv run pharma-infra fabric capacity suspend`, then `uv run pharma-infra fabric capacity show`, and check that the state reads `Paused`. |
| `ERROR: workspace delete needs FABRIC_WORKSPACE_ID`, exit 2 | `FABRIC_WORKSPACE_ID` is empty. The delete never finds the workspace by name. | Find the id as step 6 shows. Set it in `.env`, then run the delete again. |
| `ERROR: Get Fabric workspace for FABRIC_WORKSPACE_ID: expected displayName '...', got '...'. Check FABRIC_WORKSPACE_ID and FABRIC_WORKSPACE_NAME.` from `workspace delete`, exit 1 | `FABRIC_WORKSPACE_ID` names another workspace, or `FABRIC_WORKSPACE_NAME` differs from the workspace's name, case included. Nothing was deleted. | Set the right pair of id and name. Find the id as step 6 shows. |
| `ERROR: Teardown stopped before any delete. The Fabric target does not match the settings. ... Nothing was deleted.` from `teardown all`, exit 1 | The workspace or Lakehouse that the Fabric ids name does not match the names in the settings. A capacity that the teardown resumed is suspended again. | Fix the settings, then run `uv run pharma-infra teardown all` again. |
| `WARN: Step skipped: Fabric capacity: the Fabric workspace was kept. ...` from `teardown all`, exit 1 | `FABRIC_WORKSPACE_ID` names a workspace with another name. The workspace step failed with `Get Fabric workspace for FABRIC_WORKSPACE_ID: expected displayName '...', got '...'`, and the capacity is kept. | Fix `FABRIC_WORKSPACE_ID` or `FABRIC_WORKSPACE_NAME`, then run `uv run pharma-infra teardown all` again. |
| `warehouse stop` or `warehouse delete` refuses the warehouse | The warehouse is the shared `1ad956697a680c71`, or it lacks the tag `project=semantic-pharma`. | Leave it. The shared warehouse stops by its own auto-stop. |
| `Confirmation needed and stdin is not a terminal` | A command needs a `yes` answer and has no terminal. | Run it from a terminal, or add `--yes`. |
| An Aura instance shows Paused | It paused itself when idle. | Run `uv run pharma-infra neo4j aura resume`. Run the [arm N reset](neo4j-aura.md#reset-instance-1) before the next scored phase. |

## Notes

- **Owning commands:** The Fabric and Databricks setup commands, and what each one creates, are in [fabric-databricks.md](fabric-databricks.md). The Aura rules are in [neo4j-aura.md](neo4j-aura.md).
