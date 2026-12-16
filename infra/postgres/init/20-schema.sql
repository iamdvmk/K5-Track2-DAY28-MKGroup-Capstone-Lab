BEGIN;
CREATE TABLE IF NOT EXISTS crm.accounts (
    id text PRIMARY KEY,
    display_name text NOT NULL CHECK (btrim(display_name) <> ''),
    region text NOT NULL CHECK (btrim(region) <> ''),
    segment text NOT NULL CHECK (segment IN ('sme','mid','enterprise')),
    status text NOT NULL CHECK (status IN ('active','paused','pending')),
    credit_vnd bigint NOT NULL CHECK (credit_vnd >= 0),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS erp.orders (
    id text PRIMARY KEY,
    account_id text NOT NULL REFERENCES crm.accounts(id) ON DELETE CASCADE,
    amount_vnd bigint NOT NULL CHECK (amount_vnd >= 0),
    status text NOT NULL CHECK (status IN ('draft','confirmed','paid')),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS orders_account_idx ON erp.orders(account_id);

CREATE TABLE IF NOT EXISTS erp.credit_requests (
    id text PRIMARY KEY,
    account_id text NOT NULL REFERENCES crm.accounts(id) ON DELETE CASCADE,
    requested_vnd bigint NOT NULL CHECK (requested_vnd > 0),
    reason text NOT NULL CHECK (btrim(reason) <> ''),
    status text NOT NULL DEFAULT 'submitted' CHECK (status IN ('submitted','approved','rejected')),
    idempotency_key text NOT NULL UNIQUE,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS credit_requests_account_idx ON erp.credit_requests(account_id);

CREATE TABLE IF NOT EXISTS serving.account_features (
    account_id text PRIMARY KEY,
    display_name text NOT NULL,
    region text NOT NULL,
    segment text NOT NULL,
    credit_vnd bigint NOT NULL,
    confirmed_orders bigint NOT NULL,
    confirmed_total_vnd bigint NOT NULL,
    open_requests bigint NOT NULL,
    gold_version bigint NOT NULL
);
-- No FK from the serving snapshot to live CRM: the last published Gold
-- must remain readable until the next successful publish.
COMMIT;
