-- Checks the PHARMA_OPS_SVC user that ops_setup.sql made. It runs as that user,
-- through the key-pair sign-in of the pharma_ops connection, so a pass also proves
-- the key works. No browser. fp is the fingerprint of the local key:
--
--   FP="SHA256:$(openssl pkey -pubin -in ~/.pharma-keys/pharma_ops_svc/rsa_key.pub -outform DER \
--     | openssl dgst -sha256 -binary | openssl enc -base64 -A)"
--   timeout 120 snow sql -c pharma_ops -f infra/snowflake/ops_verify.sql -D "fp=$FP" < /dev/null
--
-- It returns one table, one row per check: check, expected, actual, result.
-- result is PASS when actual equals expected and FAIL otherwise. No row holds
-- the key body, a password value or the account locator. Both reads are
-- metadata: a user may DESC itself, and SHOW GRANTS TO USER lists its own roles.
-- roles_held lists the roles granted straight to the user. other_grants counts
-- the rows that are neither a role grant nor on the own USER$ database of the user,
-- by the same rule as UserGrants in stage_b_snowflake.py.
-- rsa_public_key_2, has_pat and default_warehouse prove the local key is the only
-- way in: CREATE USER IF NOT EXISTS keeps an existing user as it is, and ALTER
-- USER SET clears none of them. rsa_public_key_2 reads the _FP property only.
-- A property row that is missing gives unknown, never a pass.
-- The file holds no ampersand, because snow sql reads one as a legacy variable.

DESC USER PHARMA_OPS_SVC
  ->> SHOW GRANTS TO USER PHARMA_OPS_SVC
  ->> SELECT "check", "expected", "actual",
             IFF(EQUAL_NULL("actual", "expected"), 'PASS', 'FAIL') AS "result"
        FROM (
          SELECT 1 AS "n", 'type' AS "check", 'SERVICE' AS "expected",
                 (SELECT MAX("value") FROM $2 WHERE "property" = 'TYPE') AS "actual"
          UNION ALL
          SELECT 2, 'has_password', 'false',
                 (SELECT CASE
                           WHEN COUNT(*) <> 2 THEN 'unknown'
                           WHEN COUNT_IF(COALESCE("value", 'null') <> 'null') = 0 THEN 'false'
                           ELSE 'true'
                         END
                    FROM $2 WHERE "property" IN ('PASSWORD', 'PASSWORD_LAST_SET_TIME'))
          UNION ALL
          SELECT 3, 'has_rsa_public_key', 'true',
                 (SELECT IFF(COUNT_IF(COALESCE("value", 'null') <> 'null') = 1, 'true', 'false')
                    FROM $2 WHERE "property" = 'RSA_PUBLIC_KEY_FP')
          UNION ALL
          SELECT 4, 'key_fingerprint', '<% fp %>',
                 (SELECT MAX("value") FROM $2 WHERE "property" = 'RSA_PUBLIC_KEY_FP')
          UNION ALL
          SELECT 5, 'default_role', 'PHARMA_DEPLOYER',
                 (SELECT MAX("value") FROM $2 WHERE "property" = 'DEFAULT_ROLE')
          UNION ALL
          SELECT 6, 'default_secondary_roles', '[]',
                 (SELECT MAX("value") FROM $2 WHERE "property" = 'DEFAULT_SECONDARY_ROLES')
          UNION ALL
          SELECT 7, 'roles_held', 'PHARMA_DEPLOYER',
                 (SELECT COALESCE(LISTAGG(DISTINCT "role", ',') WITHIN GROUP (ORDER BY "role"), 'none')
                    FROM $1
                   WHERE "granted_on" = 'ROLE' AND "granted_to" = 'USER'
                     AND "grantee_name" = 'PHARMA_OPS_SVC' AND "name" = "role")
          UNION ALL
          SELECT 8, 'other_grants', '0',
                 (SELECT TO_VARCHAR(COUNT_IF(NOT (
                           COALESCE("granted_on" = 'ROLE' AND "granted_to" = 'USER'
                                    AND "grantee_name" = 'PHARMA_OPS_SVC' AND "name" = "role", FALSE)
                           OR COALESCE("role" IS NULL AND "granted_on" <> 'ROLE'
                                       AND "granted_to" = 'USER' AND "grantee_name" = 'PHARMA_OPS_SVC'
                                       AND ("name" = 'USER$PHARMA_OPS_SVC'
                                            OR STARTSWITH("name", 'USER$PHARMA_OPS_SVC.')), FALSE))))
                    FROM $1)
          UNION ALL
          SELECT 9, 'current_user', 'PHARMA_OPS_SVC', CURRENT_USER()
          UNION ALL
          SELECT 10, 'current_role', 'PHARMA_DEPLOYER', CURRENT_ROLE()
          UNION ALL
          SELECT 11, 'current_secondary_roles', 'none',
                 COALESCE(NULLIF(PARSE_JSON(CURRENT_SECONDARY_ROLES()):roles::VARCHAR, ''), 'none')
          UNION ALL
          SELECT 12, 'rsa_public_key_2', 'none',
                 (SELECT CASE
                           WHEN COUNT(*) <> 1 THEN 'unknown'
                           WHEN COALESCE(MAX("value"), 'null') = 'null' THEN 'none'
                           ELSE 'set'
                         END
                    FROM $2 WHERE "property" = 'RSA_PUBLIC_KEY_2_FP')
          UNION ALL
          SELECT 13, 'has_pat', 'false',
                 (SELECT CASE
                           WHEN COUNT(*) <> 1 THEN 'unknown'
                           ELSE LOWER(COALESCE(MAX("value"), 'null'))
                         END
                    FROM $2 WHERE "property" = 'HAS_PAT')
          UNION ALL
          SELECT 14, 'default_warehouse', 'none',
                 (SELECT CASE
                           WHEN COUNT(*) <> 1 THEN 'unknown'
                           WHEN COALESCE(MAX("value"), 'null') = 'null' THEN 'none'
                           ELSE MAX("value")
                         END
                    FROM $2 WHERE "property" = 'DEFAULT_WAREHOUSE')
        )
       ORDER BY "n";
