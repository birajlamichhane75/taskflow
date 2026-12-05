CREATE TABLE IF NOT EXISTS jobs (
    id uuid PRIMARY KEY,
    scope text NOT NULL,
    kind text NOT NULL,
    payload jsonb NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','processing','completed','failed')),
    created_at timestamptz NOT NULL DEFAULT now(),
    due_at timestamptz NOT NULL,
    dispatched_at timestamptz,
    finished_at timestamptz,
    worker text,
    token uuid,
    lease_until timestamptz,
    attempts integer NOT NULL DEFAULT 0,
    max_attempts integer NOT NULL,
    recoveries integer NOT NULL DEFAULT 0,
    result jsonb,
    error text
);
CREATE INDEX IF NOT EXISTS jobs_scope_recent ON jobs (scope, created_at DESC);
CREATE INDEX IF NOT EXISTS jobs_pending ON jobs (scope, due_at) WHERE status = 'pending';
CREATE INDEX IF NOT EXISTS jobs_leases ON jobs (scope, lease_until) WHERE status = 'processing';
CREATE TABLE IF NOT EXISTS submissions (
    key text PRIMARY KEY,
    fingerprint text NOT NULL,
    ids uuid[] NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS trials (
    id uuid PRIMARY KEY,
    mode text NOT NULL,
    status text NOT NULL DEFAULT 'pending',
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    result jsonb
);
