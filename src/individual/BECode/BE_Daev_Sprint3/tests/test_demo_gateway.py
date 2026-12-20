import secrets
import httpx
from fastapi.testclient import TestClient
from app.gateway import gateway

def test_demo_access():
    origin='https://demo.example.test'
    password=secrets.token_urlsafe(24)
    calls=[]
    def endpoint(request):
        calls.append(request)
        return httpx.Response(200,json={'ok': True})
    with TestClient(gateway(password, origin,httpx.MockTransport(endpoint)),base_url=origin) as c:
        assert 'Доступ к демонстрации' in c.get('/panel/').text
        assert c.get('/api/v1/panel/snapshot').status_code==401
        assert c.post('/enter',data={'password':password}).status_code==403
        c.headers.update({'Origin':origin})
        assert c.post('/enter',data={'password':'wrong'}).status_code==403
        assert not calls
        response=c.post('/enter',data={'password':password},follow_redirects=False)
        assert response.status_code==303
        assert 'httponly' in response.headers['set-cookie'].lower()
        assert 'secure' in response.headers['set-cookie'].lower()
        assert c.get('/panel/mobile/app.css').is_success
        assert c.get('/panel/quotes.svg').is_success
        assert c.get('/api/v1/panel/snapshot',headers={'authorization':'Bearer test'}).is_success
        assert calls[-1].headers['Authorization']=='Bearer test'
        assert 'cookie' not in calls[-1].headers
        assert c.post('/api/v1/demo/session',json={'role':'cx_analyst'}).is_success
        assert c.post('/api/v1/demo/session',json={},headers={'origin':'https://elsewhere.test'}).status_code==403
        assert c.get('/docs').status_code==404
        assert c.get('/api/v1/jobs').status_code==404
        assert c.put('/api/v1/jobs/'+('a'*36)+'/failure',json={}).status_code==404
        assert c.post('/api/v1/labeling-tasks',content=b'x'*140000).status_code==413
        assert len(calls)==4
