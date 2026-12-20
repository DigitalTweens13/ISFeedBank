-- Only failed attempts need extra state. The registered case itself is durable work.
SET LOCAL lock_timeout = '5s';
CREATE INDEX panel_unassigned ON public.feedback_case(created_at, case_id)
    WHERE status='new' AND owner_id IS NULL AND due_at IS NULL;
CREATE TABLE panel.assignment_failure (
    case_id text PRIMARY KEY,
    attempts integer NOT NULL CHECK (attempts > 0),
    reason text NOT NULL,
    failed_at timestamptz NOT NULL,
    retry_at timestamptz
);
