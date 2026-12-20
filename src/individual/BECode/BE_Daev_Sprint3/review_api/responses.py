"""OpenAPI metadata for the JSON responses emitted by the API and FastAPI."""
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict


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
