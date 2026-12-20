import json
import sqlite3
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4, uuid5
import pytest
from fastapi.testclient import TestClient
from review_api.app import create_app
from review_api.store import Store
from review_api.outbox import dispatch

@pytest.fixture
def client(tmp_path):
    store=Store(tmp_path/'test.db')
    with TestClient(create_app(store)) as c: yield c,store

def session_headers(client, role, direction=None, owner=None):
    grant = client.post("/api/v1/demo/session", json=dict(role=role, direction=direction, owner=owner))
    grant.raise_for_status()
    return {"Authorization": "Bearer " + grant.json()["access_token"]}


def fixture(name): return json.loads((Path(__file__).parents[1]/'examples'/f'{name}.json').read_text(encoding='utf-8'))

def test_rest(client):
    c,_=client
    for prefix in ('','previous-'):
        review=fixture(prefix+'review'); j=review['review_id']; path=f'/api/v1/jobs/{j}'
        assert c.post('/api/v1/reviews',json=review).status_code==202
        assert c.get(path+'/result').status_code==409
        assert c.put(path+'/fragments',json=fixture(prefix+'fragments')).status_code==200
        assert c.put(path+'/assignments',json=fixture(prefix+'assignments')).status_code==200
        assert c.put(path+'/assignments',json=fixture(prefix+'assignments')).status_code==200
        assert c.get(path+'/result').status_code==200
        assert c.get(path+'/case-events').json() == []
    assert c.get('/api/v1/analytics/dashboard',params=dict(date_from='2026-06-20',date_to='2026-06-20',topic_id='transfers')).json()==fixture('analytics')

def test_outbox(client):
    c,s=client
    event=dict(review_id=str(uuid4()),text='Обезличенный отзыв',source='api_batch',rating=1,published_at='2026-12-19T00:00:00Z')
    assert c.post('/api/v1/labeling-tasks',json=event).status_code==202
    assert c.post('/api/v1/labeling-tasks',json=event).status_code==202
    assert c.post('/api/v1/labeling-tasks',json=dict(event,text='changed')).status_code==409
    def fail(e): raise RuntimeError('broker unavailable')
    with pytest.raises(RuntimeError): dispatch(s,fail)
    sent=[]
    assert dispatch(s,sent.append)==1
    assert sent[0]['review_id']==event['review_id']
    assert dispatch(s,sent.append)==0

def test_invalid(client):
    c,_=client
    assert c.post('/api/v1/labeling-tasks',json={}).status_code==422
    assert c.get('/api/v1/jobs/missing').status_code==404


def prepare_annotation(c, *, via_amqp=True):
    review_id = str(uuid4())
    task = dict(review_id=review_id, text="АБВГДЕ", source="api_batch", rating=2,
                published_at="2026-12-19T15:00:00Z")
    if via_amqp:
        assert c.post("/api/v1/labeling-tasks", json=task).status_code == 202
    else:
        review = {k: v for k, v in task.items() if k != "source"}
        assert c.post("/api/v1/reviews", json=review).status_code == 202
    path = f"/api/v1/jobs/{review_id}"
    sentiments = ["negative", "negative", "positive", "negative", "positive", "negative"]
    topics = ["101", "101", "101", "102", "103", None]
    fragments = [dict(review_id=review_id, fragment_id=f"{review_id}-{i}", start=i, end=i + 1,
                      text=task["text"][i], sentiment=sentiment)
                 for i, sentiment in enumerate(sentiments)]
    assignments = [dict(fragment_id=f["fragment_id"], topic_id=topic, complaint_id=None)
                   for f, topic in zip(fragments, topics)]
    assert c.put(path + "/fragments", json=fragments).status_code == 200
    return task, path, assignments


def test_case_events_are_stable_across_retries_and_restarts(client):
    c, store = client
    task, path, assignments = prepare_annotation(c)
    events = path + "/case-events"
    assert c.get(events).status_code == 409
    assert c.put(path + "/assignments", json=assignments).json()["status"] == "completed"
    pending = c.get(events).json()
    drafts = c.get(path + "/result").json()["case_drafts"]
    assert [e["direction"] for e in pending] == ["cards"]
    assert [d["topic_id"] for d in drafts] == ["102"]
    for event in pending:
        assert set(event) == {"event_type", "case_id", "review_id", "occurred_at", "direction"}
        assert event["event_type"] == "case_created"
        assert event["review_id"] == task["review_id"]
        assert UUID(event["case_id"]) == uuid5(UUID(task["review_id"]), "102")
        assert datetime.fromisoformat(event["occurred_at"]).utcoffset() is not None
    assert Store(store.path).pending_case_events(task["review_id"]) == pending
    case_id = pending[0]["case_id"]
    assert c.put(f"/api/v1/jobs/{uuid4()}/case-events/{case_id}/published").status_code == 404
    for _ in range(2):
        response = c.put(f"{events}/{case_id}/published")
        assert response.status_code == 200
        assert response.json() == {"case_id": case_id, "published": True}
    assert c.post("/api/v1/labeling-tasks", json=task).status_code == 202
    assert c.put(path + "/assignments", json=assignments[::-1]).status_code == 200
    assert c.get(events).json() == pending[1:]
    assert c.get(events).json() == []
    assert c.get(path + "/result").json()["case_drafts"] == drafts


def test_case_outbox_failure_rolls_back_completion(client):
    c, store = client
    _, path, assignments = prepare_annotation(c)
    with store.transaction(write=True) as db:
        db.execute("""CREATE TRIGGER reject_event BEFORE INSERT ON case_outbox
                      WHEN NEW.topic_id = '102' BEGIN SELECT RAISE(ABORT, 'outbox unavailable'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="outbox unavailable"):
        c.put(path + "/assignments", json=assignments)
    assert c.get(path).json()["status"] == "awaiting_topics"
    with store.transaction() as db:
        assert db.execute("SELECT COUNT(*) FROM feedback_case").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM case_outbox").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM fragment_topic").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM review_topic").fetchone()[0] == 0


def test_rest_review_only_stages_events_when_amqp_requested(client):
    c, _ = client
    task, path, assignments = prepare_annotation(c, via_amqp=False)
    assert c.put(path + "/assignments", json=assignments).status_code == 200
    assert c.get(path + "/case-events").json() == []
    assert c.post("/api/v1/labeling-tasks", json=task).status_code == 202
    assert len(c.get(path + "/case-events").json()) == 1


def test_overlapping_quotes_and_multiple_topics(client):
    c, store = client
    job = str(uuid4())
    task = dict(review_id=job, text="Банк 🙁 задержал перевод", source="api_batch", rating=2,
                published_at="2026-12-19T15:00:00Z")
    assert c.post("/api/v1/labeling-tasks", json=task).status_code == 202
    path = f"/api/v1/jobs/{job}"

    def quote(key, start, end, sentiment):
        return dict(review_id=job, fragment_id=key, start=start, end=end,
                    text=task["text"][start:end], sentiment=sentiment)

    fragments = [quote("a", 0, 15, "negative"), quote("b", 7, 23, "positive"),
                 quote("c", 7, 23, "neutral")]
    for bad in (dict(start=-1), dict(start=False), dict(start=15), dict(end=24),
                dict(review_id="wrong"), dict(text="нет"), dict(fragment_id="b")):
        body = [dict(fragments[0], **bad), *fragments[1:]]
        assert c.put(path + "/fragments", json=body).status_code == 422
    for body in (fragments, fragments[::-1]):
        assert c.put(path + "/fragments", json=body).status_code == 200
    assert c.get(path + "/fragments").json() == fragments

    def assignment(key, topic, complaint=None):
        return dict(fragment_id=key, topic_id=topic, complaint_id=complaint)

    assignments = [assignment("a", "101", "C1"), assignment("a", "102", "C2"),
                   assignment("b", "101"), assignment("b", "103"),
                   assignment("c", "103"), assignment("c", "104")]
    for bad in (assignments[:-2], assignments + [assignment("unknown", "105")],
                assignments + [assignment("a", "101", "C2")],
                assignments + [assignment("a", None)], [assignment("a", None)] + assignments,
                assignments + [assignment("b", "102", "C3")]):
        assert c.put(path + "/assignments", json=bad).status_code == 422
    for body in (assignments[::-1], assignments):
        assert c.put(path + "/assignments", json=body).json()["status"] == "completed"
    assert c.put(path + "/assignments", json=assignments[1:]).status_code == 409
    assert c.get(path + "/assignments").json() == assignments
    result = c.get(path + "/result").json()
    expected = [("101", "negative"), ("102", "negative"), ("103", "positive"), ("104", "neutral")]
    assert result["pairs"] == [dict(topic_id=t, sentiment=s) for t, s in expected]
    with store.transaction() as db:
        stored = db.execute("SELECT topic_id, sentiment FROM review_topic WHERE review_id=? ORDER BY topic_id",
                            (job,))
        assert [tuple(row) for row in stored] == expected
    assert result["case_drafts"] == [
        dict(topic_id="102", fragment_ids=["a"], complaint_ids=["C2"]),
    ]
    assert [event["direction"] for event in c.get(path + "/case-events").json()] == ["cards"]
    for topic, label in expected + [(None, None)]:
        params = dict(date_from="2026-12-19", date_to="2026-12-19")
        if topic:
            params["topic_id"] = topic
        selected = c.get("/api/v1/analytics/dashboard", params=params).json()["selected"]
        assert selected["reviews"] == 1
        assert selected["complaints"] == (2 if label is None else int(label == "negative"))
        for sentiment in ("positive", "negative", "neutral"):
            assert selected[sentiment] == int(label is None or label == sentiment)


def test_migrate_old_fragment_assignments_once(tmp_path):
    path = tmp_path / "legacy.sqlite"
    review = fixture("review")
    fragments = fixture("fragments")
    assignments = fixture("assignments")
    job = review["review_id"]
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE reviews (review_id TEXT PRIMARY KEY, published_date TEXT, payload TEXT,
                                  status TEXT, error TEXT, annotated INTEGER);
            CREATE TABLE fragments (fragment_id TEXT PRIMARY KEY, review_id TEXT, sentiment TEXT,
                                    payload TEXT, topic_id TEXT, complaint_id TEXT);
        """)
        for key, status in [(job, "completed"), ("pending", "awaiting_topics")]:
            db.execute("INSERT INTO reviews VALUES (?, ?, ?, ?, NULL, 1)",
                       (key, review["published_at"], json.dumps(dict(review, review_id=key)), status))
        for f, a in zip(fragments, assignments):
            db.execute("INSERT INTO fragments VALUES (?, ?, ?, ?, ?, ?)",
                       (f["fragment_id"], job, f["sentiment"], json.dumps(f), a["topic_id"], a["complaint_id"]))
        for key, fid in ((job, "untagged"), ("pending", "pending-1")):
            f = dict(fragments[0], review_id=key, fragment_id=fid)
            db.execute("INSERT INTO fragments VALUES (?, ?, ?, ?, NULL, NULL)",
                       (fid, key, f["sentiment"], json.dumps(f)))
    db.close()
    assignments.append(dict(fragment_id="untagged", topic_id=None, complaint_id=None))
    for _ in range(2):
        with TestClient(create_app(Store(path))) as c:
            url = f"/api/v1/jobs/{job}"
            assert c.get(url + "/assignments").json() == assignments
            assert c.put(url + "/assignments", json=assignments[::-1]).status_code == 200
            assert c.get(url + "/result").json()["pairs"] == [dict(topic_id="transfers", sentiment="negative")]
            assert c.get(url + "/case-events").json() == []
            pending = "/api/v1/jobs/pending/assignments"
            body = [dict(fragment_id="pending-1", topic_id=topic, complaint_id=None) for topic in ("1", "2")]
            assert c.put(pending, json=body).status_code == 200
            assert c.get(pending).json() == body


def test_unassigned_fragments_do_not_influence_dashboard_sentiment(client):
    c, _ = client
    _, path, assignments = prepare_annotation(c)
    unassigned = [dict(a, topic_id=None) for a in assignments]
    assert c.put(path + "/assignments", json=unassigned + [unassigned[0]]).status_code == 422
    assert c.put(path + "/assignments", json=unassigned).status_code == 200
    assert c.get(path + "/assignments").json() == unassigned
    assert c.get(path + "/result").json()["pairs"] == []
    assert c.get(path + "/case-events").json() == []
    params = dict(date_from="2026-12-19", date_to="2026-12-19")
    selected = c.get("/api/v1/analytics/dashboard", params=params).json()["selected"]
    assert selected["reviews"] == 1
    assert selected["negative"] == selected["positive"] == selected["neutral"] == 0


def complete(c, items, *, rest=False):
    key = str(uuid4())
    text = ". ".join(q for _, q in items)
    task = dict(review_id=key, text=text, rating=5, published_at="2026-12-19T13:00:00+03:00")
    headers = session_headers(c, "cx_analyst")
    if rest:
        assert c.post("/api/v1/reviews", json=task, headers=headers).status_code == 202
    else:
        task["source"] = "api_batch"
        assert c.post("/api/v1/labeling-tasks", json=task, headers=headers).status_code == 202
    url = "/api/v1/jobs/" + key
    fragments, assignments = [], []
    start = 0
    for i, (topic, quote) in enumerate(items):
        fid = f"{key}-{i}"
        fragments.append(dict(fragment_id=fid, review_id=key, sentiment="negative",
                              start=start, end=start + len(quote), text=quote))
        assignments.append(dict(fragment_id=fid, topic_id=topic, complaint_id=None))
        start += len(quote) + 2
    assert c.put(url + "/fragments", json=fragments).status_code == 200
    assert c.put(url + "/assignments", json=assignments).status_code == 200
    return url, c.get(url + "/result").json()


@pytest.mark.parametrize("topic,text,direction", [
    ("102", "Карта заблокирована", "cards"),
    ("105", "Отказали в ипотеке", "mortgage"),
    ("105", "Не могу погасить потребительский кредит", None),
    ("108", "Не открывается мобильное приложение", "mobile_app"),
    ("108", "Сайт недоступен", None),
    ("109", "Долгая очередь в отделении", "branches"),
    ("109", "В чате никто не отвечает", None),
    ("109", "Не дозвонился на горячую линию", None),
    ("100", "Ужасно", None),
    ("101", "Перевод задержан", None),
    ("unknown", "Жалоба", None),
])
def test_direction_depends_on_negative_evidence(client, topic, text, direction):
    c, _ = client
    path, result = complete(c, [(topic, text)])
    decision, = result["routing"]
    assert decision["direction"] == direction
    assert decision["unrouted_negative"] == (direction is None)
    assert bool(result["case_drafts"]) == bool(direction)
    assert [e["direction"] for e in c.get(path + "/case-events").json()] == ([direction] if direction else [])
    assert result["pairs"] == [dict(topic_id=topic, sentiment="negative")]


def test_mixed_feedback_analytics_and_case_details(client):
    c, _ = client
    path, result = complete(c, [("102", "Задержали карту"), ("102", "Карта не работает"),
                                ("105", "Задержали кредит"), ("108", "Приложение зависает"),
                                ("109", "Грубили в чате"), ("101", "Перевод завис")])
    rid = result["review_id"]
    assert len(result["routing"]) == 5
    assert len(c.get(path + "/case-events").json()) == 2
    c.headers.update(session_headers(c, "cx_analyst"))
    assert len(c.get("/api/v1/cases", params={"review_id": rid}).json()) == 2
    c.headers.update(session_headers(c, "head_of_direction", "cards"))
    card, = c.get("/api/v1/cases?direction=cards").json()
    detail = c.get("/api/v1/cases/" + card["case_id"]).json()
    assert detail["review_text"].startswith("Задержали карту")
    assert len(detail["fragment_ids"]) == 2 and detail["owner_id"] is None
    assert c.get("/api/v1/cases/missing").status_code == 404
    period = "?date_from=2026-12-19&date_to=2026-12-19"
    counts = c.get("/api/v1/analytics/dashboard" + period).json()["selected"]
    assert (counts["negative"], counts["registered_cases"], counts["unrouted_negatives"]) == (1, 2, 3)
    url = "/api/v1/analytics/unrouted-negatives" + period
    assert {v["topic_id"] for v in c.get(url).json()} == {"101", "105", "109"}
    assert c.get(url + "&topic_id=105").json() == [
        dict(review_id=rid, topic_id="105", reason="outside_scope")]


def test_directory_and_snapshot_of_owner_and_deadline(client):
    from datetime import timedelta
    c, store = client
    c.headers.update(session_headers(c, "admin"))
    routes = "/api/v1/routing/topics"
    assert len(c.get(routes).json()) == 11
    url = routes + "/102"
    settings = dict(auto_create_case=True, direction="cards")
    for bad in (dict(direction=None), dict(direction="branches"), dict(reaction_hours=0),
                dict(reaction_hours=-1), dict(reaction_hours=True)):
        assert c.put(url, json=dict(settings, **bad)).status_code == 422
    assert c.put(routes + "/100", json=settings).status_code == 422
    owner = "/api/v1/routing/directions/cards/owner"
    assert c.put(owner, json={"owner_id": " "}).status_code == 422
    assert c.put(owner, json={"owner_id": "owner-a"}).status_code == 200
    assert c.put(url, json=dict(settings, reaction_hours=6)).status_code == 200
    path, result = complete(c, [("102", "Карта заблокирована")])
    cid = result["routing"][0]["case_id"]
    assert c.put(owner, json={"owner_id": "owner-b"}).status_code == 200
    assert c.put(url, json=dict(settings, auto_create_case=False)).status_code == 200
    assert complete(c, [("102", "Карта заблокирована")])[1]["routing"][0]["unrouted_negative"]
    assert c.get(path + "/result").json() == result
    case = store.get_case(cid)
    assert case.target_owner_id == "owner-a" and case.reaction_hours == 6
    due = case.created_at + timedelta(hours=6)
    with pytest.raises(ValueError):
        store.assign_case(cid, "owner-b", due)
    assert store.assign_case(cid, "owner-a", due)
    fresh = Store(store.path)
    assert not fresh.assign_case(cid, "owner-b", due + timedelta(days=1))
    assert fresh.get_case(cid).owner_id == "owner-a" and fresh.get_case(cid).due_at == due
    assert c.put(url, json=settings).json()["reaction_hours"] == 24


def test_migration_keeps_pending_ids_without_replaying_sent_events(tmp_path):
    path = tmp_path / "v1.sqlite"
    rid = str(uuid4())
    created = "2026-12-19T10:00:00+00:00"
    ids = {tid: str(uuid5(UUID(rid), tid)) for tid in ("101", "102", "108")}
    with sqlite3.connect(path) as db:
        db.executescript("""
            PRAGMA user_version=1;
            CREATE TABLE review_topic (review_id TEXT, topic_id TEXT, sentiment TEXT,
                                       PRIMARY KEY(review_id, topic_id));
            CREATE TABLE case_outbox (case_id TEXT PRIMARY KEY, review_id TEXT, topic_id TEXT,
                                      occurred_at TEXT, sent INTEGER, UNIQUE(review_id,topic_id));
            CREATE TABLE reviews (review_id TEXT PRIMARY KEY, published_date TEXT, payload TEXT,
                                  status TEXT, error TEXT, annotated INTEGER);
        """)
        db.execute("INSERT INTO reviews VALUES (?, '2026-12-19', ?, 'completed', NULL, 1)",
                   (rid, json.dumps(dict(fixture("review"), review_id=rid))))
        for tid, cid in ids.items():
            db.execute("INSERT INTO review_topic VALUES (?, ?, 'negative')", (rid, tid))
            db.execute("INSERT INTO case_outbox VALUES (?, ?, ?, ?, ?)", (cid, rid, tid, created, tid == "108"))
    for _ in range(2):
        store = Store(path)
        assert store.pending_case_events(rid) == [dict(event_type="case_created", review_id=rid,
            case_id=ids["102"], direction="cards", occurred_at=created)]
        assert store.get_case(ids["102"]).created_at == datetime.fromisoformat(created)
        assert store.get_case(ids["101"]) is store.get_case(ids["108"]) is None
        with store.transaction() as db:
            assert dict(db.execute("SELECT topic_id, routing_reason FROM review_topic")) == {
                "101": "no_route", "102": "registered", "108": "legacy"}
            assert tuple(db.execute("SELECT sent,suppressed FROM case_outbox WHERE topic_id='101'").fetchone()) == (0, 1)


def test_bg_uses_registered_policy_after_reconfiguration(client):
    from datetime import timedelta
    pytest.importorskip("case_processing")
    from case_processing.memory import RecordingNotifyPort
    from review_api.bg_adapter import handle_registered

    c, store = client
    c.headers.update(session_headers(c, "admin"))
    route = "/api/v1/routing/topics/102"
    owner = "/api/v1/routing/directions/cards/owner"
    settings = dict(direction="cards", auto_create_case=True, reaction_hours=6)
    assert c.put(route, json=settings).status_code == 200
    assert c.put(owner, json={"owner_id": "original"}).status_code == 200
    path, _ = complete(c, [("102", "Карта заблокирована")])
    event, = c.get(path + "/case-events").json()
    assert c.put(route, json=dict(settings, reaction_hours=48)).status_code == 200
    assert c.put(owner, json={"owner_id": "replacement"}).status_code == 200
    sink = RecordingNotifyPort()
    assignment = handle_registered(store, event, sink)
    assert assignment.owner_id == "original"
    assert assignment.due_at == datetime.fromisoformat(event["occurred_at"]) + timedelta(hours=6)
    assert handle_registered(Store(store.path), event, sink) is None
    assert len(sink.sent) == 1


def test_unrelated_fragment_cannot_qualify_another_topic(client):
    c, _ = client
    _, result = complete(c, [("105", "Кредит не одобрили"), ("109", "Чат по ипотеке не отвечает")])
    assert [r["reason"] for r in result["routing"]] == ["outside_scope", "outside_scope"]
    assert not result["case_drafts"]
