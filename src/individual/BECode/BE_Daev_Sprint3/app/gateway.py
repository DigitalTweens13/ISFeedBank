"""Small password gate for an isolated teaching demo, behind an HTTPS proxy."""
import asyncio
import os
import re
import secrets
from contextlib import asynccontextmanager
from app.assets import WEB_DIST
from urllib.parse import parse_qs

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

COOKIE = '__Host-isfeed-demo'
PUBLIC = {
    'GET': re.compile(r'/panel/(?:index\.html|app\.(?:js|css)|logo\.svg|quotes\.svg|example\.json|mobile/(?:index\.html|app\.(?:js|css))?)?'
                      r'|/api/v1/(?:panel/snapshot|(?:panel/evidence|review-batches)/[a-f0-9-]{36}|routing/topics|cases(?:/[a-f0-9-]{36})?|jobs/[a-f0-9-]{36}/(?:fragments|assignments))'),
    'POST': re.compile(r'/api/v1/(?:demo/session|feedback/batches|labeling-tasks)'),
    'DELETE': re.compile(r'/api/v1/demo/session'),
    'PATCH': re.compile(r'/api/v1/cases/[a-f0-9-]{36}/status'),
    'PUT': re.compile(r'/api/v1/routing/topics/[0-9]+'),
}
PAGE = """<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ISFeedBank · Вход</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f7fc;color:#122445;font:16px/1.5 system-ui;min-height:100svh;display:grid;place-items:center}
main{width:min(420px,92vw);padding:36px;background:white;border-radius:26px}img{width:36px;vertical-align:middle}
b{font-size:20px;letter-spacing:-.7px}h1{font-size:29px;letter-spacing:-1px;margin:32px 0 6px}
p{margin:0 0 22px;color:#516581}input,button{font:inherit;width:100%;padding:12px;border-radius:13px;border:1px solid #b5c5df}
input{margin:6px 0 16px}button{background:#2154d5;color:white;font-weight:600;cursor:pointer;border:none}
[role=alert]{color:#a93540;margin-top:8px;font-size:14px}
</style><main><b><img alt="" src="/panel/logo.svg"> ISFeedBank</b><h1>Доступ к демонстрации</h1>
<p>Учебная версия. Используйте только тестовые данные.</p>
<form method="post" action="/enter"><label>Пароль для входа<input required type="password" name="password" autocomplete="current-password"></label>
<button>Открыть стенд</button></form>MESSAGE</main></html>"""


def gateway(password, origin, transport=None):
    if len(password)<20 or not origin.startswith('https://') or '/' in origin[8:]:
        raise ValueError('Укажите HTTPS-адрес и случайный пароль длиной от 20 символов')
    login_page = PAGE
    if os.getenv("TEAM_ACCESS") == "1":
        login_page = PAGE.replace("Доступ к демонстрации", "Вход в ISFeedBank").replace(
            "Учебная версия. Используйте только тестовые данные.", "Закрытый доступ для участников проекта.")
    session = secrets.token_urlsafe(32)
    slots = asyncio.Semaphore(12)

    @asynccontextmanager
    async def lifespan(app):
        async with httpx.AsyncClient(base_url='http://api:4180', transport=transport,
                                     trust_env=False, timeout=45) as client:
            app.state.backend = client
            yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware('http')
    async def protect(req, call_next):
        response = await call_next(req)
        response.headers.update({'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff',
                                 'Referrer-Policy':'same-origin','X-Frame-Options':'DENY',
                                 'Content-Security-Policy':"default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"})
        return response

    @app.api_route('/{path:path}',methods=['GET','POST','DELETE','PATCH','PUT'])
    async def request(path: str, req: Request):
        method=req.method
        url='/'+path
        if method!='GET' and req.headers.get('origin')!=origin:
            return Response(status_code=403)
        if url=='/panel/logo.svg' and method=='GET':
            return Response((WEB_DIST / 'logo.svg').read_bytes(),media_type='image/svg+xml')
        login = url=='/enter' and method=='POST'
        if not login and not secrets.compare_digest(req.cookies.get(COOKIE,'').encode(),session.encode()):
            if method=='GET' and url in ('/','/panel/','/panel/mobile/'):
                return HTMLResponse(login_page.replace('MESSAGE',''))
            return Response(status_code=401)
        limit = 1024 if login else 128 * 1024
        if method == 'POST' and url == '/api/v1/feedback/batches':
            limit = 8 * 1024 * 1024
        body=bytearray()
        async for part in req.stream():
            if len(body)+len(part) > limit:
                return Response(status_code=413)
            body.extend(part)
        if login:
            supplied=parse_qs(body.decode(errors='replace')).get('password',[''])[0]
            if not secrets.compare_digest(supplied.encode(), password.encode()):
                await asyncio.sleep(0.5)
                return HTMLResponse(login_page.replace('MESSAGE','<p role="alert">Проверьте пароль</p>'),status_code=403)
            res=RedirectResponse('/panel/',303)
            res.set_cookie(COOKIE,session,secure=True,httponly=True,samesite='lax',max_age=28800,path='/')
            return res
        if url=='/' and method=='GET':
            return RedirectResponse('/panel/',303)
        if not PUBLIC[method].fullmatch(url):
            return Response(status_code=404)
        if body and req.headers.get('content-type','').split(';')[0]!='application/json':
            return Response(status_code=415)
        headers={k:req.headers[k] for k in ('authorization','content-type') if k in req.headers}
        async with slots:
            try:
                r=await app.state.backend.request(method,url,params=req.query_params,content=bytes(body),headers=headers)
            except httpx.HTTPError:
                return Response(status_code=503)
        return Response(r.content,status_code=r.status_code,media_type=r.headers.get('content-type'))

    return app


if __name__=='__main__':
    import uvicorn
    uvicorn.run(gateway(os.environ['DEMO_PASSWORD'],os.environ['DEMO_ORIGIN']),
                host='0.0.0.0',port=8080,access_log=False)
