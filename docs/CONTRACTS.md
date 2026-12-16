# CONTRACTS · nguồn sự thật giữa các vai (chỉ Khánh sửa)

## 1. Mạng, tên service, cổng
- DNS nội bộ = tên service trong compose (postgres, kafka, connect, minio, qdrant, vllm-embedding, litellm, pipeline, airflow-webserver, airflow-scheduler, mcp-data, mcp-knowledge, mcp-actions, research-agent, sandbox-runner, agent-api, prometheus, grafana, langfuse-web, langfuse-worker, clickhouse, redis)
- Service Python tự build: listen 0.0.0.0:8000 trong container; có GET /health -> {"status":"ok"} và GET /metrics
- Cổng host (127.0.0.1): agent-api 28101, airflow 28102, minio 28103/28104, grafana 28105, prometheus 28106, qdrant 28107, litellm 28108, langfuse 28109, research-agent 28111, mcp-data 28112, mcp-knowledge 28113, mcp-actions 28114, connect 28115, pipeline 28116
- Mạng: core-net (postgres, kafka, minio, qdrant, pipeline, connect, airflow, mcp-*), agents-net (litellm, mcp-*, agent-api, research-agent, sandbox-runner, qdrant), obs-net (prometheus + mọi service có /metrics), models (vllm-embedding, litellm), sandbox-net (sandbox-runner)
- Bind mount cấu hình: mount THƯ MỤC, không mount từng file (Docker Desktop/WSL mất mount khi file bị ghi đè); đổi cấu hình -> docker compose up -d --force-recreate <service>

## 2. URL nội bộ
| Biến | Giá trị |
|---|---|
| LITELLM_BASE_URL | http://litellm:4000 (OpenAI-compatible: /v1/chat/completions, /v1/embeddings) |
| LITELLM_MCP_URL | http://litellm:4000/mcp |
| QDRANT_URL | http://qdrant:6333 (header api-key) |
| S3_ENDPOINT | http://minio:9000 (bucket lake, artifacts, langfuse) |
| PIPELINE_URL | http://pipeline:8000 (Bearer PIPELINE_TOKEN) |
| SANDBOX_URL | http://sandbox-runner:8000 (Bearer SANDBOX_TOKEN) |
| RESEARCH_AGENT_URL | http://research-agent:8000 (Bearer A2A_TOKEN) |
| MCP servers | http://mcp-data:8000/mcp, http://mcp-knowledge:8000/mcp, http://mcp-actions:8000/mcp |

## 3. Postgres: ai dùng role nào
| Service | DB | Role / biến mật khẩu |
|---|---|---|
| connect (Debezium) | capstone | cdc / CDC_PASSWORD |
| pipeline (publish) | capstone | ingest / INGEST_DB_PASSWORD |
| mcp-data, mcp-actions | capstone | agent_app / APP_DB_PASSWORD |
| agent-api (checkpoint) | agent | agent_state / AGENT_DB_PASSWORD |
| airflow | airflow | airflow / AIRFLOW_DB_PASSWORD |
| litellm | litellm | litellm / LITELLM_DB_PASSWORD |
| langfuse | langfuse | langfuse / LANGFUSE_DB_PASSWORD |
- Khánh: 00-roles.sh (role, DB, schema crm/erp/serving, extension vector)
- Phát: 20-schema.sql (bảng), 30-grants.sql (GRANT bảng), 40-publication.sql (day28_publication)
- Đổi file init = xoá volume (make clean). Không sửa 00-roles.sh nếu không qua Khánh.

## 4. Virtual key LiteLLM
| Service | Biến | Model |
|---|---|---|
| agent-api | AGENT_LLM_KEY | llm, embed |
| research-agent | RESEARCH_LLM_KEY | llm, embed |
| pipeline | PIPELINE_LLM_KEY | embed |
| mcp-knowledge | MCP_LLM_KEY | embed |
Không service nào đọc .llm.env ngoài litellm.

## 5. JWT
- HS256, iss="vin-day28", claims sub, role, iat, exp; role ∈ viewer|analyst|admin|research
- Dùng `day28_common.auth.verify_header()` ; bảng quyền `day28_common.roles.TOOL_ROLES` (không tự chép ma trận)
- Người dùng: analyst / ANALYST_PASSWORD, viewer / VIEWER_PASSWORD (agent-api /auth/login)
- research-agent tự issue token role=research, ttl 120 s

## 6. Định nghĩa nghiệp vụ
- confirmed_total_vnd = tổng amount_vnd của đơn có status ∈ {confirmed, paid}
- confirmed_orders = số đơn cùng điều kiện trên
- open_requests = số credit_requests có status = submitted
- Trần hạn mức: sme 400.000.000 · mid 2.000.000.000 · enterprise 10.000.000.000
- Seed dữ liệu đọc từ DATA_SEED (mặc định 28)

## 7. API đọc của pipeline (shape cố định — Thành mock theo đây)
GET /publication
  {"gold_version": 12, "published_at": "2026-12-17T03:00:00Z", "cdc_delay_seconds": 2.4}
GET /facts/{account_id}          (404 nếu không có)
  {"account_id": "C-1001", "display_name": "...", "region": "...", "segment": "sme", "credit_vnd": 300000000,
   "confirmed_orders": 7, "confirmed_total_vnd": 845000000, "open_requests": 1, "gold_version": 12}
GET /gold/region_summary
  {"gold_version": 12, "rows": [{"region": "...", "accounts": 25, "credit_total_vnd": 0, "confirmed_total_vnd": 0}]}
GET /tables
  {"tables": [{"name": "gold/account_facts", "version": 12, "rows": 200}, ...]}
GET /lineage/events?limit=5
  {"events": [{"eventType": "COMPLETE", "eventTime": "...", "job": {"namespace": "day28", "name": "gold"},
               "run": {"runId": "..."}, "outputs": [{"name": "gold/account_facts", "rowCount": 200}]}]}

## 8. Qdrant collection `docs` (Phát tạo, Thành đọc)
- vector 384, cosine; point id = uuid5(NAMESPACE_URL, doc_id)
- payload: doc_id, title, category, min_role, content ; payload index: doc_id, category, min_role (keyword)
- truy vấn: filter must min_role ∈ allowed_min_roles(role) [+ category]; embed qua LiteLLM model "embed"

## 9. Tài liệu chính sách (Thành viết, Phát nạp)
- data/docs/<id>.json, mỗi file 1 tài liệu: {"id": "DOC-CREDIT-01", "title": "...", "category": "credit", "min_role": "viewer", "content": "..."}
- category ∈ credit|order|data|ops|privacy|agent|vendor ; min_role ∈ viewer|analyst|admin

## 10. Metrics: tên trong `day28_common.metrics` (không đổi tên)
