-- The ten domain tables are the Sprint 2 model. The final table is a technical
-- outbox that makes DQ case events retryable without changing the domain model.

CREATE TABLE IF NOT EXISTS product_owner (
    owner_id text PRIMARY KEY,
    display_name text NOT NULL CHECK (length(display_name) > 0)
);

CREATE TABLE IF NOT EXISTS product_direction (
    direction_id text PRIMARY KEY,
    name text NOT NULL UNIQUE CHECK (length(name) > 0),
    owner_id text REFERENCES product_owner(owner_id) ON DELETE NO ACTION
);

CREATE TABLE IF NOT EXISTS topic (
    topic_id text PRIMARY KEY,
    name text NOT NULL CHECK (length(name) > 0),
    description text NOT NULL DEFAULT '',
    direction_id text REFERENCES product_direction(direction_id) ON DELETE NO ACTION
);

CREATE TABLE IF NOT EXISTS topic_sla (
    topic_id text PRIMARY KEY REFERENCES topic(topic_id) ON DELETE NO ACTION,
    reaction_hours numeric NOT NULL
        CHECK (reaction_hours > 0 AND reaction_hours < 'Infinity'::numeric)
);

CREATE TABLE IF NOT EXISTS review_batch (
    batch_id uuid PRIMARY KEY,
    state text NOT NULL CHECK (state IN ('received', 'queued', 'labeling', 'done', 'failed')),
    received_at timestamptz NOT NULL,
    accepted_count integer NOT NULL DEFAULT 0 CHECK (accepted_count >= 0),
    rejected_count integer NOT NULL DEFAULT 0 CHECK (rejected_count >= 0),
    warnings text[] NOT NULL DEFAULT '{}',
    progress smallint CHECK (progress BETWEEN 0 AND 100),
    markup_queued boolean
);

CREATE TABLE IF NOT EXISTS review (
    review_id uuid PRIMARY KEY,
    source text NOT NULL CHECK (source IN ('banki_ru', 'sravni_ru', 'app_store', 'google_play', 'file_import', 'api_batch')),
    external_id text,
    text text NOT NULL CHECK (length(text) BETWEEN 1 AND 20000),
    rating smallint NOT NULL CHECK (rating BETWEEN 1 AND 5),
    published_at timestamptz NOT NULL,
    received_at timestamptz NOT NULL,
    first_batch_id uuid REFERENCES review_batch(batch_id) ON DELETE NO ACTION,
    CHECK (external_id IS NULL OR length(external_id) > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS review_source_external_id_uq
    ON review(source, external_id) WHERE external_id IS NOT NULL AND external_id <> '';
CREATE INDEX IF NOT EXISTS review_published_at_idx ON review(published_at);

CREATE TABLE IF NOT EXISTS review_topic (
    review_id uuid NOT NULL REFERENCES review(review_id) ON DELETE NO ACTION,
    topic_id text NOT NULL REFERENCES topic(topic_id) ON DELETE NO ACTION,
    sentiment text NOT NULL CHECK (sentiment IN ('positive', 'neutral', 'negative')),
    PRIMARY KEY (review_id, topic_id)
);
CREATE INDEX IF NOT EXISTS review_topic_topic_sentiment_idx
    ON review_topic(topic_id, sentiment, review_id);

CREATE TABLE IF NOT EXISTS feedback_case (
    case_id uuid PRIMARY KEY,
    review_id uuid NOT NULL,
    topic_id text NOT NULL,
    direction_id text NOT NULL REFERENCES product_direction(direction_id) ON DELETE NO ACTION,
    owner_id text REFERENCES product_owner(owner_id) ON DELETE NO ACTION,
    status text NOT NULL DEFAULT 'new'
        CHECK (status IN ('new', 'in_progress', 'on_review', 'rejected', 'closed', 'escalated')),
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    created_at timestamptz NOT NULL,
    due_at timestamptz,
    assigned_at timestamptz,
    first_reaction_at timestamptz,
    closed_at timestamptz,
    escalated_at timestamptz,
    CONSTRAINT feedback_case_review_topic_fk
        FOREIGN KEY (review_id, topic_id) REFERENCES review_topic(review_id, topic_id) ON DELETE NO ACTION,
    CONSTRAINT feedback_case_one_per_review_topic_uq UNIQUE (review_id, topic_id),
    CHECK ((owner_id IS NULL AND due_at IS NULL AND assigned_at IS NULL)
        OR (owner_id IS NOT NULL AND due_at IS NOT NULL AND assigned_at IS NOT NULL)),
    CHECK (due_at IS NULL OR due_at > created_at),
    CHECK (assigned_at IS NULL OR assigned_at >= created_at),
    CHECK (first_reaction_at IS NULL OR first_reaction_at >= created_at),
    CHECK ((status = 'closed' AND closed_at IS NOT NULL) OR (status <> 'closed' AND closed_at IS NULL)),
    CHECK (status <> 'escalated' OR (escalated_at IS NOT NULL AND first_reaction_at IS NULL))
);
CREATE INDEX IF NOT EXISTS feedback_case_direction_status_idx ON feedback_case(direction_id, status);
CREATE INDEX IF NOT EXISTS feedback_case_due_unreacted_idx ON feedback_case(due_at)
    WHERE owner_id IS NOT NULL AND first_reaction_at IS NULL AND status NOT IN ('closed', 'rejected');
CREATE INDEX IF NOT EXISTS feedback_case_closed_at_idx ON feedback_case(closed_at) WHERE status = 'closed';

CREATE TABLE IF NOT EXISTS case_status_history (
    history_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    case_id uuid NOT NULL REFERENCES feedback_case(case_id) ON DELETE NO ACTION,
    at timestamptz NOT NULL,
    from_status text NOT NULL CHECK (from_status IN ('new', 'in_progress', 'on_review', 'rejected', 'closed', 'escalated')),
    to_status text NOT NULL CHECK (to_status IN ('new', 'in_progress', 'on_review', 'rejected', 'closed', 'escalated')),
    author_id text NOT NULL,
    reason text
);
CREATE INDEX IF NOT EXISTS case_status_history_case_at_idx ON case_status_history(case_id, at);

CREATE TABLE IF NOT EXISTS push_device_registration (
    registration_id uuid PRIMARY KEY,
    employee_id text NOT NULL,
    token text NOT NULL CHECK (length(token) > 0),
    platform text NOT NULL CHECK (platform IN ('ios', 'android')),
    provider text CHECK (provider IN ('apns', 'rustore', 'fcm', 'hms')),
    UNIQUE (employee_id, token)
);
CREATE INDEX IF NOT EXISTS push_device_registration_employee_idx ON push_device_registration(employee_id);

CREATE TABLE IF NOT EXISTS da_event_outbox (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_type text NOT NULL CHECK (event_type IN ('case_created', 'case_escalated', 'case_closed')),
    aggregate_id uuid NOT NULL,
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    published_at timestamptz,
    UNIQUE (event_type, aggregate_id)
);
CREATE INDEX IF NOT EXISTS da_event_outbox_pending_idx
    ON da_event_outbox(event_id) WHERE published_at IS NULL;
