CREATE TABLE ta_users (
    id uuid PRIMARY KEY,
    name text NOT NULL,
    email text NOT NULL UNIQUE,
    password_hash text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE ta_sessions (
    digest bytea PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES ta_users(id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);
CREATE INDEX ta_session_expiry ON ta_sessions(expires_at);
CREATE TABLE ta_attempts (
    bucket bytea PRIMARY KEY,
    attempts integer NOT NULL,
    expires_at timestamptz NOT NULL
);
CREATE INDEX ta_attempt_expiry ON ta_attempts(expires_at);
