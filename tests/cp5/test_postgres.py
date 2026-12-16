import asyncio
import os

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg_pool import AsyncConnectionPool
import pytest

from engine import Engine
from store import Store, Busy, database_url
from test_agent import Model, Transport

pytestmark=pytest.mark.skipif(not os.getenv('CP5_TEST_DB_PORT'),reason='Requires disposable CP5 Postgres')


def test_interrupt_and_approval_survive_new_pool_and_engine(monkeypatch):
    monkeypatch.setenv('PGHOST','127.0.0.1')
    monkeypatch.setenv('PGPORT',os.environ['CP5_TEST_DB_PORT'])
    monkeypatch.setenv('AGENT_DB_PASSWORD','cp5-test-only')
    Transport.records={}
    async def exercise():
        store=Store()
        await store.setup()
        claims={'sub':'analyst','role':'analyst'}
        async with AsyncConnectionPool(database_url(),kwargs={'autocommit':True,'prepare_threshold':0}) as pool:
            await pool.wait()
            saver=AsyncPostgresSaver(pool)
            await saver.setup()
            engine=Engine(store,saver,Model(),Transport)
            result=await engine.run(claims,'test','persistent',message='Tạo yêu cầu nâng hạn mức')
            assert result['status']=='approval_required' and not Transport.records
        # New pool, checkpointer and graph simulate a process restart.
        async with AsyncConnectionPool(database_url(),kwargs={'autocommit':True,'prepare_threshold':0}) as pool:
            await pool.wait()
            engine=Engine(Store(),AsyncPostgresSaver(pool),Model(),Transport)
            result=await engine.run(claims,'test','persistent',approve=True)
            assert result['status']=='done' and len(Transport.records)==1
            replay=await engine.run(claims,'test','persistent',message='Gửi lại cùng yêu cầu')
            assert replay['status']=='done' and len(Transport.records)==1
            history=await engine.history(claims,'test','persistent')
            assert history['checkpoint_id'] and history['messages']>=6
        async with store.lock('analyst:persistent'):
            with pytest.raises(Busy):
                async with Store().lock('analyst:persistent'):
                    pass
    asyncio.run(exercise())
