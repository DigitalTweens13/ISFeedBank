"""Mount the built analyst panel on an isolated local instance of BE_Daev_Sprint3."""
from app.assets import WEB_DIST
from app.batches import router as batches
from fastapi import HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field
from review_api.contracts import CaseDetail, CaseId, CaseStatus, Direction, Status, TopicPair
from review_api.responses import document_batch_errors, errors
from app.workflow import change_status, Change
import json
from fastapi.staticfiles import StaticFiles
from review_api.app import create_app
from review_api.access import Actor
from review_api.privacy import mask_contacts

document_batch_errors(batches)


class Decision(BaseModel):
    topic_id: str
    reason: str
    case_id: CaseId | None
    status: CaseStatus | None
    direction: Direction | None


class PanelReview(BaseModel):
    id: str
    date: str = Field(json_schema_extra={"format": "date"})
    text: str
    source: str | None
    rating: float | None
    status: Status
    pairs: list[TopicPair]
    decisions: list[Decision]


def panel(store):
    app = create_app(store, interactive=True)
    app.include_router(batches)

    @app.get('/api/v1/panel/evidence/{job_id}')
    def evidence(job_id: str, actor: Actor):
        actor.require("cx_analyst")
        return {"fragments": store.get_fragments(job_id), "assignments": store.get_assignments(job_id)}

    root = WEB_DIST

    @app.get('/',include_in_schema=False)
    def home():
        return RedirectResponse('/panel/')

    @app.patch('/api/v1/cases/{case_id}/status', operation_id='patchCaseStatus',
               responses=errors(401, 403, 404, 409, 422))
    def transition(case_id: str, cmd: Change, actor: Actor) -> CaseDetail:
        actor.require("product_owner")
        if (cmd.role, cmd.direction, cmd.owner) != (actor.role, actor.direction, actor.owner):
            raise HTTPException(403, 'Профиль обращения не совпадает с текущей сессией')
        return change_status(store,case_id,cmd)

    @app.get('/api/v1/panel/snapshot', responses=errors(401, 403))
    def snapshot(actor: Actor) -> list[PanelReview]:
        actor.require("cx_analyst")
        if hasattr(store, 'snapshot'):
            return store.snapshot(load_snapshot)
        with store.transaction() as db:
            return load_snapshot(db)

    def load_snapshot(db):
        rows = {}
        source = "o.payload::jsonb->>'source'" if getattr(db,'postgres',False) else "json_extract(o.payload,'$.source')"
        for row in db.execute(f"""SELECT r.review_id,r.status,r.published_date,r.payload,
                {source} AS source
                FROM reviews r LEFT JOIN labeling_outbox o USING(review_id) ORDER BY r.review_id"""):
            original=json.loads(row['payload'])
            rows[row['review_id']]=dict(id=row['review_id'],date=row['published_date'],text=mask_contacts(original['text']),
                source=row['source'],rating=original.get('rating'),status=row['status'],pairs=[],decisions=[])
        for pair in db.execute('SELECT review_id,topic_id,sentiment FROM review_topic ORDER BY topic_id'):
            key,topic,tone = pair['review_id'],pair['topic_id'],pair['sentiment']
            if rows[key]['status']=='completed':
                rows[key]['pairs'].append(dict(topic_id=topic,sentiment=tone))
        # Keep all three outcomes authoritative, even after an admin changes a route.
        for decision in db.execute("""
            SELECT t.review_id, t.topic_id, t.routing_reason AS reason,
                   c.case_id, c.status, c.direction
            FROM review_topic t LEFT JOIN feedback_case c USING(review_id, topic_id)
            WHERE t.sentiment='negative' AND t.routing_reason IS NOT NULL
            ORDER BY t.topic_id
        """):
            row = rows[decision['review_id']]
            if row['status'] == 'completed':
                row['decisions'].append(dict(decision))
        return list(rows.values())
    @app.get('/panel/', response_class=HTMLResponse, include_in_schema=False)
    @app.get('/panel/index.html', response_class=HTMLResponse, include_in_schema=False)
    def index():
        return (root / 'index.html').read_text(encoding='utf-8').replace('<html lang="ru">','<html lang="ru" data-source="api">')

    @app.get('/panel/mobile/', response_class=HTMLResponse, include_in_schema=False)
    @app.get('/panel/mobile/index.html', response_class=HTMLResponse, include_in_schema=False)
    def mobile_index():
        page = root / 'mobile' / 'index.html'
        if not page.is_file():
            return HTMLResponse('Сначала выполните npm run preview:mobile', status_code=404)
        return page.read_text(encoding='utf-8').replace('<html lang="ru">','<html lang="ru" data-source="api">')

    app.mount('/panel', StaticFiles(directory=root), name='panel')
    return app
