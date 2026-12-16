BEGIN;
REVOKE ALL ON crm.accounts, erp.orders, erp.credit_requests, serving.account_features
    FROM PUBLIC, cdc, ingest, agent_app;
GRANT SELECT ON crm.accounts, erp.orders, erp.credit_requests TO cdc;
GRANT SELECT, INSERT, UPDATE, DELETE ON serving.account_features TO ingest;
GRANT SELECT ON crm.accounts, erp.orders, erp.credit_requests, serving.account_features TO agent_app;
GRANT INSERT ON erp.credit_requests TO agent_app;
COMMIT;
