"""OpenAPI metadata for the JSON responses emitted by the API and FastAPI."""
from http import HTTPStatus

from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict

from .contracts import Evidence


class ErrorDetail(BaseModel):
    detail: str


class Issue(BaseModel):
    model_config = ConfigDict(extra="forbid")
    loc: list[str | int]
    msg: str
    type: str


class InvalidRequest(BaseModel):
    detail: str | list[Issue]


def errors(*codes):
    responses = {code: {"model": InvalidRequest if code == 422 else ErrorDetail}
                 for code in codes}
    if 401 in responses:
        responses[401]["headers"] = {
            "WWW-Authenticate": {"schema": {"type": "string", "const": "Bearer"}}
        }
    return responses


class ContractRoute(APIRoute):
    """Describe the two intake modes and validate the panel evidence response."""

    def __init__(self, path, endpoint, **options):
        if path in ("/api/v1/reviews", "/api/v1/labeling-tasks"):
            codes = [422]
            if path.endswith("/labeling-tasks"):
                codes.append(409)
            if options.get("dependencies"):
                codes.extend((401, 403))
            options["responses"] = errors(*codes)
        elif path == "/api/v1/panel/evidence/{job_id}":
            options.update(response_model=Evidence, tags=["feedback"],
                           responses=errors(401, 403, 404, 409, 422))
        super().__init__(path, endpoint, **options)


def document_batch_errors(router):
    """The batch router is already built. Reference the panel's shared error schemas."""
    for route in router.routes:
        codes = (401, 403, 404, 422) if "GET" in route.methods else (401, 403, 422)
        for code, spec in errors(*codes).items():
            model = spec.pop("model")
            schema = {"$ref": f"#/components/schemas/{model.__name__}"}
            route.responses[code] = {
                **spec, "description": HTTPStatus(code).phrase,
                "content": {"application/json": {"schema": schema}},
            }


async def invalid_request(request, exc):
    """Preserve row numbers without echoing raw review text, values or unknown keys."""
    issues = []
    for error in exc.errors():
        kind = error["type"]
        location = list(error["loc"])
        if kind == "extra_forbidden" and location:
            location[-1] = "*"
        message = {
            "missing": "Обязательное поле отсутствует",
            "extra_forbidden": "Неизвестное поле",
            "json_invalid": "Ошибка синтаксиса JSON",
        }.get(kind, "Проверьте значение поля")
        issues.append({"type": kind, "loc": location, "msg": message})
    return JSONResponse(status_code=422, content={"detail": issues})
