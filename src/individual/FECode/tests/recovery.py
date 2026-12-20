"""Stage already analysed tasks with lost case publications before an isolated AMQP restart."""
from datetime import datetime
import time
from fastapi.testclient import TestClient
from e2e import isolated_site, real_worker, browser
from app.site import panel
from services.backend.tests.test_api import complete


def main():
    with isolated_site() as (store, out, tmp):
        with TestClient(panel(store)) as c:
            for i in range(5):
                complete(c,[('102',f'Карта заблокирована, пример {i+1}')])
        with store.transaction(write=True) as db:
            db.execute("UPDATE labeling_outbox SET sent=1")
            assert db.execute("SELECT COUNT(*) FROM case_outbox WHERE sent=0").fetchone()[0]==5
        with real_worker(store,out,tmp):
            for _ in range(120):
                with store.transaction() as db:
                    rows = db.execute("""SELECT f.*, o.sent FROM feedback_case f
                        JOIN case_outbox o USING(case_id)""").fetchall()
                    if len(rows)==5 and all(r['owner_id'] and r['sent'] for r in rows):
                        assert all(r['version']==2 and r['owner_id']==r['target_owner_id'] and
                            (datetime.fromisoformat(r['due_at']) - datetime.fromisoformat(r['created_at'])).total_seconds()
                            == r['reaction_hours']*3600 for r in rows)
                        break
                time.sleep(1)
            else:
                raise TimeoutError("Не восстановлены назначения после перезапуска")
            print("OK · 5 ранее неотправленных событий, 5 назначений, сроки и версии сходятся",flush=True)
            browser("recovery")


if __name__ == '__main__':
    main()
