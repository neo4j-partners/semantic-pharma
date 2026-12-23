-- OneLake connection for catalog federation (Open 2).
-- Connection options cannot be changed later. To change them, drop and recreate.
-- The comment marks the owner. See pharma_settings/ownership.py.
-- Needs CREATE CONNECTION on the metastore, and a SQL warehouse on 2025.40 or later.
CREATE CONNECTION {{DATABRICKS_ONELAKE_CONNECTION}} TYPE onelake
OPTIONS (workspace '{{FABRIC_WORKSPACE_ID}}', credential '{{DATABRICKS_ONELAKE_CREDENTIAL}}')
COMMENT 'OneLake connection for catalog federation [semantic-pharma deployment={{PHARMA_DEPLOYMENT_ID}}]';
