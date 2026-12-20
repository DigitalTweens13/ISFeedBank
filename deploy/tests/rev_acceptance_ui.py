"""One isolated panel, no broker. The browser test injects a failed ML result."""
from e2e import browser, isolated_site


if __name__ == '__main__':
    with isolated_site() as (store, _, _):
        browser('rev_acceptance_ui')
        with store.transaction() as db:
            for table in ('reviews', 'review_batch', 'review_batch_item', 'labeling_outbox'):
                assert db.execute('SELECT count(*) FROM ' + table).fetchone()[0] == 1
