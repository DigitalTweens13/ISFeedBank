"""Case registration for negative review/topic pairs. No changes to ML labels."""

import re
from datetime import datetime, timezone
from uuid import NAMESPACE_URL, UUID, uuid5

from .contracts import Fragment, TopicRoute

DEFAULTS = {"102": "cards", "105": "mortgage", "108": "mobile_app", "109": "branches"}
TOPICS = {
    "100": "Прочее", "101": "Переводы", "102": "Карты", "103": "Оплата",
    "104": "Банкоматы и наличные", "105": "Кредиты и ипотека", "106": "Счета и вклады",
    "107": "Кешбэк и акции", "108": "Приложение и сайт", "109": "Обслуживание", "110": "Страхование",
}

# A broad topic alone is insufficient. Require evidence in a negative fragment
# linked to this topic, never a keyword somewhere else in the review.
SUBJECT = {
    "105": re.compile(r"\bипотек\w*|\bипотечн\w*", re.I),
    "108": re.compile(r"\b(?:приложени\w*|мобильн\w* (?:онлайн[- ]?)?банк\w*|мобайл\w*)\b", re.I),
    "109": re.compile(r"\b(?:отделени\w*|филиал\w*|офис\w*|допофис\w*|кассир\w*|касс[аеуы])\b", re.I),
}
OTHER_CHANNEL = {
    "105": re.compile(r"\bпотребительск\w* кредит", re.I),
    "108": re.compile(r"\b(?:сайт\w*|веб[- ]?верси\w*|через чат|в чат\w* приложения)\b", re.I),
    "109": re.compile(r"\b(?:горяч\w* лини\w*|чат\w*|колл[- ]?центр\w*|контактн\w* центр\w*)\b", re.I),
}


def eligible(topic, quotes):
    if topic == "102":
        return True
    # In a mixed quotation avoid attributing a remote failure to a branch,
    # website failure to the app or a consumer loan to mortgages.
    return any(SUBJECT[topic].search(q) and not OTHER_CHANNEL[topic].search(q) for q in quotes)


def routes(db):
    return [TopicRoute(**dict(row, auto_create_case=bool(row["auto_create_case"])),
                       allowed_direction=DEFAULTS.get(row["topic_id"])) for row in db.execute("""
        SELECT t.topic_id, t.name, t.direction, t.auto_create_case, t.reaction_hours, d.owner_id
        FROM topic t LEFT JOIN product_direction d ON t.direction=d.direction ORDER BY t.topic_id
    """)]


def initialize(db):
    # This runs inside Store's migration transaction. Do not execute a second
    # executescript here, as it would implicitly commit the schema change.
    db.execute("ALTER TABLE review_topic ADD COLUMN routing_reason TEXT")
    db.execute("ALTER TABLE case_outbox ADD COLUMN suppressed INTEGER NOT NULL DEFAULT 0")
    for direction in DEFAULTS.values():
        owner = "demo-" + direction
        db.execute("INSERT INTO product_owner VALUES (?)", (owner,))
        db.execute("INSERT INTO product_direction VALUES (?, ?)", (direction, owner))
    db.executemany("INSERT INTO topic VALUES (?, ?, ?, ?, 24)", [
        (topic, name, DEFAULTS.get(topic), int(topic in DEFAULTS)) for topic, name in TOPICS.items()
    ])
    # No retrospective notifications for completed jobs. Reconcile only
    # outstanding deliveries, preserving their IDs and original clock.
    db.execute("UPDATE review_topic SET routing_reason='legacy' WHERE sentiment='negative'")
    pending = db.execute("SELECT * FROM case_outbox WHERE sent=0").fetchall()
    for old in pending:
        register(db, old["review_id"], pending=old)


def case_identifier(review_id, topic):
    try:
        namespace = UUID(review_id)
        if str(namespace) == review_id:
            return str(uuid5(namespace, topic))
    except ValueError:
        pass
    # REST / CSV also accept arbitrary identifiers.
    return str(uuid5(uuid5(NAMESPACE_URL, "isfeedbank/reviews/" + review_id), topic))


def register(db, review_id, *, pending=None):
    rows = db.execute("""
        SELECT rt.topic_id, t.auto_create_case, t.direction, t.reaction_hours, d.owner_id
        FROM review_topic rt LEFT JOIN topic t USING(topic_id)
        LEFT JOIN product_direction d ON d.direction=t.direction
        WHERE rt.review_id=? AND rt.sentiment='negative' AND (? IS NULL OR rt.topic_id=?)
    """, (review_id, pending and pending["topic_id"], pending and pending["topic_id"])).fetchall()
    created = pending["occurred_at"] if pending else datetime.now(timezone.utc).isoformat()
    for row in rows:
        topic = row["topic_id"]
        reason = "no_route"
        if row["auto_create_case"] and row["owner_id"]:
            quotes = (Fragment.model_validate_json(f["payload"]).text for f in db.execute("""
                SELECT f.payload FROM fragments f JOIN fragment_topic a USING(fragment_id)
                WHERE f.review_id=? AND a.topic_id=? AND f.sentiment='negative'
            """, (review_id, topic)))
            if eligible(topic, quotes):
                reason = "registered"
                cid = pending["case_id"] if pending else case_identifier(review_id, topic)
                db.execute("""
                    INSERT INTO feedback_case
                    (case_id,review_id,topic_id,direction,created_at,target_owner_id,reaction_hours)
                    VALUES (?,?,?,?,?,?,?)
                """, (cid, review_id, topic, row["direction"], created, row["owner_id"], row["reaction_hours"]))
            else:
                reason = "outside_scope"
        query = ("UPDATE public.review_topic SET routing_reason=? WHERE review_id="
                 "(SELECT uid FROM reviews WHERE review_id=?) AND topic_id=?"
                 if getattr(db, 'postgres', False) else
                 "UPDATE review_topic SET routing_reason=? WHERE review_id=? AND topic_id=?")
        db.execute(query, (reason, review_id, topic))
        if pending and reason != "registered":
            db.execute("UPDATE case_outbox SET suppressed=1 WHERE case_id=?", (pending["case_id"],))
