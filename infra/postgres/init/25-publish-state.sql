BEGIN;
CREATE TABLE IF NOT EXISTS serving.publication (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    gold_version bigint NOT NULL,
    region_version bigint NOT NULL,
    published_at timestamptz NOT NULL,
    cdc_delay_seconds double precision NOT NULL CHECK (cdc_delay_seconds >= 0)
);
COMMIT;
