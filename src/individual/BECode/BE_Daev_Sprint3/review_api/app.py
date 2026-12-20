from contextlib import asynccontextmanager
from datetime import date

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError

from .access import Actor, Sessions, router as session_router
from .contracts import Analytics, Assignment, Failure, Fragment, Job, Review, ReviewResult, Status
from .contracts import CaseStatus, RouteEdit, CaseDetail, Direction, CaseSummary, OwnerSettings, RouteSettings, RouteSnapshot, UnroutedNegative
from .contracts import PendingCase, PublishedCase
from .responses import ContractRoute, errors, invalid_request
from .outbox import LabelingInput, enqueue
from .store import Conflict, MissingJob, Store, default_store


def require_analyst(actor: Actor):
    actor.require('cx_analyst')


def create_app(store: Store | None = None, *, interactive=False) -> FastAPI:
    # The standalone integration harness accepts machine fixtures. The panel
    # always requires a user session, including on the legacy upload paths.
    intake = [Depends(require_analyst)] if interactive else []

    @asynccontextmanager
    async def lifespan(app):
        app.state.store = store if store is not None else default_store()
        yield

    app = FastAPI(title="ISFeedBank Reviews API", version="1.0.0", lifespan=lifespan)

    app.router.route_class = ContractRoute
    app.add_exception_handler(RequestValidationError, invalid_request)
    app.state.sessions = Sessions()
    app.include_router(session_router)

    @app.exception_handler(MissingJob)
    async def missing_job(request, exc):
        return JSONResponse(status_code=404, content={"detail": "Job not found"})

    @app.exception_handler(Conflict)
    async def conflict(request, exc):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(ValueError)
    async def invalid_result(request, exc):
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    result_errors = errors(404, 409, 422)

    @app.post("/api/v1/reviews", dependencies=intake, status_code=202, tags=["Reviews"])
    def submit(review: Review, request: Request) -> Job:
        return request.app.state.store.submit(review)

    @app.post("/api/v1/labeling-tasks", dependencies=intake, status_code=202, tags=["AMQP bridge"])
    def submit_labeling(item: LabelingInput, request: Request) -> Job:
        return enqueue(request.app.state.store, item)

    @app.get("/api/v1/jobs", tags=["Jobs"], responses=errors(422))
    def list_jobs(request: Request, status: Status | None = None,
                  limit: int = Query(100, ge=1, le=500), after: str = "") -> list[Job]:
        return request.app.state.store.list_jobs(status, limit, after)

    @app.get("/api/v1/jobs/{job_id}", tags=["Jobs"], responses=errors(404, 422))
    def get_job(job_id: str, request: Request) -> Job:
        return request.app.state.store.get_job(job_id)

    @app.get("/api/v1/jobs/{job_id}/review", tags=["ML"], responses=errors(404, 422))
    def get_review(job_id: str, request: Request) -> Review:
        return request.app.state.store.get_review(job_id)

    @app.put("/api/v1/jobs/{job_id}/fragments", tags=["ML"], responses=result_errors)
    def put_fragments(job_id: str, fragments: list[Fragment], request: Request) -> Job:
        return request.app.state.store.annotate(job_id, fragments)

    @app.get("/api/v1/jobs/{job_id}/fragments", tags=["ML"], responses=result_errors)
    def get_fragments(job_id: str, request: Request) -> list[Fragment]:
        return request.app.state.store.get_fragments(job_id)

    @app.put("/api/v1/jobs/{job_id}/assignments", tags=["ML"], responses=result_errors)
    def put_assignments(job_id: str, assignments: list[Assignment], request: Request) -> Job:
        return request.app.state.store.assign(job_id, assignments)

    @app.get("/api/v1/jobs/{job_id}/assignments", tags=["ML"], responses=result_errors)
    def get_assignments(job_id: str, request: Request) -> list[Assignment]:
        return request.app.state.store.get_assignments(job_id)

    @app.put("/api/v1/jobs/{job_id}/failure", tags=["Jobs"], responses=result_errors)
    def put_failure(job_id: str, failure: Failure, request: Request) -> Job:
        return request.app.state.store.fail(job_id, failure.error)

    @app.get("/api/v1/jobs/{job_id}/result", tags=["Jobs"], responses=result_errors)
    def get_result(job_id: str, request: Request) -> ReviewResult:
        return request.app.state.store.get_result(job_id)

    @app.get("/api/v1/jobs/{job_id}/case-events", tags=["AMQP bridge"], responses=result_errors)
    def pending_case_events(job_id: str, request: Request) -> list[PendingCase]:
        return request.app.state.store.pending_case_events(job_id)

    @app.put("/api/v1/jobs/{job_id}/case-events/{case_id}/published", tags=["AMQP bridge"],
             responses=errors(404, 422))
    def mark_case_published(job_id: str, case_id: str, request: Request) -> PublishedCase:
        if not request.app.state.store.mark_case_published(job_id, case_id):
            raise HTTPException(status_code=404, detail="Case event not found")
        return {"case_id": case_id, "published": True}

    @app.get("/api/v1/analytics/dashboard", tags=["Analytics"],
             operation_id="getDashboard", responses=errors(422))
    def dashboard(request: Request, date_from: date, date_to: date,
                  topic_id: str | None = Query(None, min_length=1)) -> Analytics:
        return request.app.state.store.analytics(date_from, date_to, topic_id)

    @app.get("/api/v1/routing/topics", tags=["Routing"], responses=errors(401))
    def routes(request: Request, actor: Actor) -> list[RouteSnapshot]:
        rows = request.app.state.store.list_routes()
        if actor.direction:
            return [r for r in rows if r.direction == actor.direction]
        return rows

    @app.put("/api/v1/routing/topics/{topic_id}", tags=["Routing"],
             responses=errors(401, 403, 409, 422))
    def configure_route(request: Request, actor: Actor, topic_id: str, settings: RouteEdit | RouteSettings) -> RouteSnapshot:
        actor.require("admin")
        return request.app.state.store.set_route(topic_id, settings)

    @app.put("/api/v1/routing/directions/{direction}/owner", tags=["Routing"],
             responses=errors(401, 403, 422))
    def configure_owner(request: Request, actor: Actor, direction: Direction, settings: OwnerSettings) -> OwnerSettings:
        actor.require("admin")
        request.app.state.store.set_owner(direction, settings.owner_id)
        return settings

    @app.get("/api/v1/cases", tags=["Cases"], operation_id="listCases",
             responses=errors(401, 403, 422))
    def cases(request: Request, actor: Actor, direction: Direction | None = None, review_id: str | None = None,
              limit: int = Query(100, ge=1, le=500), after: str = "",
              status: CaseStatus | None = None, escalated: bool | None = None) -> list[CaseSummary]:
        actor.require("head_of_direction", "product_owner", "cx_analyst")
        if actor.direction:
            if direction and direction != actor.direction:
                raise HTTPException(403, "Недоступное направление")
            direction = actor.direction
        return request.app.state.store.list_cases(direction, review_id, limit, after, status, escalated)

    @app.get("/api/v1/cases/{case_id}", tags=["Cases"], operation_id="getCase",
             responses=errors(401, 403, 404, 422))
    def case_detail(request: Request, actor: Actor, case_id: str) -> CaseDetail:
        actor.require("head_of_direction", "product_owner")
        case = request.app.state.store.get_case(case_id, direction=actor.direction)
        if case is None:
            raise HTTPException(status_code=404, detail="Case not found")
        return case

    @app.get("/api/v1/analytics/unrouted-negatives", tags=["Analytics"], responses=errors(422))
    def unrouted(request: Request, date_from: date, date_to: date, topic_id: str | None = None,
                 limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)) -> list[UnroutedNegative]:
        return request.app.state.store.unrouted(date_from, date_to, topic_id, limit, offset)

    return app


app = create_app()
