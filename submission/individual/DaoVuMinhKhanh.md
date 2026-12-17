# Báo cáo cá nhân — Đào Vũ Minh Khánh

GitHub: [iamdvmk](https://github.com/iamdvmk). MSSV: **2A202603878**. Trưởng nhóm, máy chạy bản cuối.

## Công việc đã thực hiện

| Phần | Thay đổi | Commit / PR |
|---|---|---|
| H0 | Khung repo, `docs/CONTRACTS.md` (cổng, mạng, URL, role, virtual key, shape API, payload Qdrant), `libs/common` (JWT HS256, `TOOL_ROLES`, tên metrics, test), `init-env.sh`, compose nhiều `-f` | `aae3bde`, PR #1 |
| CP1 | Postgres + pgvector (DB, role), MinIO + bucket, Qdrant API key, vLLM embedding 384 chiều, LiteLLM (alias `llm`/`embed`, virtual key có `max_budget`), Makefile, `wait-ready`, `verify-cp1` | `99bca84`, PR #1 |
| H6 | sandbox-runner: container tạm `network none`, read-only, cap_drop ALL, user 65534, pids/mem/cpu, tmpfs noexec, timeout, luôn xoá; `verify-sandbox` 19 phép thử | `d0e3cd3`, PR #2 |
| CP6 | Langfuse web/worker + ClickHouse + Redis; Prometheus 10 target, `slo.yaml` (không báo sai khi nhàn rỗi), Grafana 18 panel provisioning, `verify-obs` + chaos | `923af39`, `4e2ccd8`, PR #8, #10 |
| Tích hợp | H5 `mcp_servers` trong LiteLLM; Airflow không pause DAG; bỏ `max_tokens` trùng; `trace_name` agent-chat; temperature 0 + prompt chống bịa số/tự xác nhận | `ce58cf4`, `fff48fa`, `d5cf861`, PR #9–#11 |
| CP7 | `tests/acceptance/run.py`: 10 case, ba nguồn, dữ liệu ngẫu nhiên, kiểm Langfuse + log; `make test-3x` | `d5cf861`, PR #11 |

## Kiểm thử

Lần chạy cuối từ clone mới trên máy trống: `make test-3x` **10/10 ×3**; CP1, sandbox, Langfuse, Prometheus/Grafana (18/18 panel), chaos, CP4, CP5 đều đạt. Xem mục 3–7 của [REPORT](../REPORT.md) và `evidence/`.

## Vấn đề đã xử lý

Chi tiết nguyên nhân gốc ở mục 9 của REPORT (lỗi 1–16): bind mount một file mất trên Docker Desktop/WSL; ClickHouse chỉ nghe localhost khi mount `config.d`; healthcheck sai địa chỉ (IPv6, hostname); vLLM `max-model-len`; DAG bị pause trên máy trống; `max_tokens` trùng với OpenAI; trace mất tên; agent bịa số khi stdout rỗng (truy qua span TOOL trên Langfuse); bí mật lệch do biến shell ưu tiên hơn `.env`.

## Giới hạn

Lineage bị ngập khi hệ nhàn rỗi (đóng băng code trước hạn, chưa sửa); `runc` thay gVisor; `allow_all_keys` cho MCP; chưa nối trace bằng `traceparent`.
