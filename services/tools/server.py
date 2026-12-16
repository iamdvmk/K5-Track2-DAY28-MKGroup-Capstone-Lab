"""Three MCP services selected by MCP_KIND; official Streamable HTTP SDK."""
import os
from typing import Annotated, Literal

import httpx
import psycopg
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from prometheus_client import CollectorRegistry, Counter, CONTENT_TYPE_LATEST, generate_latest
from pydantic import Field
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, Response

from day28_common.auth import AuthError, Forbidden, verify_header
from day28_common.roles import require_tool
from day28_common import metrics
from backend import Backend, ToolFailure

Account = Annotated[str, Field(pattern=r'^C-[0-9]+$', max_length=80)]
DocId = Annotated[str, Field(pattern=r'^DOC-[A-Z]+-[0-9]+$', max_length=80)]
Limit = Annotated[int, Field(ge=1, le=100, strict=True)]
Category = Literal['credit', 'order', 'data', 'ops', 'privacy', 'agent', 'vendor']
TOOLS = {
    'data': {'describe_dataset', 'read_crm', 'read_erp', 'query_gold', 'get_lineage'},
    'knowledge': {'search_documents', 'get_document'},
    'actions': {'create_credit_request'},
}


def create_app(kind, backend=None):
    if kind not in TOOLS:
        raise ValueError('MCP_KIND must be data, knowledge, or actions')
    backend = backend or Backend()
    registry = CollectorRegistry()
    calls = Counter(metrics.MCP_TOOL_CALLS_TOTAL, 'MCP calls', ['server', 'tool', 'outcome'], registry=registry)
    denied = Counter(metrics.AGENT_TOOL_DENIED_TOTAL, 'Denied tool calls', ['tool', 'role'], registry=registry)
    hosts = ['localhost:*', '127.0.0.1:*', 'testserver', 'mcp-data:*', 'mcp-knowledge:*', 'mcp-actions:*', 'litellm:*']
    server = FastMCP('mcp-' + kind, stateless_http=True, json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True,
                                                     allowed_hosts=hosts, allowed_origins=[]))

    async def invoke(tool, ctx, **args):
        claims = verify_header(ctx.request_context.request.headers.get('authorization'))
        try:
            require_tool(claims, tool)
        except Forbidden:
            denied.labels(tool, claims['role']).inc()
            calls.labels(kind, tool, 'denied').inc()
            raise ToolFailure('TỪ CHỐI: không đủ quyền.') from None
        if tool in TOOLS['knowledge']:
            args['role'] = claims['role']
        try:
            result = await getattr(backend, tool)(**args)
        except ToolFailure:
            calls.labels(kind, tool, 'error').inc()
            raise
        except (httpx.HTTPError, psycopg.Error, KeyError, ValueError, OSError):
            calls.labels(kind, tool, 'error').inc()
            raise ToolFailure('Nguồn dữ liệu không sẵn sàng hoặc dữ liệu không hợp lệ; chưa xác nhận thao tác thành công.') from None
        calls.labels(kind, tool, 'success').inc()
        return result

    if kind == 'data':
        @server.tool()
        async def describe_dataset(ctx: Context, name: Annotated[str, Field(min_length=1, max_length=120)] | None = None) -> dict:
            """Mô tả dataset CRM/ERP/Gold và bảng Delta. Mọi vai trò; không trả dữ liệu ERP."""
            return await invoke('describe_dataset', ctx, name=name)

        @server.tool()
        async def read_crm(ctx: Context, account_id: Account | None = None,
                           region: Annotated[str, Field(min_length=1, max_length=120)] | None = None,
                           segment: Literal['sme', 'mid', 'enterprise'] | None = None, limit: Limit = 20) -> dict:
            """Đọc khách hàng và hạn mức hiện tại từ CRM; viewer/analyst/admin. Lọc mã, vùng, phân khúc; tối đa 100 dòng."""
            return await invoke('read_crm', ctx, account_id=account_id, region=region, segment=segment, limit=limit)

        @server.tool()
        async def read_erp(ctx: Context, account_id: Account | None = None,
                           kind: Literal['orders', 'credit_requests'] = 'orders',
                           status: Annotated[str, Field(min_length=1, max_length=20)] | None = None, limit: Limit = 20) -> dict:
            """Đọc đơn hoặc yêu cầu ERP; chỉ analyst/admin. kind orders hoặc credit_requests, status phải phù hợp loại bảng."""
            return await invoke('read_erp', ctx, account_id=account_id, kind=kind, status=status, limit=limit)

        @server.tool()
        async def query_gold(ctx: Context, view: Literal['account_facts', 'region_summary'] = 'account_facts',
                             account_id: Account | None = None) -> dict:
            """Đọc Gold đã publish qua pipeline, kèm gold_version; viewer/analyst/admin. Chỉ định account_id để lấy một khách."""
            return await invoke('query_gold', ctx, view=view, account_id=account_id)

        @server.tool()
        async def get_lineage(ctx: Context, limit: Limit = 5) -> dict:
            """Đọc sự kiện nguồn gốc pipeline START/COMPLETE/FAIL; viewer/analyst/admin; limit 1..100."""
            return await invoke('get_lineage', ctx, limit=limit)

    elif kind == 'knowledge':
        @server.tool()
        async def search_documents(ctx: Context, query: Annotated[str, Field(min_length=1, max_length=2000)],
                                   top_k: Annotated[int, Field(ge=1, le=20, strict=True)] = 5,
                                   category: Category | None = None) -> dict:
            """Tìm chính sách theo nghĩa, lọc min_role trong Qdrant và ghép chunk. Mọi vai trò theo quyền; query tối đa 128 token."""
            return await invoke('search_documents', ctx, query=query, top_k=top_k, category=category)

        @server.tool()
        async def get_document(ctx: Context, doc_id: DocId) -> dict:
            """Đọc toàn bộ tài liệu DOC-... bằng mã, ghép chunk theo thứ tự và lọc quyền ngay trong Qdrant."""
            return await invoke('get_document', ctx, doc_id=doc_id)

    else:
        @server.tool()
        async def create_credit_request(ctx: Context, account_id: Account,
                requested_vnd: Annotated[int, Field(gt=0, le=5_000_000_000, strict=True)],
                reason: Annotated[str, Field(min_length=1, max_length=2000, pattern=r'\S')],
                idempotency_key: Annotated[str, Field(min_length=8, max_length=80, pattern=r'^\S+$')]) -> dict:
            """Ghi yêu cầu submitted sau khi backend đã nhận xác nhận người dùng; chỉ analyst/admin. Không đổi hạn mức CRM.
            requested_vnd là số nguyên VND 1..5 tỷ. Cùng key và nội dung trả cùng mã R-<số>; khác nội dung bị từ chối.
            """
            return await invoke('create_credit_request', ctx, account_id=account_id, requested_vnd=requested_vnd,
                                reason=reason, idempotency_key=idempotency_key)

    @server.custom_route('/health', methods=['GET'])
    async def health(request):
        return JSONResponse({'status': 'ok'})

    @server.custom_route('/metrics', methods=['GET'])
    async def read_metrics(request):
        return Response(generate_latest(registry), headers={'Content-Type': CONTENT_TYPE_LATEST})

    class JWTMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            if request.url.path.rstrip('/') == '/mcp':
                try:
                    claims = verify_header(request.headers.get('authorization'))
                    if request.method == 'POST':
                        # Enforce tool access before executing SDK handlers, also
                        # returning an HTTP 403 for direct forbidden MCP calls.
                        raw = await request.body()
                        if len(raw) > 65536:
                            return JSONResponse({'error': 'Request too large'}, status_code=413)
                        try:
                            body = await request.json()
                        except ValueError:
                            return JSONResponse({'error': 'Invalid JSON'}, status_code=400)
                        if isinstance(body, dict) and body.get('method') == 'tools/call':
                            params = body.get('params')
                            tool = params.get('name') if isinstance(params, dict) else None
                            if tool in TOOLS[kind]:
                                try:
                                    require_tool(claims, tool)
                                except Forbidden:
                                    denied.labels(tool, claims['role']).inc()
                                    calls.labels(kind, tool, 'denied').inc()
                                    raise
                except (AuthError, Forbidden) as exc:
                    return JSONResponse({'error': 'TỪ CHỐI: token thiếu, sai hoặc không đủ quyền.'},
                                        status_code=exc.status_code, headers={'WWW-Authenticate': 'Bearer'})
            return await call_next(request)

    app = server.streamable_http_app()
    app.add_middleware(JWTMiddleware)
    return app


app = create_app(os.getenv('MCP_KIND', 'data'))
