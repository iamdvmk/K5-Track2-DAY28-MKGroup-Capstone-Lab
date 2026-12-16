"""Exercise real MCP HTTP protocol, auth, schema and A2A task transitions."""
import json
import os

import pytest
import jwt
from starlette.testclient import TestClient
from day28_common.auth import issue
from server import create_app, TOOLS
from research import create_app as research_app
from a2a.types import AgentCard, Task


class Backend:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        async def run(**args):
            self.calls.append((name, args))
            return {'ok': True, 'gold_version': 7}
        return run


def rpc(client, method, params=None, role='analyst', ident=1):
    return client.post('/mcp', headers={'Authorization': 'Bearer ' + issue('test', role),
        'Accept': 'application/json, text/event-stream', 'MCP-Protocol-Version': '2025-11-25'},
        json={'jsonrpc': '2.0', 'id': ident, 'method': method, 'params': params or {}})


@pytest.mark.parametrize('kind', ['data', 'knowledge', 'actions'])
def test_real_mcp_initialize_and_list(kind):
    with TestClient(create_app(kind, Backend())) as client:
        assert client.get('/health').json() == {'status': 'ok'}
        assert client.post('/mcp').status_code == 401
        r = rpc(client, 'initialize', {'protocolVersion': '2025-11-25',
            'capabilities': {}, 'clientInfo': {'name': 'cp4-test', 'version': '1'}})
        assert r.status_code == 200, r.text
        assert 'serverInfo' in r.json()['result']
        tools = rpc(client, 'tools/list').json()['result']['tools']
        assert {t['name'] for t in tools} == TOOLS[kind]
        assert all(t.get('description') for t in tools)
        assert 'day28_' in client.get('/metrics').text


@pytest.mark.parametrize('kind,tool,args', [
    ('data', 'read_erp', {}),
    ('actions', 'create_credit_request', {'account_id': 'C-1001', 'requested_vnd': 1000000,
        'reason': 'review', 'idempotency_key': 'test-key-001'}),
])
def test_viewer_denied_before_backend(kind, tool, args):
    backend = Backend()
    with TestClient(create_app(kind, backend)) as client:
        assert rpc(client, 'tools/call', {'name': tool, 'arguments': args}, role='viewer').status_code == 403
        assert not backend.calls
        assert 'denied' in client.get('/metrics').text


def test_request_identity_not_tool_argument():
    backend = Backend()
    with TestClient(create_app('knowledge', backend)) as client:
        r = rpc(client, 'tools/call', {'name': 'get_document', 'arguments': {'doc_id': 'DOC-CREDIT-01'}}, role='research')
        assert not r.json()['result'].get('isError'), r.text
        assert backend.calls[0][1]['role'] == 'research'


@pytest.mark.parametrize('amount', [0, -1, 5000000001, 1.5, True, '100'])
def test_action_amount_validation(amount):
    backend = Backend()
    with TestClient(create_app('actions', backend)) as client:
        r = rpc(client, 'tools/call', {'name': 'create_credit_request', 'arguments': {
            'account_id': 'C-1001', 'requested_vnd': amount, 'reason': 'review', 'idempotency_key': 'test-key-001'}})
        assert r.json()['result']['isError']
        assert not backend.calls


def test_data_call_context_and_research_denied():
    backend = Backend()
    with TestClient(create_app('data', backend)) as client:
        args = {'name': 'read_crm', 'arguments': {'account_id': 'C-1001'}}
        r = rpc(client, 'tools/call', args, role='viewer')
        assert not r.json()['result'].get('isError'), r.text
        assert backend.calls[0][1]['account_id'] == 'C-1001'
        assert rpc(client, 'tools/call', args, role='research').status_code == 403


@pytest.mark.parametrize('change', ['expired', 'issuer', 'signature', 'unsigned'])
def test_reject_invalid_jwt(change):
    token = issue('test', 'analyst')
    claims = jwt.decode(token, options={'verify_signature': False})
    secret = os.environ['JWT_SECRET']
    if change == 'expired':
        claims['exp'] = 1
    if change == 'issuer':
        claims['iss'] = 'another-service'
    if change == 'signature':
        secret = 'wrong-secret-long-enough-for-hs256'
    token = jwt.encode(claims, None if change == 'unsigned' else secret,
                       algorithm='none' if change == 'unsigned' else 'HS256')
    with TestClient(create_app('data', Backend())) as client:
        r = client.post('/mcp', headers={'Authorization': 'Bearer ' + token}, json={})
        assert r.status_code == 401


@pytest.mark.parametrize('replacement', [{'account_id': "C-1001' OR 1=1"},
    {'idempotency_key': 'short'}, {'idempotency_key': 'contains space'}, {'reason': '   '}])
def test_action_string_validation(replacement):
    backend = Backend()
    args = {'account_id': 'C-1001', 'requested_vnd': 1000000, 'reason': 'review', 'idempotency_key': 'test-key-001'}
    with TestClient(create_app('actions', backend)) as client:
        r = rpc(client, 'tools/call', {'name': 'create_credit_request', 'arguments': args | replacement})
        assert r.json()['result']['isError']
        assert not backend.calls


class Worker:
    async def answer(self, question):
        if question == 'fail':
            raise RuntimeError('secret should not be returned')
        return 'Trần sme 400 triệu [DOC-CREDIT-02]', [{'doc_id': 'DOC-CREDIT-02'}]


def a2a(client, method, params):
    return client.post('/', headers={'Authorization': 'Bearer ' + os.environ['A2A_TOKEN']},
                       json={'jsonrpc': '2.0', 'id': 'test', 'method': method, 'params': params})


@pytest.mark.parametrize('question,state', [('policy', 'completed'), ('fail', 'failed')])
def test_a2a_card_auth_and_task(question, state):
    with TestClient(research_app(Worker())) as client:
        card = client.get('/.well-known/agent-card.json').json()
        AgentCard.model_validate(card)
        assert card['skills'] and card['protocolVersion'] == '0.3.0'
        assert client.post('/', json={}).status_code == 401
        r = a2a(client, 'message/send', {'message': {'role': 'user', 'messageId': 'm1',
            'parts': [{'kind': 'text', 'text': question}]}})
        task = r.json()['result']
        Task.model_validate(task)
        assert task['status']['state'] == state
        assert 'secret' not in r.text
        assert a2a(client, 'tasks/get', {'id': task['id']}).json()['result']['id'] == task['id']
        if state == 'completed':
            assert {a['name'] for a in task['artifacts']} == {'answer', 'sources'}


def test_a2a_nonblocking_and_invalid_method():
    import asyncio
    class Slow:
        async def answer(self, question):
            await asyncio.sleep(10)
    with TestClient(research_app(Slow())) as client:
        assert a2a(client, 'bad', {}).json()['error']['code'] == -32601
        task = a2a(client, 'message/send', {'configuration': {'blocking': False},
            'message': {'role': 'user', 'messageId': 'm1', 'parts': [{'kind': 'text', 'text': 'policy'}]}}).json()['result']
        assert task['status']['state'] == 'working'
        assert a2a(client, 'tasks/cancel', {'id': task['id']}).json()['result']['status']['state'] == 'canceled'


def test_a2a_cancel_also_finishes_blocking_send(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    import httpx
    import research
    monkeypatch.setattr(research, 'uuid4', lambda: SimpleNamespace(hex='known-task'))
    async def exercise():
        started = asyncio.Event()
        class Slow:
            async def answer(self, question):
                started.set()
                await asyncio.sleep(30)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=research_app(Slow())), base_url='http://test') as client:
            headers = {'Authorization': 'Bearer ' + os.environ['A2A_TOKEN']}
            pending = asyncio.create_task(client.post('/', headers=headers, json={
                'jsonrpc': '2.0', 'id': 1, 'method': 'message/send', 'params': {'message': {
                'role': 'user', 'messageId': 'm1', 'parts': [{'kind': 'text', 'text': 'policy'}]}}}))
            await asyncio.wait_for(started.wait(), timeout=3)
            canceled = await client.post('/', headers=headers, json={
                'jsonrpc': '2.0', 'id': 2, 'method': 'tasks/cancel', 'params': {'id': 'known-task'}})
            assert canceled.json()['result']['status']['state'] == 'canceled'
            sent = await asyncio.wait_for(pending, timeout=3)
            assert sent.json()['result']['status']['state'] == 'canceled'
    asyncio.run(exercise())
