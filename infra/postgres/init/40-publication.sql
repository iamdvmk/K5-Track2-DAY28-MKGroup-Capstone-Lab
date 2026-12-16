BEGIN;
DO $publication$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_publication WHERE pubname = 'day28_publication') THEN
        CREATE PUBLICATION day28_publication FOR TABLE crm.accounts, erp.orders, erp.credit_requests;
    ELSE
        ALTER PUBLICATION day28_publication SET TABLE crm.accounts, erp.orders, erp.credit_requests;
    END IF;
END
$publication$;
COMMIT;
