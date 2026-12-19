from contextlib import asynccontextmanager
from datetime import date

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from .contracts import Analytics, Assignment, Failure, Fragment, Job, Review, ReviewResult, Status
from .contracts import CaseDetail, Direction, FeedbackCase, OwnerSettings, RouteSettings, TopicRoute, UnroutedNegative
from .outbox import LabelingInput, enqueue
from .store import Conflict, MissingJob, Store, default_store


def create_app(store: Store | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        app.state.store = store if store is not None else default_store()
        yield

    app = FastAPI(title="ISFeedBank Reviews API", version="1.0.0", lifespan=lifespan)

    @app.exception_handler(MissingJob)
    async def missing_job(request, exc):
        return JSONResponse(status_code=404, content={"detail": "Job not found"})

    @app.exception_handler(Conflict)
    async def conflict(request, exc):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(ValueError)
    async def invalid_result(request, exc):
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    result_errors = {404: {"description": "Job not found"}, 409: {"description": "Invalid job state"}}

    @app.post("/api/v1/reviews", status_code=202, tags=["Reviews"])
    def submit(review: Review, request: Request) -> Job:
        return request.app.state.store.submit(review)

    @app.post("/api/v1/labeling-tasks", status_code=202, tags=["AMQP bridge"])
    def submit_labeling(item: LabelingInput, request: Request) -> Job:
        return enqueue(request.app.state.store, item)

    @app.get("/api/v1/jobs", tags=["Jobs"])
    def list_jobs(request: Request, status: Status | None = None,
                  limit: int = Query(100, ge=1, le=500), after: str = "") -> list[Job]:
        return request.app.state.store.list_jobs(status, limit, after)

    @app.get("/api/v1/jobs/{job_id}", tags=["Jobs"], responses={404: result_errors[404]})
    def get_job(job_id: str, request: Request) -> Job:
        return request.app.state.store.get_job(job_id)

    @app.get("/api/v1/jobs/{job_id}/review", tags=["ML"], responses={404: result_errors[404]})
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
    def pending_case_events(job_id: str, request: Request) -> list[dict[str, str]]:
        return request.app.state.store.pending_case_events(job_id)

    @app.put("/api/v1/jobs/{job_id}/case-events/{case_id}/published", tags=["AMQP bridge"],
             responses={404: {"description": "Case event not found"}})
    def mark_case_published(job_id: str, case_id: str, request: Request) -> dict[str, str | bool]:
        if not request.app.state.store.mark_case_published(job_id, case_id):
            raise HTTPException(status_code=404, detail="Case event not found")
        return {"case_id": case_id, "published": True}

    @app.get("/api/v1/analytics/dashboard", tags=["Analytics"])
    def dashboard(request: Request, date_from: date, date_to: date,
                  topic_id: str | None = Query(None, min_length=1)) -> Analytics:
        return request.app.state.store.analytics(date_from, date_to, topic_id)

    @app.get("/api/v1/routing/topics", tags=["Routing"])
    def routes(request: Request) -> list[TopicRoute]:
        return request.app.state.store.list_routes()

    @app.put("/api/v1/routing/topics/{topic_id}", tags=["Routing"])
    def configure_route(request: Request, topic_id: str, settings: RouteSettings) -> TopicRoute:
        return request.app.state.store.set_route(topic_id, settings)

    @app.put("/api/v1/routing/directions/{direction}/owner", tags=["Routing"])
    def configure_owner(request: Request, direction: Direction, settings: OwnerSettings) -> OwnerSettings:
        request.app.state.store.set_owner(direction, settings.owner_id)
        return settings

    @app.get("/api/v1/cases", tags=["Cases"])
    def cases(request: Request, direction: Direction | None = None, review_id: str | None = None,
              limit: int = Query(100, ge=1, le=500), after: str = "") -> list[FeedbackCase]:
        return request.app.state.store.list_cases(direction, review_id, limit, after)

    @app.get("/api/v1/cases/{case_id}", tags=["Cases"])
    def case_detail(request: Request, case_id: str) -> CaseDetail:
        case = request.app.state.store.get_case(case_id)
        if case is None:
            raise HTTPException(status_code=404, detail="Case not found")
        return case

    @app.get("/api/v1/analytics/unrouted-negatives", tags=["Analytics"])
    def unrouted(request: Request, date_from: date, date_to: date, topic_id: str | None = None,
                 limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)) -> list[UnroutedNegative]:
        return request.app.state.store.unrouted(date_from, date_to, topic_id, limit, offset)

    return app


app = create_app()
