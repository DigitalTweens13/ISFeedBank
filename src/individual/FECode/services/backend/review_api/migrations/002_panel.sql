-- Additive extension to DACode 001. Install only in a dedicated MVP database.
-- Keep DA's UUIDs. The REST job identifier can also be an arbitrary string.
SET LOCAL lock_timeout = '5s';
CREATE SCHEMA panel;
ALTER TABLE review ALTER COLUMN rating DROP NOT NULL;
ALTER TABLE topic ADD COLUMN auto_create_case smallint NOT NULL DEFAULT 0
    CHECK (auto_create_case IN (0,1) AND (auto_create_case=0 OR direction_id IS NOT NULL));
ALTER TABLE review_topic ADD COLUMN routing_reason text
    CHECK (routing_reason IN ('registered','no_route','outside_scope','legacy'));
ALTER TABLE feedback_case ADD COLUMN target_owner_id text REFERENCES product_owner,
    ADD COLUMN reaction_hours integer CHECK (reaction_hours>0);
ALTER TABLE case_status_history ADD COLUMN version integer;
CREATE UNIQUE INDEX panel_history_version ON case_status_history(case_id,version);

CREATE TABLE panel.reviews(
    review_id text PRIMARY KEY, uid uuid UNIQUE NOT NULL REFERENCES review(review_id),
    published_date text NOT NULL, payload text NOT NULL,
    status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','awaiting_topics','completed','failed')),
    error text, annotated smallint NOT NULL DEFAULT 0);
CREATE INDEX panel_published ON panel.reviews(published_date);
CREATE TABLE panel.fragments(
    fragment_id text PRIMARY KEY, review_id text NOT NULL REFERENCES panel.reviews,
    sentiment text NOT NULL, payload text NOT NULL);
CREATE INDEX panel_fragment_review ON panel.fragments(review_id);
CREATE TABLE panel.fragment_topic(
    fragment_id text NOT NULL REFERENCES panel.fragments, topic_id text, complaint_id text,
    UNIQUE NULLS NOT DISTINCT(fragment_id,topic_id));
CREATE TABLE panel.labeling_outbox(
    review_id text PRIMARY KEY REFERENCES panel.reviews, payload text NOT NULL, sent smallint DEFAULT 0 NOT NULL);
CREATE INDEX panel_labels_pending ON panel.labeling_outbox(review_id) WHERE sent=0;
CREATE TABLE panel.case_outbox(
    case_id text PRIMARY KEY, review_id text NOT NULL REFERENCES panel.labeling_outbox, topic_id text NOT NULL,
    occurred_at timestamptz NOT NULL, sent smallint NOT NULL DEFAULT 0, suppressed smallint NOT NULL DEFAULT 0,
    UNIQUE(review_id, topic_id));
CREATE TABLE panel.snapshot_version(singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
    revision uuid NOT NULL DEFAULT gen_random_uuid());
INSERT INTO panel.snapshot_version DEFAULT VALUES;

-- Compatibility projections. Domain records and their history live in DA tables.
CREATE VIEW panel.product_direction AS SELECT direction_id AS direction,owner_id FROM public.product_direction;
CREATE VIEW panel.topic AS SELECT t.topic_id,t.name,t.direction_id AS direction,t.auto_create_case,
    COALESCE(s.reaction_hours,24)::int AS reaction_hours FROM public.topic t LEFT JOIN public.topic_sla s USING(topic_id);
CREATE VIEW panel.review_topic AS
    SELECT r.review_id,t.topic_id,t.sentiment,t.routing_reason
    FROM panel.reviews r JOIN public.review_topic t ON t.review_id=r.uid;
CREATE VIEW panel.feedback_case AS
    SELECT c.case_id::text AS case_id,r.review_id,c.topic_id,c.direction_id AS direction,c.status,
           c.created_at,c.target_owner_id,c.reaction_hours,c.owner_id,c.due_at,c.first_reaction_at,
           c.escalated_at,c.closed_at,c.version
    FROM public.feedback_case c JOIN panel.reviews r ON r.uid=c.review_id;
CREATE VIEW panel.case_history AS
    SELECT case_id::text AS case_id,version,at,CASE WHEN version>1 THEN from_status END AS from_status,
           to_status,author_id,reason FROM public.case_status_history;

CREATE FUNCTION panel.edit_topic() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE public.topic SET direction_id=NEW.direction,auto_create_case=NEW.auto_create_case
        WHERE topic_id=OLD.topic_id;
    INSERT INTO public.topic_sla(topic_id,reaction_hours) VALUES(OLD.topic_id,NEW.reaction_hours)
        ON CONFLICT(topic_id) DO UPDATE SET reaction_hours=EXCLUDED.reaction_hours;
    RETURN NEW;
END $$;
CREATE TRIGGER edit_topic INSTEAD OF UPDATE ON panel.topic FOR EACH ROW EXECUTE FUNCTION panel.edit_topic();

CREATE FUNCTION panel.write_case() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP='INSERT' THEN
        INSERT INTO public.feedback_case(case_id,review_id,topic_id,direction_id,created_at,target_owner_id,reaction_hours)
            SELECT NEW.case_id::uuid, uid, NEW.topic_id, NEW.direction, NEW.created_at, NEW.target_owner_id, NEW.reaction_hours
            FROM panel.reviews WHERE review_id=NEW.review_id;
        INSERT INTO public.case_status_history(case_id,version,at,from_status,to_status,author_id,reason)
            VALUES(NEW.case_id::uuid,1,NEW.created_at,'new','new','Система','Обращение зарегистрировано');
    ELSE
        UPDATE public.feedback_case SET status=NEW.status,version=NEW.version,
            first_reaction_at=NEW.first_reaction_at,escalated_at=NEW.escalated_at,closed_at=NEW.closed_at,
            owner_id=NEW.owner_id,due_at=NEW.due_at,
            assigned_at=CASE WHEN OLD.owner_id IS NULL AND NEW.owner_id IS NOT NULL
                             THEN GREATEST(created_at,clock_timestamp()) ELSE assigned_at END
            WHERE case_id=OLD.case_id::uuid AND version=OLD.version;
        IF NOT FOUND THEN RAISE EXCEPTION 'Stale case version' USING ERRCODE='40001'; END IF;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER write_case INSTEAD OF INSERT OR UPDATE ON panel.feedback_case FOR EACH ROW EXECUTE FUNCTION panel.write_case();

CREATE FUNCTION panel.append_history() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO public.case_status_history(case_id,version,at,from_status,to_status,author_id,reason)
        VALUES(NEW.case_id::uuid, NEW.version, NEW.at, NEW.from_status, NEW.to_status, NEW.author_id, NEW.reason);
    RETURN NEW;
END $$;
CREATE TRIGGER append_history INSTEAD OF INSERT ON panel.case_history FOR EACH ROW EXECUTE FUNCTION panel.append_history();

-- A committed revision is part of every Redis key, even when Redis was down during a change.
CREATE FUNCTION panel.bump() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE panel.snapshot_version SET revision=gen_random_uuid();
    RETURN NULL;
END $$;
CREATE TRIGGER review_revision AFTER INSERT OR UPDATE OR DELETE ON panel.reviews
    FOR EACH STATEMENT EXECUTE FUNCTION panel.bump();
CREATE TRIGGER case_revision AFTER INSERT OR UPDATE OR DELETE ON public.feedback_case
    FOR EACH STATEMENT EXECUTE FUNCTION panel.bump();
CREATE TRIGGER topic_revision AFTER INSERT OR UPDATE OR DELETE ON public.review_topic
    FOR EACH STATEMENT EXECUTE FUNCTION panel.bump();
