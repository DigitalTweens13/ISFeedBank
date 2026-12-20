-- A case can be missing. Do not retain free-form fields or raw deliveries.
SET LOCAL lock_timeout = '5s';
CREATE TABLE panel.case_event_failure (
    fingerprint text PRIMARY KEY,
    case_id text,
    queue_name text NOT NULL,
    reason text NOT NULL,
    attempts integer NOT NULL CHECK (attempts > 0),
    failed_at timestamptz NOT NULL,
    retry_at timestamptz,
    result text NOT NULL CHECK (result IN ('waiting','quarantine','resolved'))
);
CREATE INDEX case_event_retry ON panel.case_event_failure(retry_at) WHERE retry_at IS NOT NULL;
