"""Exercise outbound requests and data-source boundaries, no LLM spending."""
import asyncio
import json
import os
from pathlib import Path

import httpx
import pytest
from backend import Backend, ToolFailure

ROOT = Path(__file__).resolve().parents[2]


def test_knowledge_embedding_role_filter_pagination_and_chunk_order(monkeypatch):
    monkeypatch.setenv('LITELLM_BASE_URL', 'http://llm')
    monkeypatch.setenv('MCP_LLM_KEY', 'test-embed-key')
    monkeypatch.setenv('QDRANT_URL', 'http://qdrant')
    monkeypatch.setenv('QDRANT_API_KEY', 'test-qdrant-key')
    monkeypatch.setenv('TOKENIZER_PATH', str(ROOT / 'models/paraphrase-multilingual-MiniLM-L12-v2/tokenizer.json'))
    if not Path(os.environ['TOKENIZER_PATH']).exists():
        pytest.skip('Run make models for the offline tokenizer')
    requests = []

    def handle(request):
        body = json.loads(request.content)
        requests.append((request.url.path, body))
        if request.url.host == 'llm':
            assert request.headers['authorization'] == 'Bearer test-embed-key'
            assert body['model'] == 'embed'
            return httpx.Response(200, json={'data': [{'embedding': [0.0]*384}]})
        assert request.headers['api-key'] == 'test-qdrant-key'
        assert body['filter']['must'][0] == {'key': 'min_role', 'match': {'any': ['viewer']}}
        payload = {'doc_id': 'DOC-CREDIT-01', 'title': 'Policy', 'category': 'credit', 'min_role': 'viewer'}
        if request.url.path.endswith('/query'):
            assert {'key': 'category', 'match': {'value': 'credit'}} in body['filter']['must']
            points = [{'payload': payload, 'score': 0.9}, {'payload': payload, 'score': 0.8}]
            return httpx.Response(200, json={'result': {'points': points}})
        assert {'key': 'doc_id', 'match': {'value': 'DOC-CREDIT-01'}} in body['filter']['must']
        if 'offset' not in body:
            return httpx.Response(200, json={'result': {'points': [{'payload': payload | {'content': 'sau', 'chunk_index': 1}}], 'next_page_offset': 'next'}})
        return httpx.Response(200, json={'result': {'points': [{'payload': payload | {'content': 'trước', 'chunk_index': 0}}], 'next_page_offset': None}})

    backend = Backend(httpx.MockTransport(handle))
    data = asyncio.run(backend.search_documents('Điều kiện tín dụng', 3, 'credit', 'research'))
    assert len(data['documents']) == 1
    assert data['documents'][0]['content'] == 'trước sau'
    assert len(requests) == 4


def test_gold_and_lineage_use_authenticated_pipeline(monkeypatch):
    monkeypatch.setenv('PIPELINE_URL', 'http://pipeline')
    monkeypatch.setenv('PIPELINE_TOKEN', 'test-token')
    def handle(request):
        assert request.headers['authorization'] == 'Bearer test-token'
        if request.url.path.startswith('/facts/'):
            return httpx.Response(200, json={'account_id': 'C-1001', 'gold_version': 8})
        assert request.url.path == '/lineage/events' and request.url.params['limit'] == '5'
        return httpx.Response(200, json={'events': [{'eventType': 'COMPLETE'}]})
    backend = Backend(httpx.MockTransport(handle))
    assert asyncio.run(backend.query_gold(account_id='C-1001'))['gold_version'] == 8
    assert asyncio.run(backend.get_lineage())['events']


def test_empty_or_forbidden_document_not_found(monkeypatch):
    monkeypatch.setenv('QDRANT_URL', 'http://qdrant')
    monkeypatch.setenv('QDRANT_API_KEY', 'test-qdrant-key')
    def handle(request):
        body = json.loads(request.content)
        assert body['filter']['must'][0]['match']['any'] == ['viewer', 'analyst']
        return httpx.Response(200, json={'result': {'points': [], 'next_page_offset': None}})
    with pytest.raises(ToolFailure):
        asyncio.run(Backend(httpx.MockTransport(handle)).get_document('DOC-PRIVACY-05', 'analyst'))


def test_search_prefers_exact_title_without_hardcoded_policy(monkeypatch):
    monkeypatch.setenv('LITELLM_BASE_URL', 'http://llm')
    monkeypatch.setenv('MCP_LLM_KEY', 'test-key')
    monkeypatch.setenv('QDRANT_URL', 'http://qdrant')
    monkeypatch.setenv('QDRANT_API_KEY', 'test-key')
    monkeypatch.setenv('TOKENIZER_PATH', str(ROOT / 'models/paraphrase-multilingual-MiniLM-L12-v2/tokenizer.json'))
    def handle(request):
        if request.url.host == 'llm':
            return httpx.Response(200, json={'data': [{'embedding': [0.0]*384}]})
        return httpx.Response(200, json={'result': {'points': [
            {'score': 0.99, 'payload': {'doc_id': 'DOC-TEST-01', 'title': 'Chủ đề khác'}},
            {'score': 0.80, 'payload': {'doc_id': 'DOC-TEST-02', 'title': 'QUY TRÌNH NHẬN HÀNG'}},
        ]}})
    backend = Backend(httpx.MockTransport(handle))
    async def document(doc_id, role):
        return {'doc_id': doc_id, 'content': 'fixture'}
    backend.document = document
    result = asyncio.run(backend.search_documents('Quy trình nhận hàng?', top_k=1))
    assert result['documents'][0]['doc_id'] == 'DOC-TEST-02'
