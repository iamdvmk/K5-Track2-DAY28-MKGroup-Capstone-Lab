# CP5 · Agent API

Nhánh `feat/agent-cp5`, dựa trên main có CP4, H4 và H6.

## H7 · API

Agent API: `http://agent-api:8000`, cổng local `127.0.0.1:28101`.

- POST `/auth/login`: analyst/viewer, mật khẩu từ env, trả JWT.
- POST `/chat`: `{message, thread_id?}`, trả đúng shape API-SPEC; interrupt trước ghi ERP.
- POST `/chat/resume`: `{thread_id, approve}`; chỉ analyst/admin và thread của chính người gọi.
- POST `/tools/call`: đọc sự thật độc lập theo quyền; tool lạ 404, thiếu quyền 403. Riêng create_credit_request trả 409 để không biến endpoint này thành đường ghi bỏ qua duyệt.
- GET `/threads/{id}`: số message, checkpoint_id, message gần nhất; thread người khác 404.
- GET `/sandbox/probe`: proxy H6 với token nội bộ, trả kernel/runtime thật.
- GET `/health`, `/metrics`: dùng cho healthcheck và Prometheus.

Agent dùng LangChain `create_agent`, OpenAI-compatible client gọi LiteLLM alias llm bằng AGENT_LLM_KEY; không cần key nhà cung cấp OpenAI. Tool lấy qua LiteLLM MCP và chuyển tiếp JWT từng request. Không lưu JWT/key vào graph state hoặc callback config.

AGENT_REASONING_EFFORT mặc định low để giảm độ trễ với model suy luận. Có thể đổi qua env; LiteLLM drop_params xử lý provider không hỗ trợ tham số. Mức này không thay model hay bỏ bước kiểm quyền/duyệt.

Checkpoint dùng AsyncPostgresSaver trong DB agent, role agent_state. Thread key `<sub>:<thread_id>`; bảng agent_threads kiểm ownership, agent_approvals lưu quyết định đã duyệt. Advisory lock Postgres ngăn hai worker xử lý cùng thread đồng thời. Gửi lại cùng account/amount/reason trong cùng thread dùng cùng SHA256 key và gọi lại MCP Actions.

Mỗi lần chỉ duyệt một yêu cầu. Nếu model phát nhiều lệnh ghi trong cùng một lượt, middleware yêu cầu chọn lại một yêu cầu, không thực thi chúng. Sau ghi, trả trạng thái thật từ tool, không phụ thuộc thêm một lượt LLM để xác nhận thành công. Sau từ chối, không gọi lại thao tác ghi trong cùng lượt.

Tool ghi chỉ được đưa vào bộ công cụ khi người dùng chủ động yêu cầu tạo/gửi lại. Tóm tắt tài liệu không có capability ghi; tài liệu độc được xem là dữ liệu. HITL và RBAC vẫn kiểm riêng, không chỉ dựa system prompt.

## H8 · Vận hành

Agent có mem_limit 768m, healthcheck, user không phải root, filesystem chỉ đọc, tmpfs, drop capabilities và no-new-privileges. Metrics dùng tên day28_agent_chats_total, day28_agent_chat_seconds, day28_agent_tool_denied_total từ day28_common.

Langfuse: khi có LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY và LANGFUSE_BASE_URL trong môi trường triển khai, bật CallbackHandler, root agent-chat, span tool và session `<user>:<thread>`. Nếu chưa cấu hình stack/keys thì không có trace Langfuse; phải kiểm chứng ở CP6, không suy ra từ test graph.

## Chạy và kiểm thử

```bash
.venv/bin/pip install -e ./libs/common -r services/agent/requirements.txt pytest
docker compose up -d --build sandbox-runner
docker compose up -d --build agent-api
make verify-cp5-local
make verify-cp5
```

Gateway MCP phải được cấu hình đúng như CP4; H3 đã được nạp và H4 có dữ liệu published. Không recreate LiteLLM bằng config thiếu MCP khi đang dùng override local.

Kiểm thử local dùng model/MCP giả và Postgres thật biệt lập; kiểm checkpoint qua pool/graph mới, approval/replay, quyền backend, cách ly thread, từ chối và chặn nhiều lệnh ghi.

```bash
# Có gọi Gemini thật; opt-in rõ ràng cho ghi yêu cầu giả:
.venv/bin/python scripts/verify-cp5-connected.py --case all --writes
.venv/bin/python scripts/verify-cp5-connected.py --case reject --writes
```

Connected smoke chỉ chạy một lượt trên dữ liệu lab, không thay bộ acceptance ba lần của CP7. Kết quả tại evidence/cp5-connected-*.json; local tại evidence/cp5-local-tests.txt. H6 kiểm lại trên máy nhận ở evidence/h6-consumer-check.txt.

## Kết quả và phần còn kiểm

- H6 kiểm lại đạt; local 12/12 test đạt, gồm checkpoint/approval ledger Postgres qua pool mới.
- Kết nối thật đạt với gemini/gemini-3.5-flash-lite: CRM, Gold/runId, policy grounded, HITL/idempotency, rejection, viewer denied, memory sau restart container, sandbox, A2A và injection. Xem evidence/cp5-key-rotation-summary.json cùng các file cp5-connected-all/read/reject/viewer.json.
- Ca memory đối chiếu đúng khách, checkpoint và hạn mức CRM độc lập; không ép agent gọi lại tool khi đã có kết quả công cụ còn đúng trong checkpoint.
- Đã làm rõ trong prompt: docs_* không phải nguồn doanh thu; ngày updated_at phải gọi là ngày cập nhật, không phải ngày thanh toán. Test Gold đối chiếu cả số tiền và runId COMPLETE thật của gold/publish.
- Key mới được models.list xác nhận HTTP 200. Gemini 3.8 gặp timeout kể cả probe trực tiếp; Gemini 2.5 bị Google từ chối cho người dùng mới (404). Gemini 3.5 Flash Lite do Google đề nghị đã chạy được. File .llm.env được giữ nguyên; test đổi model bằng override local.
- Chưa có ba lượt acceptance CP7 và chưa xác minh trace Langfuse thật. Không coi smoke một lượt là điểm nghiệm thu cuối cùng của CP7.
