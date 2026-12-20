-- Additive. Roll back the application independently, retaining the import history.
-- No rewrites of existing reviews or DA batches. Only index the new table.
SET LOCAL lock_timeout = '5s';
CREATE TABLE panel.review_batch_item (
    batch_id uuid NOT NULL REFERENCES public.review_batch(batch_id),
    position integer NOT NULL CHECK (position BETWEEN 1 AND 1000),
    review_id text NOT NULL REFERENCES panel.reviews(review_id),
    PRIMARY KEY (batch_id, position),
    UNIQUE (batch_id, review_id)
);
CREATE INDEX panel_batch_by_review ON panel.review_batch_item(review_id);
