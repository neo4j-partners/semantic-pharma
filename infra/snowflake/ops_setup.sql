-- Creates the PHARMA_OPS_SVC service user and grants it PHARMA_DEPLOYER, its only role.
-- Ryan runs it once through his own sign-in, one browser sign-in, after
-- scripts/live/make_ops_key.sh made the key pair. pubkey is the public key body:
-- rsa_key.pub without its BEGIN and END lines and without line breaks.
--
--   snow sql -c pharma_stage_b -f infra/snowflake/ops_setup.sql \
--     -D "pubkey=$(grep -v -- '-----' ~/.pharma-keys/pharma_ops_svc/rsa_key.pub | tr -d '\n')"
--
-- Safe to run twice. CREATE USER IF NOT EXISTS leaves an existing user alone,
-- so the ALTER USER after it sets the same properties again either way. Each
-- run sets the key from pubkey, so a second run with the same key changes
-- nothing. The user gets no password, no default warehouse and no other role.
-- The file holds no ampersand, because snow sql reads one as a legacy variable.

USE ROLE USERADMIN;

CREATE USER IF NOT EXISTS PHARMA_OPS_SVC
  TYPE = SERVICE
  DEFAULT_ROLE = PHARMA_DEPLOYER
  DEFAULT_SECONDARY_ROLES = ()
  RSA_PUBLIC_KEY = '<% pubkey %>'
  COMMENT = 'Agent key-pair sign-in for Stage B operator steps. Holds PHARMA_DEPLOYER only.';

ALTER USER PHARMA_OPS_SVC SET
  TYPE = SERVICE
  DEFAULT_ROLE = PHARMA_DEPLOYER
  DEFAULT_SECONDARY_ROLES = ()
  RSA_PUBLIC_KEY = '<% pubkey %>';

USE ROLE SECURITYADMIN;

GRANT ROLE PHARMA_DEPLOYER TO USER PHARMA_OPS_SVC;
