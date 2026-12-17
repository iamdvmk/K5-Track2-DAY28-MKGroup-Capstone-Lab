# TEAM

| Họ tên | MSSV | GitHub | Vai chính | Vai phụ |
|---|---|---|---|---|
| Đào Vũ Minh Khánh | 2A202603878 | [iamdvmk](https://github.com/iamdvmk) | Platform, Observability | Tích hợp/Báo cáo; Gateway/Tools (LiteLLM); Agent (sandbox-runner) |
| Trương Đức Phát | 2A202603757 | [trdphat](https://github.com/trdphat) | Data | Observability (health/metrics pipeline); Tích hợp/Báo cáo (dữ liệu và tài liệu) |
| Đào Nguyễn Quang Thành | 2A202603754 | [ThanhDao11](https://github.com/ThanhDao11) | Gateway/Tools, Agent | Data (corpus chính sách); Observability (health/metrics, hook trace); Tích hợp/Báo cáo (Tools/Agent) |

Phạm vi các vai:

- **Platform**: compose, mạng, volume, healthcheck, `make up`, secret/env.
- **Data**: Postgres, dữ liệu mẫu, Debezium, Kafka, Airflow, Delta, contract, lineage, Qdrant.
- **Gateway/Tools**: LiteLLM, JWT/RBAC, 3 MCP server, A2A research agent.
- **Agent**: Agent API, bộ nhớ, duyệt người, idempotency, prompt, sandbox-runner.
- **Observability**: Prometheus, SLO, Grafana, Langfuse, bộ test chấp nhận.
- **Tích hợp/Báo cáo**: `make up`/`make test`, báo cáo, demo.

## Đóng góp đã thực hiện

Bảng dưới đây tóm tắt phần triển khai và hỗ trợ tích hợp của từng thành viên. Bằng chứng kiểm thử và giới hạn được trình bày trong báo cáo cá nhân và thư mục `evidence/`.

| Thành viên | Công việc theo vai | Commit / PR tiêu biểu | Báo cáo cá nhân |
|---|---|---|---|
| Khánh | **Platform**: khung Compose, mạng, volume, healthcheck và cấu hình môi trường. **Observability**: Langfuse, Prometheus, SLO, Grafana, kiểm thử chaos và bộ test chấp nhận. **Gateway/Tools**: tích hợp MCP qua LiteLLM. **Agent**: sandbox-runner, chỉnh trace/prompt/temperature khi tích hợp. **Tích hợp/Báo cáo**: ghép cấu hình và kiểm tra hệ thống chung | PR #1, PR #2; `923af39`, `ce58cf4`, `fff48fa`, `4e2ccd8`, `d5cf861` | Khánh tự bổ sung |
| Phát | **Data**: schema/grants, bộ sinh dữ liệu, Debezium/Kafka, Bronze/Silver, contract/quarantine, Gold/publish, lineage/API, DAG Airflow, embedding/Qdrant và tích hợp corpus chính sách. **Observability**: health/metrics và heartbeat pipeline. **Tích hợp/Báo cáo**: hướng dẫn vận hành và bằng chứng dữ liệu | `22d7050`, `63c90ac`, `b134bd9` | [Phát](submission/individual/TruongDucPhat.md) |
| Thành | **Gateway/Tools**: ba MCP server JWT/RBAC, Gold/lineage, Qdrant, action idempotent và A2A. **Agent**: API, bộ nhớ Postgres, approval/resume, chống ghi trùng, tích hợp sandbox. **Data**: 43 tài liệu chính sách giả lập và kiểm tra corpus. **Observability**: health/metrics, hook Langfuse. **Tích hợp/Báo cáo**: kiểm tra kết nối và tài liệu bàn giao Tools/Agent | `bd134cc`, `745f0c6`, `3f4889d` | [Thành](submission/individual/DaoNguyenQuangThanh.md) |
