"""User JWT goes to MCP gateway; provider key never enters this service."""
import json
import os
from uuid import uuid4

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


class DependencyError(Exception):
    pass


def unpack(result):
    if result.isError:
        raise DependencyError('Công cụ không hoàn tất; chưa xác nhận thao tác thành công.')
    return result.structuredContent or json.loads(next(c.text for c in result.content if c.type == 'text'))


class Transport:
    def __init__(self, token):
        self.token = token

    def headers(self):
        return {'x-litellm-api-key': 'Bearer ' + os.environ['AGENT_LLM_KEY'],
            **{'x-mcp-mcp_' + kind + '-authorization': 'Bearer ' + self.token for kind in ('data', 'knowledge', 'actions')}}

    async def mcp(self, name=None, args=None):
        async with streamablehttp_client(os.environ['LITELLM_MCP_URL'].rstrip('/')+'/', headers=self.headers()) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                if name is None:
                    return (await session.list_tools()).tools
                return unpack(await session.call_tool(name, args or {}))

    async def sandbox(self, path, body=None):
        async with httpx.AsyncClient(base_url=os.environ['SANDBOX_URL'], timeout=45) as http:
            response = await http.request('POST' if body else 'GET', path, json=body,
                headers={'Authorization': 'Bearer ' + os.environ['SANDBOX_TOKEN']})
            response.raise_for_status()
            return response.json()

    async def research(self, question):
        async with httpx.AsyncClient(base_url=os.environ['RESEARCH_AGENT_URL'], timeout=110) as http:
            response = await http.post('/', headers={'Authorization': 'Bearer ' + os.environ['A2A_TOKEN']}, json={
                'jsonrpc': '2.0', 'id': uuid4().hex, 'method': 'message/send', 'params': {'message': {
                'role': 'user', 'messageId': uuid4().hex, 'parts': [{'kind': 'text', 'text': question}]}}})
            response.raise_for_status()
            task = response.json().get('result')
            if not task or task['status']['state'] != 'completed':
                raise DependencyError('Research-agent chưa hoàn tất tác vụ.')
            return task
