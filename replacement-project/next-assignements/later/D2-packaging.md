# D2 · Package Snowflake commands

| Sub-task | Owner | Time | T-shirt size | Finish when |
| --- | --- | --- | --- | --- |
| D2.1 Map supported command resources | | 30 min | XS | Each investigated command has a wheel or checkout support decision and an input inventory. |
| D2.2 Wire canonical packaged resources | | 45 min | S | Installed commands resolve required resources with no source tree on the import path. |
| D2.3 Verify the installed wheel | | 30 min | XS | Outside-checkout tests prove command output parity and clear checkout requirements. |
| D2.4 Record the release evidence | | 15 min | XS | The integrator receives version pins, resource hashes and reproducible acceptance results. |

## Scope and dependencies

Pending after D1. Keep the supported dependency lock while implementing the packaging decision. The [cutover review](../../13-cutover-review.md) identifies missing Snowflake assets. Start with the [wheel resource declarations and entry points](../../../pyproject.toml), [Snowflake command dispatch](../../../src/pharma_eval/sf/cli.py), [compiler](../../../src/pharma_eval/sf/compile.py) and [graph snapshot](../../../src/pharma_semantic/neo4j/snapshot.py).

## D2.1 Map supported command resources

- [ ] Inventory file lookups made by Snowflake native knowledge loading, plan, compile and graph snapshot. Record the canonical native catalog, knowledge, governance SQL and any required generated inputs. Distinguish built-in resources from explicit operator files.
- [ ] Give each path a support decision. For commands scoped to a source checkout, name the checkout and input requirements in help or operator instructions. Keep any service-backed operation outside the wheel proof by supplying frozen or simulated inputs.

## D2.2 Wire canonical packaged resources

- [ ] Package the same canonical files used from source with wheel mappings in [pyproject.toml](../../../pyproject.toml). Compare package resources to tracked originals byte for byte.
- [ ] Resolve supported installed defaults from the package. Keep explicit input paths and output destinations working. Report a missing required resource in time to prevent generating a partial plan or snapshot.
- [ ] Preserve existing Databricks wheel resources and source-checkout behavior. Keep user-generated files, credentials and sealed evidence out of the wheel.

## D2.3 Verify the installed wheel

- [ ] Build and install into a temporary clean environment with the tested lock. Run from a new working directory without repository imports, using socket-disabled synthetic inputs and output paths under that directory.
- [ ] Exercise installed native loading, plan and compile. Check snapshot serialization with synthetic inputs and compare expected digests or deterministic output to the checkout. For a checkout-only path, verify help and the failure on a missing checkout before side effects.
- [ ] Repeat with a missing critical input, a deliberate explicit override and a non-default output path. Check that every successful output stays under the requested destination.

## D2.4 Record the release evidence

- [ ] Record the tested SHA, lock digest, wheel hash, installed command and resource inventory, test outcomes and documented checkout requirements.
- [ ] Attach evidence for unaffected installed Databricks resource loading and for differences in generated output, if any. Explain whether differences are expected before handing off.

## Acceptance and handoff

Planning allowance is 120 minutes. Hand off the wheel inspection and command parity results to the integrator. Missing resources, fallback to the repository, unexpected output drift or a live operation blocks acceptance. On a failed build or test, preserve the failure output and repeat from a fresh temporary install after correction. Keep published artifacts and the release lock in place.
