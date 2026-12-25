CREATE TABLE browser_sessions (
    id uuid PRIMARY KEY,
    email text NOT NULL,
    version text NOT NULL,
    expires_at timestamptz NOT NULL,
    revoked boolean NOT NULL DEFAULT false
);
CREATE TABLE browser_refresh_tokens (
    digest bytea PRIMARY KEY,
    family uuid NOT NULL REFERENCES browser_sessions(id) ON DELETE CASCADE,
    spent boolean NOT NULL DEFAULT false
);
CREATE INDEX browser_refresh_family ON browser_refresh_tokens(family);
CREATE INDEX browser_session_expiry ON browser_sessions(expires_at);
