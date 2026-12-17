# MKGroup · Capstone Day 28 · Trợ lý dữ liệu nội bộ

Nền tảng trợ lý dữ liệu nội bộ chạy bằng Docker Compose trên laptop: CDC từ CRM/ERP → lakehouse (Bronze/Silver/Gold) → agent có duyệt người, phân quyền 2 lớp qua MCP, sandbox Python, research agent A2A, quan sát bằng Prometheus/Grafana/Langfuse.

Đặc tả gốc: [docs/](docs/) · hợp đồng nội bộ nhóm: [docs/CONTRACTS.md](docs/CONTRACTS.md) · báo cáo: [submission/REPORT.md](submission/REPORT.md)

## Chạy từ máy trống

Yêu cầu: Linux hoặc Windows + WSL2 (clone trong `~/`, không ở `/mnt/c`), Docker Compose ≥ 2.20, ≥ 12 GiB RAM cấp cho Docker, ~40 GiB đĩa, `make`, `curl`, `jq`, `openssl`, `python3`.

```bash
git clone https://github.com/iamdvmk/K5-Track2-DAY28-MKGroup-Capstone-Lab.git && cd K5-Track2-DAY28-MKGroup-Capstone-Lab
printf 'LLM_API_KEY=<key của bạn>\nLLM_MODEL=openai/gpt-4o-mini\n' > .llm.env && chmod 600 .llm.env
make up          # sinh .env, tải mô hình embedding, dựng 22 container, chờ healthy, đăng ký virtual key (~10 phút lần đầu)
make test        # 10 case chấp nhận, thoát mã ≠ 0 nếu có case rớt
```

> Không chạy `set -a; . ./.env` trong shell dùng để `make up`: Docker Compose ưu tiên biến môi trường của shell hơn file `.env`, container sẽ nhận bí mật khác với `.env`.

Đổi nhà cung cấp/model: sửa `LLM_MODEL` (tiền tố LiteLLM, vd `openai/gpt-4.1-mini`, `anthropic/claude-haiku-4-5`, `openrouter/...`) rồi `docker compose up -d --force-recreate litellm`.

| Lệnh | Việc |
|---|---|
| `make status` | Trạng thái container |
| `make test-3x` | Chạy `make test` 3 lần liên tiếp (evidence CP7) |
| `make verify` | Tự kiểm CP1, sandbox, Langfuse, Prometheus/Grafana |
| `make verify-obs-chaos` | Tắt pipeline → `ScrapeDown` firing → bật lại → hết |
| `make stop` / `make clean` | Dừng / xoá sạch volume (thử "máy trống") |

## Cổng (chỉ bind 127.0.0.1)

| Cổng | Service | Ghi chú |
|---|---|---|
| 28101 | agent-api | `/auth/login`, `/chat`, `/chat/resume`, `/tools/call`, `/threads/{id}` |
| 28102 | Airflow webserver | xem DAG bằng CLI: `docker compose exec airflow-scheduler airflow dags list` |
| 28103 / 28104 | MinIO API / console | `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` trong `.env` |
| 28105 | Grafana | `admin` / `GRAFANA_ADMIN_PASSWORD` trong `.env`, thư mục dashboard **Day28** |
| 28106 | Prometheus | `/targets`, `/alerts` |
| 28107 | Qdrant | header `api-key: $QDRANT_API_KEY` |
| 28108 | LiteLLM | alias `llm`, `embed`, gateway `/mcp` |
| 28109 | Langfuse | `admin@day28.local` / `LANGFUSE_ADMIN_PASSWORD`, project `day28-capstone` |
| 28111 | research-agent (A2A) | card công khai `/.well-known/agent-card.json` |
| 28112–28114 | mcp-data / mcp-knowledge / mcp-actions | `/mcp`, cần JWT |
| 28115 | Debezium Connect | |
| 28116 | pipeline | API đọc Gold, cần `PIPELINE_TOKEN` |

Người dùng thử: `analyst` / `ANALYST_PASSWORD`, `viewer` / `VIEWER_PASSWORD` (trong `.env`).

## Thành viên

| Thành viên | Vai |
|---|---|
| Đào Vũ Minh Khánh (`iamdvmk`) | Trưởng nhóm · Platform (compose, secret/env, Makefile) · LiteLLM + embedding · sandbox-runner · Observability (Prometheus, SLO, Grafana, Langfuse) · tích hợp, `make test`, báo cáo |
| Trương Đức Phát (`trdphat`) | Data: Postgres schema, seed, Debezium/Kafka, pipeline Bronze/Silver/Gold, contract, lineage, Airflow, Qdrant |
| Đào Nguyễn Quang Thành (`ThanhDao11`) | Gateway/Tools: JWT/RBAC, 3 MCP server, A2A research agent · Agent: agent-api, bộ nhớ, duyệt người, prompt |

Chi tiết đóng góp: [TEAM.md](TEAM.md) · báo cáo cá nhân: [submission/individual/](submission/individual/) · tài liệu bàn giao: [docs/DATA-HANDOFF.md](docs/DATA-HANDOFF.md) · [docs/CP4-HANDOFF.md](docs/CP4-HANDOFF.md) · [docs/CP5-HANDOFF.md](docs/CP5-HANDOFF.md)
