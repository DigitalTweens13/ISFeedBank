"""Role selection replaces IAM only for this single-process teaching stand."""
from secrets import token_bytes, token_urlsafe
from threading import Lock
from time import time
from typing import Annotated, Literal

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict

from .contracts import Direction
from .responses import errors

router = APIRouter(prefix="/api/v1/demo", tags=["Local demo"])
bearer = HTTPBearer(auto_error=False, bearerFormat="JWT", description="Локальный JWT демосессии")
AUDIENCE = "isfeedbank-api"
ISSUER = "isfeedbank-local"
LIFETIME = 3600


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    role: Literal["cx_analyst", "product_owner", "head_of_direction", "admin"]
    direction: Direction | None = None
    owner: str | None = None

    def require(self, *roles: str):
        if self.role not in roles:
            raise HTTPException(403, "Недоступно для выбранной роли")


class Grant(BaseModel):
    access_token: str
    token_type: Literal["Bearer"]
    owner: str | None


def unauthorized():
    return HTTPException(401, "Войдите в систему", headers={"WWW-Authenticate": "Bearer"})


class Sessions:
    def __init__(self):
        self.key = token_bytes(32)
        self.lock = Lock()
        self.active: dict[str, int] = {}

    def issue(self, profile: Profile) -> Grant:
        now = int(time())
        sid = token_urlsafe(24)
        claims = dict(iss=ISSUER, aud=AUDIENCE, iat=now, exp=now + LIFETIME, jti=sid,
                      profile=profile.model_dump())
        with self.lock:
            self.active = {k: v for k, v in self.active.items() if v > now}
            self.active[sid] = claims["exp"]
        return Grant(token_type="Bearer", access_token=jwt.encode(claims, self.key, algorithm="HS256"), owner=profile.owner)

    def read(self, token: str, *, revoke=False) -> Profile:
        try:
            claims = jwt.decode(token, self.key, algorithms=["HS256"], issuer=ISSUER,
                                audience=AUDIENCE, options={"require": ["exp", "jti", "iat", "profile"]})
        except jwt.InvalidTokenError:
            raise unauthorized() from None
        with self.lock:
            sid = claims["jti"]
            if sid not in self.active:
                raise unauthorized()
            if revoke:
                del self.active[sid]
        return Profile.model_validate(claims["profile"])


Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


def current_user(request: Request, credentials: Credentials) -> Profile:
    if not credentials:
        raise unauthorized()
    return request.app.state.sessions.read(credentials.credentials)


Actor = Annotated[Profile, Depends(current_user)]


@router.post("/session", responses={
    **errors(403, 422),
    200: {"headers": {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}}},
})
def start(profile: Profile, request: Request, response: Response) -> Grant:
    scoped = profile.role in ("head_of_direction", "product_owner")
    if scoped != bool(profile.direction) or (profile.owner is not None and profile.role != "product_owner"):
        raise HTTPException(422, "Проверьте роль и направление")
    if profile.role == "product_owner":
        # Old assignments remain with their original owner after W08 changes.
        with request.app.state.store.transaction() as db:
            current = db.execute("SELECT owner_id FROM product_direction WHERE direction=?",
                                 (profile.direction,)).fetchone()
            owner = profile.owner if profile.owner is not None else (current[0] if current else None)
            if not owner or not current or (owner != current[0] and not db.execute(
                "SELECT 1 FROM feedback_case WHERE direction=? AND owner_id=? LIMIT 1",
                (profile.direction, owner),
            ).fetchone()):
                raise HTTPException(403, "Владелец недоступен в этом направлении")
        profile = profile.model_copy(update={"owner": owner})
    response.headers["Cache-Control"] = "no-store"
    return request.app.state.sessions.issue(profile)


@router.delete("/session", status_code=204, responses=errors(401))
def end(request: Request, credentials: Credentials):
    if not credentials:
        raise unauthorized()
    request.app.state.sessions.read(credentials.credentials, revoke=True)
