CREATE TABLE sandbox_accounts (
    email text PRIMARY KEY,
    salt bytea NOT NULL CHECK (octet_length(salt) = 16),
    password_hash bytea NOT NULL CHECK (octet_length(password_hash) = 64),
    fleet uuid NOT NULL UNIQUE,
    customer_id uuid NOT NULL UNIQUE REFERENCES actors,
    restaurant_id uuid NOT NULL UNIQUE REFERENCES actors,
    rider_id uuid NOT NULL UNIQUE REFERENCES actors
);

ALTER TABLE browser_sessions ADD COLUMN sandbox_role text
    CHECK (sandbox_role IN ('customer','restaurant','rider'));
