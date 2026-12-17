"""Owned threads and approval ledger, separate from ERP and graph checkpoints."""
import hashlib
import os
from contextlib import asynccontextmanager

import psycopg
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row


class Busy(Exception):
    pass


def database_url():
    return make_conninfo(host=os.getenv('PGHOST', 'postgres'), port=os.getenv('PGPORT', '5432'),
        dbname='agent', user='agent_state', password=os.environ['AGENT_DB_PASSWORD'], connect_timeout=5)


def action_key(thread, args):
    import json
    fields = {'thread': thread, **{k: args[k] for k in ('account_id', 'requested_vnd', 'reason')}}
    return hashlib.sha256(json.dumps(fields, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class Store:
    async def connect(self):
        return await psycopg.AsyncConnection.connect(database_url(), autocommit=True, row_factory=dict_row)

    async def setup(self):
        async with await self.connect() as conn:
            await conn.execute('''CREATE TABLE IF NOT EXISTS agent_threads (
                owner text NOT NULL, thread_id text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY(owner,thread_id))''')
            await conn.execute('''CREATE TABLE IF NOT EXISTS agent_approvals (
                action_key text PRIMARY KEY, owner text NOT NULL, thread_id text NOT NULL,
                approved_at timestamptz NOT NULL DEFAULT now())''')

    async def exists(self, owner, thread):
        async with await self.connect() as conn:
            return bool(await (await conn.execute('SELECT 1 FROM agent_threads WHERE owner=%s AND thread_id=%s', (owner, thread))).fetchone())

    async def ensure(self, owner, thread):
        async with await self.connect() as conn:
            await conn.execute('INSERT INTO agent_threads(owner,thread_id) VALUES (%s,%s) ON CONFLICT DO NOTHING', (owner, thread))

    async def approved(self, key, owner, thread):
        async with await self.connect() as conn:
            return bool(await (await conn.execute('SELECT 1 FROM agent_approvals WHERE action_key=%s AND owner=%s AND thread_id=%s', (key, owner, thread))).fetchone())

    async def approve(self, key, owner, thread):
        async with await self.connect() as conn:
            await conn.execute('INSERT INTO agent_approvals(action_key,owner,thread_id) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING', (key, owner, thread))

    @asynccontextmanager
    async def lock(self, key):
        # Session advisory lock covers the graph call across workers; closing
        # the connection releases it even if a worker dies.
        async with await self.connect() as conn:
            row = await (await conn.execute('SELECT pg_try_advisory_lock(hashtextextended(%s,0)) AS locked', (key,))).fetchone()
            if not row['locked']:
                raise Busy('Thread is busy')
            try:
                yield
            finally:
                await conn.execute('SELECT pg_advisory_unlock(hashtextextended(%s,0))', (key,))
