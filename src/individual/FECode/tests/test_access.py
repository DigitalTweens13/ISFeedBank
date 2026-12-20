"""Access checks use the same local JWT issuer and store as the panel."""
import pytest
from services.backend.tests.test_api import complete, session_headers
from test_workflow import desk

CASES = '/api/v1/cases'
SESSION = '/api/v1/demo/session'
TOPICS = '/api/v1/routing/topics'


def test_session_required_and_logout_is_per_client(desk):
    _, client, path, _, _ = desk
    other = session_headers(client, 'head_of_direction', 'cards')
    assert client.delete(SESSION).status_code == 204
    assert client.get(path).status_code == 401
    assert client.get(path, headers=other).status_code == 200
    del client.headers['Authorization']
    for endpoint in (path, CASES, TOPICS, '/api/v1/panel/snapshot'):
        assert client.get(endpoint).status_code == 401


@pytest.mark.parametrize('role', ['head_of_direction', 'product_owner'])
def test_scope_applies_to_default_list_detail_and_filters(desk, role):
    _, client, path, _, _ = desk
    _, result = complete(client, [('105','Отказали в ипотеке')])
    foreign = result['routing'][0]['case_id']
    client.headers.update(session_headers(client, role, 'cards'))
    assert [row['direction'] for row in client.get(CASES).json()] == ['cards']
    assert client.get(CASES, params={'direction':'mortgage'}).status_code == 403
    assert client.get(CASES + '/' + foreign).status_code == 404
    assert client.get(path).status_code == 200
    assert client.get('/api/v1/panel/snapshot').status_code == 403
    assert all(t['direction']=='cards' for t in client.get(TOPICS).json())


@pytest.mark.parametrize('role', ['head_of_direction', 'cx_analyst', 'admin'])
def test_only_owner_can_transition(desk, role):
    _, client, path, cmd, _ = desk
    headers = session_headers(client, role, 'cards' if role == 'head_of_direction' else None)
    assert client.patch(path+'/status', headers=headers, json=cmd).status_code == 403
    assert client.get(path).json()['version'] == 2
    if role != 'head_of_direction':
        assert client.get(path, headers=headers).status_code == 403


def test_previous_assignments_and_permissions_after_directory_change(desk):
    _, client, path, cmd, _ = desk
    url = '/api/v1/routing/directions/cards/owner'
    assert client.put(url, json={'owner_id':'replacement'}).status_code == 403
    assert client.put(TOPICS+'/102', json={'direction':'cards','auto_create_case':False}).status_code == 403
    admin = session_headers(client, 'admin')
    assert client.put(url, headers=admin, json={'owner_id':'replacement'}).status_code == 200
    current = session_headers(client, 'product_owner', 'cards')
    assert client.patch(path+'/status', headers=current, json=cmd).status_code == 403
    assert client.post(SESSION, json=dict(role='product_owner', direction='cards',owner='absent')).status_code == 403
    former = session_headers(client, 'product_owner', 'cards',cmd['owner'])
    assert client.patch(path+'/status', headers=former, json=cmd).status_code == 200


def test_allowed_direction_survives_disabling_route(desk):
    _, client, _, _, _ = desk
    client.headers.update(session_headers(client, 'admin'))
    route = client.put(TOPICS+'/102', json={'direction':None,'auto_create_case':False}).json()
    assert route['allowed_direction']=='cards' and route['direction'] is None
    assert client.put(TOPICS+'/102',json=dict(expected=route,direction='cards',
        owner_id='new-owner', auto_create_case=True, reaction_hours=3)).status_code == 200
