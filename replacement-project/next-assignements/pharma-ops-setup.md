# PHARMA_OPS_SVC: one-time setup

PHARMA_OPS_SVC is a Snowflake service user that signs in with a key pair. It holds PHARMA_DEPLOYER and no other role. Once it exists, agents can run operator steps such as Stage B step c without a browser sign-in.

Ryan runs steps 1 to 3 once, from the main checkout. Step 2 is the only browser sign-in. Step 4 needs no browser, so Ryan or snow can run it. No step uses a warehouse, so the setup costs $0.

## 1. Make the key pair

```bash
bash scripts/live/make_ops_key.sh < /dev/null
```

The script writes `~/.pharma-keys/pharma_ops_svc/rsa_key.p8` at mode 600 and `rsa_key.pub` at mode 644, in a directory at mode 700. It prints one line, the public key fingerprint, in the form `SHA256:...`. It refuses with exit 3 when a key already exists there, and changes nothing. The private key never leaves that directory. Only the fingerprint goes in messages.

## 2. Create the user

```bash
timeout 300 snow sql -c pharma_stage_b -f infra/snowflake/ops_setup.sql \
  -D "pubkey=$(grep -v -- '-----' ~/.pharma-keys/pharma_ops_svc/rsa_key.pub | tr -d '\n')" < /dev/null
```

As USERADMIN, the file creates PHARMA_OPS_SVC with TYPE = SERVICE, DEFAULT_ROLE = PHARMA_DEPLOYER, DEFAULT_SECONDARY_ROLES = () and the public key. It sets no password and no default warehouse. As SECURITYADMIN, it grants PHARMA_DEPLOYER to the user. It grants no other role. A second run changes nothing.

## 3. Add the pharma_ops connection

```bash
snow connection add --no-interactive \
  --connection-name pharma_ops \
  --account <account identifier of the pharma_stage_b connection> \
  --user PHARMA_OPS_SVC \
  --authenticator SNOWFLAKE_JWT \
  --private-key-file ~/.pharma-keys/pharma_ops_svc/rsa_key.p8 \
  --role PHARMA_DEPLOYER \
  --secondary-roles NONE < /dev/null
```

`snow connection add` writes the entry into the Snowflake CLI config, so only Ryan runs it. Agents never read or edit that config. The account identifier is the one the pharma_stage_b connection already uses. It never goes in a message or a commit. The entry names no warehouse, so nothing that signs in through it can resume one by default. The Python connector reads the same entry through `connection_name="pharma_ops"`.

## 4. Verify

```bash
FP="SHA256:$(openssl pkey -pubin -in ~/.pharma-keys/pharma_ops_svc/rsa_key.pub -outform DER \
  | openssl dgst -sha256 -binary | openssl enc -base64 -A)"
timeout 120 snow sql -c pharma_ops -f infra/snowflake/ops_verify.sql -D "fp=$FP" < /dev/null
```

The file signs in as PHARMA_OPS_SVC through the key, so a result at all proves the key works. It returns one table with the columns check, expected, actual and result. Every row must read PASS:

| check | expected |
|---|---|
| type | SERVICE |
| has_password | false |
| has_rsa_public_key | true |
| key_fingerprint | the local fingerprint |
| default_role | PHARMA_DEPLOYER |
| default_secondary_roles | [] |
| roles_held | PHARMA_DEPLOYER |
| other_grants | 0 |
| current_user | PHARMA_OPS_SVC |
| current_role | PHARMA_DEPLOYER |
| current_secondary_roles | none |
| rsa_public_key_2 | none |
| has_pat | false |
| default_warehouse | none |

No row holds the key body, a password or the account locator. Both reads are metadata reads. A user may describe itself, and SHOW GRANTS TO USER lists its own roles.

The last three rows prove the local key is the only way in. A user that already exists keeps its settings through CREATE USER IF NOT EXISTS, and ALTER USER SET clears none of them. So the verify checks that no second key, no programmatic access token and no default warehouse is set. A property row that is missing gives unknown, never a pass.

UNTESTED live: Snowflake has not run either SQL file yet. Known risks:

- If the verify chain asks for a warehouse, it fails before any work, at no cost. The fallback is then to fetch the DESC USER and SHOW GRANTS output as JSON and check it offline. No warehouse is added, and the fallback is not built yet.
- The DESC USER docs name the value column two ways. The Output table says property_value, and the example shows value. The verify reads value, as stage_b_snowflake.py does, but no live run has read DESC USER yet. If the column is property_value, the verify fails at $0 and is fixed offline.
