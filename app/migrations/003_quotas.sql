-- Only aggregate usage is retained. No prompts, request URLs or provider credentials.
CREATE TABLE ta_provider_windows (
    provider text PRIMARY KEY,
    recent timestamptz[] NOT NULL DEFAULT '{}',
    blocked_until timestamptz
);
CREATE TABLE ta_provider_days (
    provider text NOT NULL,
    day date NOT NULL,
    requests bigint NOT NULL DEFAULT 0,
    reported_tokens bigint NOT NULL DEFAULT 0,
    PRIMARY KEY (provider, day)
);
CREATE TABLE ta_workflow_usage (
    thread_id uuid PRIMARY KEY,
    charged_tokens bigint NOT NULL DEFAULT 0,
    reported_tokens bigint NOT NULL DEFAULT 0,
    lease uuid,
    lease_until timestamptz
);
CREATE INDEX ta_active_workflows ON ta_workflow_usage(lease_until) WHERE lease_until IS NOT NULL;
