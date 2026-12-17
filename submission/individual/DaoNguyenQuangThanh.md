# Báo cáo cá nhân — Đào Nguyễn Quang Thành

GitHub: [ThanhDao11](https://github.com/ThanhDao11). MSSV: **2A202603754**.

## Công việc đã thực hiện

| Phần | Thay đổi | Commit / PR |
|---|---|---|
| H3 | Tạo 43 tài liệu chính sách giả lập thuộc 7 nhóm, metadata phân quyền, tài liệu prompt injection `DOC-VENDOR-07`; script kiểm tra schema, contract SQL và token | `bd134cc`, PR #4 |
| CP4 | Ba MCP server Data/Knowledge/Actions; JWT/RBAC; đọc CRM/ERP, Gold/lineage, tìm/lấy tài liệu Qdrant; tạo yêu cầu tín dụng idempotent; research agent A2A | `745f0c6`, PR #5 |
| CP5 | Agent API dùng LangChain/LangGraph; checkpoint, quyền sở hữu thread và approval ledger trong Postgres; interrupt/resume, chống ghi trùng và chặn nhiều lệnh ghi; tích hợp MCP qua LiteLLM, sandbox, A2A và hook Langfuse | `3f4889d`, PR #7 |

Mã chính: `services/tools/`, `services/agent/`, `compose.agents.yaml`, `data/docs/`; bộ test trong `tests/cp4/`, `tests/cp5/` và script trong `scripts/`.

## Bàn giao và phối hợp

- H3 cho Phát: corpus và [H3-HANDOFF](../../docs/H3-HANDOFF.md); sau đó kiểm tra đọc API/Qdrant H4 để nối Tools với dữ liệu thật.
- H5 cho Khánh: URL/tên tool ba MCP server trong [CP4-HANDOFF](../../docs/CP4-HANDOFF.md); Khánh cấu hình gateway chung.
- Nhận H6 từ Khánh: kiểm tra sandbox chạy Python, runtime, chặn mạng và dọn container.
- H7/H8 cho Khánh: `/chat`, `/chat/resume`, `/tools/call`, `/threads/{id}`, health/metrics và vận hành trong [CP5-HANDOFF](../../docs/CP5-HANDOFF.md).

## Kiểm thử

| Phạm vi | Kết quả / bằng chứng |
|---|---|
| H3 | 43 tài liệu, chunk dài nhất 92/128 token; [h3-corpus-validation.json](../../evidence/h3-corpus-validation.json) |
| CP4 local | 35 test đạt, có MCP HTTP và Postgres/Qdrant thật trong môi trường test; [cp4-local-tests.txt](../../evidence/cp4-local-tests.txt) |
| CP4 kết nối | [cp4-connected.json](../../evidence/cp4-connected.json), [cp4-gemini-chat.json](../../evidence/cp4-gemini-chat.json) |
| CP5 local | 12 test đạt; API/LangGraph thật, model/MCP giả lập; kiểm checkpoint và approval ledger Postgres qua pool mới; [cp5-local-tests.txt](../../evidence/cp5-local-tests.txt) |
| CP5 kết nối | Smoke CRM/Gold/chính sách, memory sau restart, approval/replay/reject, viewer, sandbox, A2A và injection; [cp5-key-rotation-summary.json](../../evidence/cp5-key-rotation-summary.json), [cp5-connected-all.json](../../evidence/cp5-connected-all.json) |
| H6 | [h6-consumer-check.txt](../../evidence/h6-consumer-check.txt) |

## Vấn đề đã xử lý và giới hạn

- Role Agent chỉ có INSERT: dùng INSERT bỏ qua xung đột rồi SELECT và kiểm nội dung replay; xử lý cả xung đột khóa chính/idempotency khi gọi đồng thời.
- Lọc quyền ngay trong Qdrant cho search và lấy theo mã, ghép chunk đúng thứ tự.
- Chặn gọi action qua `/tools/call` để tránh bỏ qua approval; chỉ ghi sau resume hợp lệ và trả kết quả tool thật.
- Gemini từng timeout/giới hạn dịch vụ; smoke sau xoay key dùng model tạm qua gateway override local. Kết quả không chứng minh mọi model hoặc cấu hình gateway chung đều đạt.
- Hook Langfuse có trong CP5; sửa tên trace, prompt/temperature sau đó và triển khai CP6/runner CP7 do Khánh thực hiện.
