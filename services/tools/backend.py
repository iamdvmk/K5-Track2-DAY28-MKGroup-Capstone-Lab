"""CP4 adapters. Parameterized SQL and role-filtered Qdrant requests only."""
import hashlib
import os
import re
import unicodedata

import httpx
import psycopg
from psycopg.rows import dict_row

from day28_common.roles import allowed_min_roles

CATEGORIES = ('credit', 'order', 'data', 'ops', 'privacy', 'agent', 'vendor')


class ToolFailure(ValueError):
    """Safe error text suitable for returning to the caller."""


class Backend:
    def __init__(self, transport=None):
        self.transport = transport

    async def db(self):
        return await psycopg.AsyncConnection.connect(
            host=os.getenv('PGHOST', 'postgres'), port=int(os.getenv('PGPORT', '5432')),
            dbname='capstone', user='agent_app', password=os.environ['APP_DB_PASSWORD'],
            connect_timeout=5, options='-c statement_timeout=10000', row_factory=dict_row)

    async def http(self, base, path, *, headers, method='GET', body=None, params=None):
        async with httpx.AsyncClient(base_url=base, timeout=30, transport=self.transport) as client:
            response = await client.request(method, path, headers=headers, json=body, params=params)
            if response.status_code == 404:
                raise ToolFailure('Không tìm thấy dữ liệu được phép đọc.')
            response.raise_for_status()
            return response.json()

    async def pipeline(self, path, params=None):
        return await self.http(os.environ['PIPELINE_URL'], path, params=params,
                               headers={'Authorization': 'Bearer ' + os.environ['PIPELINE_TOKEN']})

    async def describe_dataset(self, name=None):
        tables = await self.pipeline('/tables')
        sources = [
            {'name': 'crm.accounts', 'description': 'Khách hàng, phân khúc và hạn mức hiện tại'},
            {'name': 'erp.orders', 'description': 'Đơn hàng; chỉ analyst/admin được đọc'},
            {'name': 'erp.credit_requests', 'description': 'Yêu cầu tín dụng; submitted chưa phải phê duyệt'},
        ]
        rows = sources + tables['tables']
        if name:
            rows = [r for r in rows if r['name'] == name]
            if not rows:
                raise ToolFailure('Tên dataset không tồn tại.')
        return {'datasets': rows}

    async def read_crm(self, account_id=None, region=None, segment=None, limit=20):
        clauses, args = [], []
        for col, value in [('id', account_id), ('region', region), ('segment', segment)]:
            if value is not None:
                clauses.append(col + '=%s')
                args.append(value)
        query = 'SELECT * FROM crm.accounts'
        if clauses:
            query += ' WHERE ' + ' AND '.join(clauses)
        async with await self.db() as conn:
            cursor = await conn.execute(query + ' ORDER BY id LIMIT %s', [*args, limit])
            return {'rows': await cursor.fetchall()}

    async def read_erp(self, account_id=None, kind='orders', status=None, limit=20):
        # Table name comes from an explicit allowlist, never user SQL.
        if kind not in ('orders', 'credit_requests'):
            raise ToolFailure('Loại ERP không hợp lệ.')
        allowed = ('draft', 'confirmed', 'paid') if kind == 'orders' else ('submitted', 'approved', 'rejected')
        if status is not None and status not in allowed:
            raise ToolFailure('Trạng thái không hợp lệ cho loại ERP.')
        clauses, args = [], []
        for col, value in [('account_id', account_id), ('status', status)]:
            if value is not None:
                clauses.append(col + '=%s')
                args.append(value)
        query = 'SELECT * FROM erp.' + kind
        if clauses:
            query += ' WHERE ' + ' AND '.join(clauses)
        async with await self.db() as conn:
            cursor = await conn.execute(query + ' ORDER BY id LIMIT %s', [*args, limit])
            return {'rows': await cursor.fetchall()}

    async def query_gold(self, view='account_facts', account_id=None):
        if view == 'region_summary':
            if account_id:
                raise ToolFailure('region_summary không nhận account_id.')
            return await self.pipeline('/gold/region_summary')
        if account_id:
            return await self.pipeline('/facts/' + account_id)
        # The pipeline contract has only a per-account facts endpoint. Enumerate
        # IDs from the published serving snapshot, then read facts via its API.
        before = await self.pipeline('/publication')
        async with await self.db() as conn:
            cur = await conn.execute('SELECT account_id FROM serving.account_features ORDER BY account_id LIMIT 501')
            ids = await cur.fetchall()
        if len(ids) > 500:
            raise ToolFailure('Quá 500 khách hàng; hãy chỉ định account_id.')
        rows = [await self.pipeline('/facts/' + row['account_id']) for row in ids]
        after = await self.pipeline('/publication')
        if before['gold_version'] != after['gold_version'] or any(r['gold_version'] != after['gold_version'] for r in rows):
            raise ToolFailure('Gold thay đổi trong khi đọc; hãy thử lại.')
        return {'gold_version': after['gold_version'], 'rows': rows}

    async def get_lineage(self, limit=5):
        return await self.pipeline('/lineage/events', {'limit': limit})

    async def create_credit_request(self, account_id, requested_vnd, reason, idempotency_key):
        ident = 'R-' + str(int(hashlib.sha256(idempotency_key.encode()).hexdigest(), 16))
        async with await self.db() as conn:
            cursor = await conn.execute('SELECT id FROM crm.accounts WHERE id=%s', (account_id,))
            if not await cursor.fetchone():
                raise ToolFailure('Khách hàng không tồn tại.')
            cursor = await conn.execute('''INSERT INTO erp.credit_requests
                (id,account_id,requested_vnd,reason,status,idempotency_key)
                VALUES (%s,%s,%s,%s,'submitted',%s)
                ON CONFLICT DO NOTHING RETURNING id,status''',
                (ident, account_id, requested_vnd, reason, idempotency_key))
            row = await cursor.fetchone()
            created = row is not None
            if not created:
                cursor = await conn.execute('''SELECT id,status,account_id,requested_vnd,reason
                    FROM erp.credit_requests WHERE idempotency_key=%s''', (idempotency_key,))
                row = await cursor.fetchone()
                if not row or (row['account_id'], row['requested_vnd'], row['reason']) != (account_id, requested_vnd, reason):
                    raise ToolFailure('Idempotency key đã dùng cho nội dung khác.')
            return {'request_id': row['id'], 'status': row['status'],
                    'created': created, 'idempotent_replay': not created}

    def doc_filter(self, role, category=None, doc_id=None):
        must = [{'key': 'min_role', 'match': {'any': allowed_min_roles(role)}}]
        if category:
            must.append({'key': 'category', 'match': {'value': category}})
        if doc_id:
            must.append({'key': 'doc_id', 'match': {'value': doc_id}})
        return {'must': must}

    async def qdrant(self, path, body):
        return await self.http(os.environ['QDRANT_URL'], '/collections/docs/points/' + path,
                               headers={'api-key': os.environ['QDRANT_API_KEY']}, method='POST', body=body)

    async def document(self, doc_id, role):
        rows, offset = [], None
        while True:
            body = {'filter': self.doc_filter(role, doc_id=doc_id), 'limit': 128,
                    'with_payload': True, 'with_vector': False}
            if offset is not None:
                body['offset'] = offset
            page = (await self.qdrant('scroll', body))['result']
            rows.extend(p['payload'] for p in page['points'])
            offset = page.get('next_page_offset')
            if offset is None:
                break
            if len(rows) > 4096:
                raise ToolFailure('Tài liệu quá lớn để đọc an toàn.')
        if not rows:
            raise ToolFailure('Không tìm thấy tài liệu được phép đọc.')
        rows.sort(key=lambda r: r.get('chunk_index', 0))
        return {'doc_id': doc_id, 'title': rows[0]['title'], 'category': rows[0]['category'],
                'min_role': rows[0]['min_role'], 'content': ' '.join(r['content'] for r in rows)}

    async def get_document(self, doc_id, role):
        return await self.document(doc_id, role)

    async def search_documents(self, query, top_k=5, category=None, role='viewer'):
        # The local embedding model accepts at most 128 tokens. Count using the
        # same offline tokenizer as the pipeline instead of silently truncating.
        from tokenizers import Tokenizer
        tok = Tokenizer.from_file(os.environ['TOKENIZER_PATH'])
        if len(tok.encode(query).ids) > 128:
            raise ToolFailure('Câu tìm kiếm vượt 128 token; hãy rút gọn.')
        response = await self.http(os.environ['LITELLM_BASE_URL'], '/v1/embeddings', method='POST',
            headers={'Authorization': 'Bearer ' + os.environ['MCP_LLM_KEY']},
            body={'model': 'embed', 'input': query})
        vector = response['data'][0]['embedding']
        if len(vector) != 384:
            raise ToolFailure('Embedding phải có 384 chiều.')
        result = await self.qdrant('query', {'query': vector, 'filter': self.doc_filter(role, category),
                                'limit': min(top_k * 8, 200), 'with_payload': True})
        # Keep semantic candidates but prefer an exact policy title when the
        # user asks that title verbatim. No document IDs or policy values are
        # encoded in the ranking rule.
        def normalize(text):
            return ' '.join(re.findall(r'\w+', unicodedata.normalize('NFKC', text).casefold()))
        query_title = normalize(query)
        points = sorted(result['result']['points'], key=lambda p: (
            normalize(p['payload'].get('title', '')) == query_title, p['score']), reverse=True)
        seen, documents = set(), []
        for point in points:
            doc_id = point['payload']['doc_id']
            if doc_id not in seen:
                seen.add(doc_id)
                doc = await self.document(doc_id, role)
                doc['score'] = point['score']
                documents.append(doc)
                if len(documents) == top_k:
                    break
        return {'documents': documents}
