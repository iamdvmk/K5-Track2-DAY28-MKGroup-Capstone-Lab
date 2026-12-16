"""Official MCP client against built containers + real Postgres/Qdrant."""
import asyncio
import json
import os
import subprocess
import time
from uuid import uuid4

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from day28_common.auth import issue
from backend import Backend, ToolFailure
from server import TOOLS

pytestmark = pytest.mark.skipif(not os.getenv('CP4_TEST_NETWORK'), reason='Requires disposable CP4 containers')


def unpack(result):
    # MCP allows JSON in TextContent when no outputSchema is advertised.
    return result.structuredContent or json.loads(next(c.text for c in result.content if c.type == 'text'))


@pytest.fixture
def service():
    containers = []
    def start(kind):
        name = 'day28-cp4-mcp-' + uuid4().hex[:10]
        args = ['docker', 'run', '-d', '--name', name, '--network', os.environ['CP4_TEST_NETWORK'],
                '--memory', '384m', '--read-only', '--tmpfs', '/tmp:size=32m,noexec,nosuid',
                '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges:true', '-p', '127.0.0.1::8000']
        env = {'MCP_KIND': kind, 'JWT_SECRET': os.environ['JWT_SECRET'],
               'APP_DB_PASSWORD': 'cp4-test-only', 'PGHOST': os.environ['CP4_TEST_PG_NAME'],
               'QDRANT_URL': 'http://' + os.environ['CP4_TEST_QDRANT_NAME'] + ':6333',
               'QDRANT_API_KEY': 'cp4-test-qdrant-only', 'A2A_TOKEN': os.environ['A2A_TOKEN']}
        for key, value in env.items():
            args.extend(['-e', key + '=' + value])
        args.append(os.getenv('CP4_TOOLS_IMAGE', 'day28-tools:cp4-test'))
        if kind == 'research':
            args.extend(['uvicorn', 'research:app', '--host', '0.0.0.0', '--port', '8000', '--no-access-log'])
        subprocess.run(args, capture_output=True, text=True, check=True)
        containers.append(name)
        info = json.loads(subprocess.check_output(['docker', 'inspect', name]))[0]
        port = info['NetworkSettings']['Ports']['8000/tcp'][0]['HostPort']
        url = 'http://127.0.0.1:' + port
        for _ in range(60):
            try:
                if httpx.get(url + '/health', timeout=1).status_code == 200:
                    return url
            except httpx.HTTPError:
                pass
            time.sleep(.3)
        raise RuntimeError('MCP service did not start')
    yield start
    for name in containers:
        subprocess.run(['docker', 'rm', '-f', '-v', name], capture_output=True, check=True)


@pytest.mark.parametrize('kind', ['data', 'knowledge', 'actions'])
def test_sdk_over_real_http(service, kind):
    url = service(kind)
    async def exercise():
        headers = {'Authorization': 'Bearer ' + issue('cp4-live', 'analyst')}
        async with streamablehttp_client(url + '/mcp', headers=headers) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                assert {t.name for t in (await session.list_tools()).tools} == TOOLS[kind]
                if kind == 'data':
                    result = await session.call_tool('read_crm', {'account_id': 'C-1001'})
                    assert not result.isError
                    assert unpack(result)['rows'][0]['credit_vnd'] == 100000000
                elif kind == 'actions':
                    args = {'account_id': 'C-1001', 'requested_vnd': 120000000,
                            'reason': 'live HTTP test', 'idempotency_key': 'live-http-key'}
                    first = await session.call_tool('create_credit_request', args)
                    again = await session.call_tool('create_credit_request', args)
                    assert not first.isError and not again.isError
                    assert unpack(first)['created'] is True
                    assert unpack(again)['idempotent_replay'] is True
                    assert unpack(first)['request_id'] == unpack(again)['request_id']
                else:
                    result = await session.call_tool('get_document', {'doc_id': 'DOC-CREDIT-01'})
                    assert not result.isError
                    assert unpack(result)['content'] == 'đầu cuối'
        if kind in ('data', 'actions'):
            tool = 'read_erp' if kind == 'data' else 'create_credit_request'
            async with httpx.AsyncClient() as client:
                denied = await client.post(url + '/mcp', headers={
                    'Authorization': 'Bearer ' + issue('cp4-viewer', 'viewer'),
                    'Accept': 'application/json, text/event-stream'}, json={
                    'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                    'params': {'name': tool, 'arguments': {}}})
            assert denied.status_code == 403
    asyncio.run(exercise())


def test_research_container_card_auth_and_failed_dependency(service):
    url = service('research')
    assert httpx.get(url + '/.well-known/agent-card.json').json()['protocolVersion'] == '0.3.0'
    assert httpx.post(url + '/', json={}).status_code == 401
    response = httpx.post(url + '/', headers={'Authorization': 'Bearer ' + os.environ['A2A_TOKEN']}, json={
        'jsonrpc': '2.0', 'id': 1, 'method': 'message/send', 'params': {'message': {
        'role': 'user', 'messageId': 'm1', 'parts': [{'kind': 'text', 'text': 'policy'}]}}})
    # No model/knowledge service is configured in this fixture: fail honestly.
    assert response.json()['result']['status']['state'] == 'failed'


def test_qdrant_role_filter_on_server(monkeypatch):
    monkeypatch.setenv('QDRANT_URL', os.environ['CP4_TEST_QDRANT_URL'])
    monkeypatch.setenv('QDRANT_API_KEY', 'cp4-test-qdrant-only')
    async def exercise():
        backend = Backend()
        for role in ('viewer', 'research'):
            with pytest.raises(ToolFailure):
                await backend.get_document('DOC-CREDIT-05', role)
        assert (await backend.get_document('DOC-CREDIT-05', 'analyst'))['content'] == 'chỉ analyst'
        with pytest.raises(ToolFailure):
            await backend.get_document('DOC-PRIVACY-05', 'analyst')
        assert (await backend.get_document('DOC-PRIVACY-05', 'admin'))['content'] == 'chỉ admin'
    asyncio.run(exercise())
