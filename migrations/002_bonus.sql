-- The previous deployment can keep serving while this additive migration rolls out.
ALTER TABLE offers ADD COLUMN decision jsonb;
ALTER TABLE dispatch_jobs ADD COLUMN pressure jsonb;
CREATE INDEX recent_ready ON events(at, order_id) WHERE event = 'READY';
CREATE TABLE rate_buckets (
    bucket text PRIMARY KEY,
    next_at timestamptz NOT NULL,
    retry_after integer NOT NULL DEFAULT 0
);
