# CP4 · MCP và A2A

Nhánh `feat/tools-cp4`. Ba server dùng official MCP Python SDK 1.26.0, Streamable HTTP stateless tại `/mcp`. Cùng image, chọn service bằng `MCP_KIND`; không phải REST giả lập MCP.

## H5 · Endpoint và công cụ

| Server | URL nội bộ | Cổng local | Công cụ |
|---|---|---|---|
| mcp-data | http://mcp-data:8000/mcp | 28112 | describe_dataset, read_crm, read_erp, query_gold, get_lineage |
| mcp-knowledge | http://mcp-knowledge:8000/mcp | 28113 | search_documents, get_document |
| mcp-actions | http://mcp-actions:8000/mcp | 28114 | create_credit_request |
| research-agent | http://research-agent:8000/ | 28111 | JSON-RPC message/send, tasks/get, tasks/cancel |

Mọi MCP request cần header `Authorization: Bearer <JWT người dùng>`, kể cả initialize/tools/list. Từng tool kiểm lại quyền khi thực thi; middleware trả HTTP 403 trước lời gọi bị cấm. Không truyền role hoặc JWT qua arguments. LiteLLM cần chuyển tiếp JWT đến từng server theo hướng dẫn gateway hiện tại; không thay bằng master/virtual key. Tool output có thể là JSON trong TextContent hoặc structuredContent theo khả năng SDK; client cần đọc cả hai.

`/health` và `/metrics` dành cho healthcheck/Prometheus không cần JWT. Mỗi service có mem_limit 384m, port bind 127.0.0.1, user không phải root, filesystem chỉ đọc, healthcheck, cap_drop ALL.

## Chạy

Từ Ubuntu trong repo:

```bash
python3 -m venv .venv
.venv/bin/pip install -e ./libs/common -r services/tools/requirements-dev.txt
make env
make models
# Cần Postgres đã nạp SQL H1, pipeline, Qdrant và LiteLLM sẵn sàng.
docker compose --profile agents up -d --build mcp-data mcp-knowledge mcp-actions research-agent
make verify-cp4
```

Không dùng `make clean` trên môi trường chung. Với volume H0 cũ, áp dụng SQL H1 theo DATA-HANDOFF trước khi thử ghi. H3 phải được nạp qua DAG tài liệu trước khi thử semantic search. Khóa nội bộ đọc từ `.env`; các service này không đọc `.llm.env`.

## Kiểm thử

`make verify-cp4-local` build image và tạo Postgres 16/Qdrant tạm với port ngẫu nhiên trên loopback; không dùng volume/env dữ liệu chung. Test thực thi 8 lần ghi đồng thời, kiểm SQL privilege, official MCP client gọi container, Qdrant lọc vai trò và ghép chunk. Các test HTTP MockTransport kiểm embedding request qua alias embed và API pipeline; A2A test lifecycle dùng worker giả để không tốn phí LLM. Không thay collection docs môi trường chung.

`make verify-cp4` kiểm tra dịch vụ đang chạy: JWT, discovery, viewer bị từ chối, CRM, Gold, lineage, embedding và tìm tài liệu, agent card/A2A auth. Mặc định không ghi ERP và không gọi chat LLM. Có thể bật từng bước rõ ràng:

```bash
.venv/bin/python scripts/verify-cp4.py --write-account C-1001 --research
```

Lệnh trên tạo một yêu cầu submitted cho khách giả được chỉ định và dùng LLM thật cho research. Không chạy trên dữ liệu thật. `CP4_DATA_URL`, `CP4_KNOWLEDGE_URL`, `CP4_ACTIONS_URL`, `CP4_RESEARCH_URL` cho phép đổi địa chỉ test.

## Quy ước tích hợp

- SQL dùng role agent_app, không UPDATE. INSERT dùng `ON CONFLICT DO NOTHING` rồi SELECT và so nội dung khi replay. Không chỉ target unique idempotency_key: khi nhiều transaction đồng thời, cả primary key suy ra từ key cũng có thể xung đột. Key dùng lại cho nội dung khác bị từ chối.
- requested_vnd số nguyên 1..5 tỷ; key 8..80 ký tự không có khoảng trắng; mã khách C-<số>; trả R-<số> suy ra SHA256 key. Giới hạn kỹ thuật không thay thế xét chính sách và HITL ở backend.
- MCP Actions chỉ kiểm quyền và dữ liệu; CP5 phải interrupt và nhận xác nhận trước khi gọi tool. Backend cũng phải tự kiểm quyền; chưa có Agent API trong nhánh này.
- Tài liệu lọc min_role ngay trong query/scroll Qdrant, kể cả get_document; research đọc như viewer. Ghép nội dung theo chunk_index, search gộp doc_id. Ưu tiên tiêu đề khớp chính xác câu tìm kiếm trong các ứng viên semantic, không hardcode mã tài liệu. Truy vấn embedding tối đa 128 token bằng tokenizer local; quá dài trả lỗi rõ ràng.
- Gold lấy qua pipeline. Khi không có account_id, đọc danh sách ID snapshot serving (tối đa 500), lấy từng facts qua API và xác minh gold_version trước/sau; version thay đổi thì báo thử lại.
- A2A 0.3: agent card công khai, POST / dùng A2A_TOKEN, message/send mặc định blocking; configuration.blocking=false trả task working. Task hoàn thành có artifacts answer/sources, lỗi thành failed, tasks/get đọc trạng thái, tasks/cancel hủy task working. Task lưu bộ nhớ tối đa 256, hết hạn sau một giờ khi đã kết thúc; restart research-agent làm mất task cũ.
- Research dùng JWT role research TTL 120s gọi MCP Knowledge, rồi gọi LiteLLM alias llm với RESEARCH_LLM_KEY để tổng hợp. Không đăng ký hoặc gọi tool ghi.

## Phạm vi bằng chứng

Kết quả kiểm thử local nằm tại `evidence/cp4-local-tests.txt`. Cần kiểm thêm khi ghép: LiteLLM `/mcp` chuyển tiếp JWT, bộ lọc với corpus H3 thật, research dùng model thật, và viewer bị chặn tại Agent API CP5. Những bước đó không được suy ra từ test có dependency giả.

## Kiểm thử kết nối thực tế

Bằng chứng: `evidence/cp4-connected.json` và `evidence/cp4-gemini-chat.json`.

- LiteLLM alias llm gọi `gemini/gemini-3.8-flash` thật và trả HTTP 200.
- CDC/lakehouse công bố Gold cho 208 khách hàng; nạp đủ 43 tài liệu H3 qua alias embed và vLLM 384 chiều.
- Gateway liệt kê 8 tool, chuyển tiếp JWT; viewer đọc CRM nhưng không đọc ERP hoặc tạo yêu cầu. Hai lần gọi cùng key tạo đúng một dòng submitted cho khách hàng giả.
- Sau khi sửa ưu tiên tiêu đề trùng câu hỏi, DOC-CREDIT-03 đứng đầu câu hỏi về người phê duyệt. Kiểm quyền trên H3 thật cho viewer, research, analyst, admin đạt.
- A2A dùng Gemini trả đúng trần 400 triệu / 2 tỷ / 10 tỷ VND, trích DOC-CREDIT-02. Một task đầu thất bại, lần gửi lại hoàn tất; không coi đây là kết quả tải/độ ổn định dài hạn.
- Gateway chạy bằng override local `.work/cp4-connected/compose.override.yaml` và config tại `.work/cp4-connected/litellm/`; file platform gốc chưa sửa. Override test dùng allow_all_keys=true nhưng từng MCP vẫn bắt buộc JWT và kiểm quyền. Khi ghép cấu hình chính thức, giới hạn quyền MCP của virtual key theo service.
- Phân quyền ở Agent API và duyệt người trước khi ghi thuộc CP5, chưa kiểm được trong lượt CP4 này.
