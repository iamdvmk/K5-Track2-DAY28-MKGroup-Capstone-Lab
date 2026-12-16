"""Run only against the disposable Postgres started by verify-cp4-local.py."""
import asyncio
import os

import psycopg
import pytest
from backend import Backend, ToolFailure

pytestmark = pytest.mark.skipif(not os.getenv('CP4_TEST_DB_PORT'), reason='Requires isolated CP4 test database')


def test_db_permissions_reads_concurrent_replay_and_key_collision(monkeypatch):
    port = os.environ['CP4_TEST_DB_PORT']
    monkeypatch.setenv('PGHOST', '127.0.0.1')
    monkeypatch.setenv('PGPORT', port)
    monkeypatch.setenv('APP_DB_PASSWORD', 'cp4-test-only')
    async def exercise():
        backend = Backend()
        assert (await backend.read_crm(account_id='C-1001'))['rows'][0]['credit_vnd'] == 100000000
        assert len((await backend.read_erp(account_id='C-1001', status='paid'))['rows']) == 1
        args = dict(account_id='C-1001', requested_vnd=120000000, reason='paid order review', idempotency_key='concurrent-test-key')
        results = await asyncio.gather(*(backend.create_credit_request(**args) for _ in range(8)))
        assert sum(r['created'] for r in results) == 1
        assert len({r['request_id'] for r in results}) == 1
        assert results[0]['request_id'].startswith('R-')
        with pytest.raises(ToolFailure, match='nội dung khác'):
            await backend.create_credit_request(**(args | {'requested_vnd': 130000000}))
        with pytest.raises(ToolFailure, match='không tồn tại'):
            await backend.create_credit_request(**(args | {'account_id': 'C-9999', 'idempotency_key': 'missing-test-key'}))
        async with await backend.db() as conn:
            assert (await (await conn.execute('SELECT count(*) AS n FROM erp.credit_requests')).fetchone())['n'] == 1
        for sql in ['UPDATE erp.credit_requests SET reason=reason', 'DELETE FROM erp.credit_requests',
                    "INSERT INTO crm.accounts(id) VALUES ('C-9999')"]:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                async with await backend.db() as conn:
                    await conn.execute(sql)
    asyncio.run(exercise())
