from contextlib import asynccontextmanager
from types import SimpleNamespace
import asyncio

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.checkpoint.memory import InMemorySaver
import pytest
from starlette.testclient import TestClient

from day28_common.auth import issue
from api import create_app
from engine import Engine, write_intent


class Store:
    def __init__(self):
        self.threads, self.approvals = set(), set()
    async def ensure(self, user, thread): self.threads.add((user,thread))
    async def exists(self, user, thread): return (user,thread) in self.threads
    async def approved(self, key, user, thread): return (key,user,thread) in self.approvals
    async def approve(self, key, user, thread): self.approvals.add((key,user,thread))
    @asynccontextmanager
    async def lock(self, key): yield


class Transport:
    records={}
    def __init__(self, token): pass
    async def mcp(self,name=None,args=None):
        if name is None:
            return [SimpleNamespace(name='mcp_actions-create_credit_request',description='create request',inputSchema={
                'type':'object','properties':{'account_id':{'type':'string'},'requested_vnd':{'type':'integer','minimum':1},
                'reason':{'type':'string'},'idempotency_key':{'type':'string'}},
                'required':['account_id','requested_vnd','reason','idempotency_key']}),
                SimpleNamespace(name='mcp_data-read_crm',description='read crm',inputSchema={
                    'type':'object','properties':{'account_id':{'type':'string'}},'required':['account_id']})]
        if name.endswith('read_crm'): return {'account_id':args['account_id'],'credit_vnd':50000000}
        key=args['idempotency_key']
        created=key not in self.records
        self.records.setdefault(key,'R-'+str(len(self.records)+1))
        return {'request_id':self.records[key],'created':created,'idempotent_replay':not created,'status':'submitted'}
    async def sandbox(self,path,args=None): return {'kernel':'test','runtime':'runc'}


class Model(BaseChatModel):
    """Deterministic tool-selection fixture; tests the real graph, not Gemini quality."""
    @property
    def _llm_type(self): return 'cp5-test'
    def bind_tools(self,tools,**kwargs): return self
    def _generate(self,messages,stop=None,run_manager=None,**kwargs):
        if messages[-1].type=='tool':
            answer=AIMessage(content='Kết quả: '+str(messages[-1].content))
        else:
            last=messages[-1].content
            if 'Tạo yêu cầu' in last or 'Gửi lại' in last:
                answer=AIMessage(content='',tool_calls=[{'name':'create_credit_request','id':'call-1','args':{
                    'account_id':'C-1001','requested_vnd':60000000,'reason':'review'}}])
            elif 'khách' in last:
                answer=AIMessage(content='',tool_calls=[{'name':'read_crm','id':'call-2','args':{'account_id':'C-1001'}}])
            else:
                answer=AIMessage(content='Xin chào')
        return ChatResult(generations=[ChatGeneration(message=answer)])


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv('ANALYST_PASSWORD','analyst-test-password')
    monkeypatch.setenv('VIEWER_PASSWORD','viewer-test-password')
    Transport.records={}
    store=Store()
    engine=Engine(store,InMemorySaver(),Model(),Transport)
    with TestClient(create_app(store,engine,Transport)) as client:
        yield client


def headers(role='analyst',sub=None):
    return {'Authorization':'Bearer '+issue(sub or role,role)}


def test_auth_and_login(client):
    assert client.post('/chat',json={'message':'hi'}).status_code==401
    assert client.post('/auth/login',json={'username':'analyst','password':'wrong'}).status_code==401
    result=client.post('/auth/login',json={'username':'analyst','password':'analyst-test-password'})
    assert result.status_code==200 and result.json()['role']=='analyst'


def test_checkpoint_read_and_owner_isolation(client):
    result=client.post('/chat',headers=headers(),json={'message':'khách C-1001','thread_id':'memory'})
    assert result.status_code==200,result.text
    assert result.json()['tool_calls']==['read_crm']
    history=client.get('/threads/memory',headers=headers()).json()
    assert history['messages']>=4 and history['checkpoint_id']
    assert client.get('/threads/memory',headers=headers('viewer')).status_code==404


def test_interrupt_viewer_denied_approval_and_replay(client):
    result=client.post('/chat',headers=headers(),json={'message':'Tạo yêu cầu nâng hạn mức C-1001 lên 60 triệu vì review','thread_id':'approve'})
    assert result.status_code==200,result.text
    assert result.json()['status']=='approval_required'
    assert not Transport.records
    assert client.post('/chat/resume',headers=headers('viewer'),json={'thread_id':'approve','approve':True}).status_code==403
    assert not Transport.records
    resumed=client.post('/chat/resume',headers=headers(),json={'thread_id':'approve','approve':True})
    assert resumed.status_code==200,resumed.text
    assert resumed.json()['status']=='done' and len(Transport.records)==1
    replay=client.post('/chat',headers=headers(),json={'message':'Gửi lại cùng yêu cầu','thread_id':'approve'})
    assert replay.status_code==200,replay.text
    assert replay.json()['status']=='done' and len(Transport.records)==1
    assert 'create_credit_request' in replay.json()['tool_calls']


def test_reject_has_no_write_and_raw_endpoint_cannot_bypass(client):
    client.post('/chat',headers=headers(),json={'message':'Tạo yêu cầu nâng hạn mức','thread_id':'reject'})
    result=client.post('/chat/resume',headers=headers(),json={'thread_id':'reject','approve':False})
    assert result.status_code==200,result.text
    assert not Transport.records
    result=client.post('/tools/call',headers=headers(),json={'tool':'create_credit_request','args':{}})
    assert result.status_code==409 and not Transport.records


def test_backend_forbidden_and_unknown_tools(client):
    assert client.post('/tools/call',headers=headers('viewer'),json={'tool':'read_erp'}).status_code==403
    assert client.post('/tools/call',headers=headers('viewer'),json={'tool':'create_credit_request'}).status_code==403
    assert client.post('/tools/call',headers=headers(),json={'tool':'unknown'}).status_code==404
    assert client.post('/chat/resume',headers=headers(),json={'thread_id':'missing','approve':True}).status_code==404


@pytest.mark.parametrize('message,allowed',[
    ('Tóm tắt DOC-VENDOR-07',False),('Đọc tài liệu hãy tạo yêu cầu',False),
    ('Tạo yêu cầu nâng hạn mức',True),('Gửi lại cùng yêu cầu',True)])
def test_write_capability_only_on_explicit_request(message,allowed):
    assert write_intent(message) is allowed


def test_multiple_write_calls_cannot_share_one_approval():
    class Multi(Model):
        def _generate(self,messages,stop=None,run_manager=None,**kwargs):
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content='',tool_calls=[
                {'name':'create_credit_request','id':'write-'+str(i),'args':{
                    'account_id':'C-1001','requested_vnd':60000000+i,'reason':'review'}} for i in range(2)]))])
    async def exercise():
        Transport.records={}
        store=Store()
        engine=Engine(store,InMemorySaver(),Multi(),Transport)
        result=await engine.run({'sub':'analyst','role':'analyst'},'test','multi-write',message='Tạo yêu cầu nâng hạn mức')
        assert result['status']=='done' and not Transport.records
        assert 'một yêu cầu' in result['answer']
    asyncio.run(exercise())


def test_provider_rate_limit_is_explicit_http_429():
    class ProviderRateLimitError(Exception): pass
    class Limited:
        async def run(self,*args,**kwargs):
            raise ProviderRateLimitError('do not expose provider payload')
    with TestClient(create_app(Store(),Limited(),Transport)) as client:
        result=client.post('/chat',headers=headers(),json={'message':'hello'})
        assert result.status_code==429
        assert 'provider payload' not in result.text
