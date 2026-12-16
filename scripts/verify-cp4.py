"""Smoke test deployed CP4. Defaults are read-only; optional writes use an explicit account."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sys
from uuid import uuid4

import httpx
from dotenv import load_dotenv
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from day28_common.auth import issue

ROOT = Path(__file__).resolve().parents[1]
TOOLS = {'data': {'describe_dataset', 'read_crm', 'read_erp', 'query_gold', 'get_lineage'},
         'knowledge': {'search_documents', 'get_document'}, 'actions': {'create_credit_request'}}


def unpack(result):
    if result.isError:
        raise RuntimeError('Tool returned an error; check dependency readiness')
    return result.structuredContent or json.loads(next(c.text for c in result.content if c.type == 'text'))


async def call(url, role, tool, args):
    async with streamablehttp_client(url, headers={'Authorization': 'Bearer ' + issue('cp4-verify', role)}) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return unpack(await session.call_tool(tool, args))


async def verify(args):
    urls = {kind: os.getenv('CP4_' + kind.upper() + '_URL', f'http://127.0.0.1:{port}/mcp')
            for kind, port in [('data', 28112), ('knowledge', 28113), ('actions', 28114)]}
    async with httpx.AsyncClient(timeout=15) as http:
        for kind, url in urls.items():
            base = url.removesuffix('/mcp')
            assert (await http.get(base + '/health')).json()['status'] == 'ok'
            assert (await http.post(url, json={})).status_code == 401
            async with streamablehttp_client(url, headers={'Authorization': 'Bearer ' + issue('cp4-verify', 'analyst')}) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    assert {t.name for t in (await session.list_tools()).tools} == TOOLS[kind]
            print(f'OK {kind}: health, JWT, tools/list')
        for kind, tool in [('data', 'read_erp'), ('actions', 'create_credit_request')]:
            denied = await http.post(urls[kind], headers={
                'Authorization': 'Bearer ' + issue('cp4-viewer', 'viewer'),
                'Accept': 'application/json, text/event-stream'}, json={
                'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': tool, 'arguments': {}}})
            assert denied.status_code == 403
            print('OK viewer denied:', tool)
        await call(urls['data'], 'viewer', 'read_crm', {'limit': 1})
        await call(urls['data'], 'analyst', 'get_lineage', {'limit': 1})
        await call(urls['data'], 'viewer', 'query_gold', {'view': 'region_summary'})
        print('OK CRM, lineage and published Gold')
        docs = await call(urls['knowledge'], 'viewer', 'search_documents',
                          {'query': 'Ai được phê duyệt hạn mức tín dụng?', 'top_k': 5})
        assert docs['documents'] and all(d['min_role'] == 'viewer' for d in docs['documents'])
        assert any(d['doc_id'] == 'DOC-CREDIT-03' for d in docs['documents']), 'Approval policy missing from top results'
        print('OK semantic search via LiteLLM embed, viewer document scope')
        research_url = os.getenv('CP4_RESEARCH_URL', 'http://127.0.0.1:28111')
        card = (await http.get(research_url + '/.well-known/agent-card.json')).json()
        assert card['skills']
        assert (await http.post(research_url + '/', json={})).status_code == 401
        print('OK A2A public card and task authentication')
        if args.write_account:
            payload = {'account_id': args.write_account, 'requested_vnd': 1000000,
                       'reason': 'Synthetic CP4 integration verification', 'idempotency_key': 'cp4-' + uuid4().hex}
            first = await call(urls['actions'], 'analyst', 'create_credit_request', payload)
            again = await call(urls['actions'], 'analyst', 'create_credit_request', payload)
            assert first['created'] and again['idempotent_replay'] and first['request_id'] == again['request_id']
            print('OK idempotent write; one submitted request created:', first['request_id'])
        if args.research:
            response = await http.post(research_url + '/', timeout=110,
                headers={'Authorization': 'Bearer ' + os.environ['A2A_TOKEN']},
                json={'jsonrpc': '2.0', 'id': 'verify', 'method': 'message/send', 'params': {
                    'message': {'role': 'user', 'messageId': uuid4().hex,
                    'parts': [{'kind': 'text', 'text': 'Trần hạn mức theo phân khúc là bao nhiêu?'}]}}})
            response.raise_for_status()
            task = response.json()['result']
            assert task['status']['state'] == 'completed'
            assert {a['name'] for a in task['artifacts']} == {'answer', 'sources'}
            print('OK A2A research completed with answer and sources')
    print('CP4 direct-service smoke passed. Gateway forwarding and backend RBAC require integration checks separately.')


if __name__ == '__main__':
    load_dotenv(ROOT / '.env', override=False)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write-account', help='Explicitly create ONE submitted request for this synthetic account')
    parser.add_argument('--research', action='store_true', help='Run a real LLM research task (may incur model cost)')
    try:
        asyncio.run(verify(parser.parse_args()))
    except Exception as exc:
        # Do not print request/headers/env or provider exception text.
        print('FAIL CP4 verification:', type(exc).__name__, file=sys.stderr)
        raise SystemExit(1)
