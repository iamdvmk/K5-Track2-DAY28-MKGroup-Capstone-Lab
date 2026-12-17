import hmac
import os
import logging
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from prometheus_client import CollectorRegistry, Counter, Histogram, CONTENT_TYPE_LATEST, generate_latest
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from starlette.responses import Response

from day28_common.auth import AuthError, Forbidden, issue, verify_header
from day28_common.roles import require_tool
from day28_common import metrics
from engine import Engine
from store import Busy, Store, database_url
from transport import Transport

Thread = Annotated[str, Field(min_length=1,max_length=80,pattern=r'^[A-Za-z0-9_-]+$')]


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Login(Input):
    username: str = Field(min_length=1,max_length=80)
    password: str = Field(min_length=1,max_length=256)


class Chat(Input):
    message: str = Field(min_length=1,max_length=10000,pattern=r'\S')
    thread_id: Thread | None = None


class Resume(Input):
    thread_id: Thread
    approve: StrictBool


class ToolCall(Input):
    tool: str = Field(min_length=1,max_length=80)
    args: dict = Field(default_factory=dict)


def create_app(store=None, engine=None, transport_factory=Transport):
    store = store or Store()
    registry = CollectorRegistry()
    chats = Counter(metrics.AGENT_CHATS_TOTAL,'Agent chats',['outcome'],registry=registry)
    seconds = Histogram(metrics.AGENT_CHAT_SECONDS,'Agent chat duration',registry=registry)
    denied = Counter(metrics.AGENT_TOOL_DENIED_TOTAL,'Backend denied tools',['tool','role'],registry=registry)

    @asynccontextmanager
    async def lifespan(app):
        if engine is not None:
            app.state.engine = engine
            yield
            return
        await store.setup()
        async with AsyncConnectionPool(database_url(),open=False,min_size=1,max_size=5,
                kwargs={'autocommit':True,'prepare_threshold':0}) as pool:
            await pool.wait()
            saver = AsyncPostgresSaver(pool)
            await saver.setup()
            app.state.engine = Engine(store,saver,transport_factory=transport_factory,denied_metric=denied)
            yield

    app = FastAPI(title='Day28 Agent API',lifespan=lifespan)

    def auth(authorization: str | None = Header(default=None)):
        try:
            return verify_header(authorization), authorization.split(' ',1)[1].strip()
        except (AuthError,Forbidden) as exc:
            raise HTTPException(exc.status_code,'Token thiếu, sai hoặc hết hạn') from None

    @app.get('/health')
    async def health():
        return {'status':'ok'}

    @app.get('/metrics')
    async def read_metrics():
        return Response(generate_latest(registry),headers={'Content-Type':CONTENT_TYPE_LATEST})

    @app.post('/auth/login')
    async def login(body:Login):
        role = body.username if body.username in ('analyst','viewer') else None
        wanted = os.getenv((role or 'UNKNOWN').upper()+'_PASSWORD','')
        if not role or not wanted or not hmac.compare_digest(body.password.encode(),wanted.encode()):
            raise HTTPException(401,'Tên đăng nhập hoặc mật khẩu không đúng')
        return {'access_token':issue(role,role),'token_type':'bearer','role':role}

    async def execute(claims, token, thread, **kwargs):
        with seconds.time():
            try:
                async with store.lock(claims['sub']+':'+thread):
                    result = await app.state.engine.run(claims,token,thread,**kwargs)
                chats.labels(result['status']).inc()
                return result
            except Busy:
                chats.labels('busy').inc()
                raise HTTPException(409,'Thread đang xử lý một yêu cầu khác') from None
            except ValueError as exc:
                chats.labels('rejected').inc()
                if str(exc) == 'pending':
                    raise HTTPException(409,'Đang chờ duyệt; dùng /chat/resume') from None
                if str(exc) == 'not_pending':
                    raise HTTPException(409,'Không có hành động đang chờ duyệt') from None
                raise HTTPException(422,'Đầu vào công cụ không hợp lệ') from None
            except Exception as exc:
                logging.getLogger('day28.agent').warning('agent_request_failed error=%s',type(exc).__name__)
                if getattr(exc,'status_code',None)==429 or 'RateLimit' in type(exc).__name__:
                    chats.labels('rate_limited').inc()
                    raise HTTPException(429,'Nhà cung cấp LLM đang giới hạn quota/rate; hãy thử lại sau hoặc dùng model/project còn hạn mức') from None
                chats.labels('error').inc()
                raise HTTPException(502,'Agent hoặc nguồn dữ liệu chưa hoàn tất; không xác nhận thao tác thành công') from None

    @app.post('/chat')
    async def chat(body:Chat, identity=Depends(auth)):
        claims,token = identity
        thread = body.thread_id or uuid4().hex
        await store.ensure(claims['sub'],thread)
        return await execute(claims,token,thread,message=body.message)

    @app.post('/chat/resume')
    async def resume(body:Resume, identity=Depends(auth)):
        claims,token = identity
        if claims['role'] not in ('analyst','admin'):
            denied.labels('create_credit_request',claims['role']).inc()
            raise HTTPException(403,'TỪ CHỐI: viewer không được duyệt')
        if not await store.exists(claims['sub'],body.thread_id):
            raise HTTPException(404,'Không tìm thấy thread của bạn')
        return await execute(claims,token,body.thread_id,approve=body.approve)

    @app.get('/threads/{thread_id}')
    async def thread(thread_id:Thread,identity=Depends(auth)):
        claims,token = identity
        if not await store.exists(claims['sub'],thread_id):
            raise HTTPException(404,'Không tìm thấy thread của bạn')
        try:
            return await app.state.engine.history(claims,token,thread_id)
        except Exception:
            raise HTTPException(502,'Không đọc được checkpoint') from None

    @app.post('/tools/call')
    async def tools(body:ToolCall, identity=Depends(auth)):
        claims,token = identity
        try:
            require_tool(claims,body.tool)
        except KeyError:
            raise HTTPException(404,'Công cụ không tồn tại') from None
        except Forbidden:
            denied.labels(body.tool,claims['role']).inc()
            raise HTTPException(403,'TỪ CHỐI: không đủ quyền') from None
        # This endpoint exists to read independent ground truth. It must not be
        # an alternative write endpoint that bypasses the graph approval gate.
        if body.tool == 'create_credit_request':
            raise HTTPException(409,'Thao tác ghi cần xác nhận qua /chat và /chat/resume')
        try:
            transport = transport_factory(token)
            if body.tool == 'run_python':
                if set(body.args) != {'code'} or not isinstance(body.args['code'],str) or not 1<=len(body.args['code'])<=8000:
                    raise HTTPException(422,'code phải dài 1..8000 ký tự')
                result = await transport.sandbox('/run',body.args)
            elif body.tool == 'ask_research_agent':
                if set(body.args) != {'question'} or not isinstance(body.args['question'],str) or not 1<=len(body.args['question'])<=2000:
                    raise HTTPException(422,'question phải dài 1..2000 ký tự')
                result = await transport.research(body.args['question'])
            else:
                available = await transport.mcp()
                upstream = next((t.name for t in available if t.name.rsplit('-',1)[-1]==body.tool),None)
                if not upstream:
                    raise HTTPException(503,'Gateway chưa công bố công cụ')
                result = await transport.mcp(upstream,body.args)
            return {'tool':body.tool,'result':result}
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(502,'Công cụ không hoàn tất') from None

    @app.get('/sandbox/probe')
    async def probe(identity=Depends(auth)):
        try:
            return await transport_factory(identity[1]).sandbox('/probe')
        except Exception:
            raise HTTPException(502,'Sandbox chưa sẵn sàng') from None

    return app


app = create_app()
