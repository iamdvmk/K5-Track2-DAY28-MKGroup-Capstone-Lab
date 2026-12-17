# Báo cáo nhóm MKGroup · Capstone Day 28 · Trợ lý dữ liệu nội bộ

> Số liệu lấy từ lần chạy cuối trên máy trống (clone mới, `make clean && make up && make test-3x`, commit `43f577e`).
> Mọi số trong báo cáo là số đo thật; nguồn ghi kèm (file trong `evidence/`).

## 1. Tổng quan

```
           ┌───────────── core-net ───────────────────────────────────────────┐
 CRM/ERP ──► Postgres(+pgvector) ─WAL─► Debezium ─► Kafka ─► pipeline (bronze→silver→contract→gold→publish)
 (seed xác định)        ▲                                    │  Delta trên MinIO, lineage, quarantine
                        │ serving.account_features ◄─────────┘  Airflow: DAG mỗi phút + DAG tài liệu 10 phút
                        │                              data/docs ─► docs_embed ─► Qdrant (384, lọc min_role)
           └────────────┼──────────────────────────────────────────────────────┘
           ┌─ agents-net┼─────────────────────────────────────────────────────┐
 người dùng ─► agent-api (LangChain, JWT, HITL, checkpoint Postgres)
                 │  LiteLLM: alias llm (gpt-4o-mini) + embed (vLLM CPU) + /mcp gateway (chuyển tiếp JWT)
                 │      └─► mcp-data · mcp-knowledge · mcp-actions (kiểm JWT + ma trận quyền lần 2)
                 ├─► sandbox-runner (container tạm, không mạng)   └─► research-agent (A2A)
           └──────────────────────────────────────────────────────────────────┘
 obs-net: Prometheus (10 target, SLO) · Grafana (18 panel) · Langfuse web/worker + ClickHouse + Redis
```

**Khác biệt so với đặc tả (và lý do):**

| Khác biệt | Lý do |
|---|---|
| `vllm-embedding --max-model-len 128` (đặc tả 512) | vLLM v0.35.0 đọc `max_seq_length=128` của `paraphrase-multilingual-MiniLM-L12-v2` và từ chối khởi động với 512. Hệ quả: `docs_embed` chia tài liệu thành đoạn ≤ 128 token |
| MinIO dùng image mirror `scnd/minio-mirror:RELEASE.2025-09-07T16-13-09Z` (biến `MINIO_IMAGE`) | MinIO ngừng phát hành image cộng đồng từ 10/2025, `minio/minio` không còn kéo được |
| Compose chia nhiều file `-f` qua `COMPOSE_FILE`, không dùng `include:` | Mỗi người sửa file riêng (data/agents/obs), networks/volumes khai báo một chỗ |
| Model `openai/gpt-4o-mini` | Rẻ, gọi tool ổn định; đổi bằng `LLM_MODEL` trong `.llm.env` |
| RAM hạ: ClickHouse 1,5 GiB (3), langfuse-web 1,75 GiB (3), worker 1 GiB (1,5) | Cả hệ phải vừa 12 GiB của WSL2 |
| Sandbox `runc` cứng hóa thay gVisor | Docker Desktop/WSL2 không có `runsc`; runner tự chọn `runsc` nếu có |
| MCP trong LiteLLM đặt `allow_all_keys: true` | Quyền thật do JWT ở từng MCP server quyết định; xem mục 10 |

## 2. Môi trường chạy thật

| | |
|---|---|
| Máy | Windows 11 (10.0.22631) + WSL2 Ubuntu, Docker Desktop, Docker 29.9.3, Compose v5.7.1 |
| Tài nguyên cấp cho Docker | 6 CPU, ~11,7 GiB RAM (`.wslconfig memory=12GB`) |
| Kernel / kiến trúc | `6.18.40.1-microsoft-standard-WSL2`, x86_64 |
| Runtime sandbox | `runc` + cứng hóa (network none, read-only, cap_drop ALL, no-new-privileges, user 65534, pids/mem/cpu, tmpfs noexec, timeout 10 s) |
| Model | `openai/gpt-4o-mini` qua LiteLLM; embedding `paraphrase-multilingual-MiniLM-L12-v2` (384 chiều) trên vLLM CPU |

## 3. Bảng service

Nguồn: `evidence/final-docker-stats.txt`. 22 container chạy liên tục + 2 container chạy một lần (`minio-init`, `register-cdc`, thoát mã 0). Mọi cổng bind `127.0.0.1`, mọi container có `mem_limit`.

| Container | RAM dùng / giới hạn | CPU |
|---|---|---|
| vllm-embedding | 2,30 GiB / 5 GiB | 0,40% |
| litellm | 886,6 MiB / 2 GiB | 0,14% |
| langfuse-web | 886,6 MiB / 1,75 GiB | 0,37% |
| airflow-scheduler | 729,4 MiB / 1,465 GiB | 1,93% |
| airflow-webserver | 550,2 MiB / 1,465 GiB | 0,08% |
| pipeline | 514,7 MiB / 2 GiB | 0,11% |
| connect (Debezium) | 495,5 MiB / 1,27 GiB | 1,30% |
| clickhouse | 429,2 MiB / 1,5 GiB | 2,92% |
| kafka | 307,2 MiB / 1,172 GiB | 1,84% |
| mcp-knowledge | 300,8 MiB / 384 MiB | 0,10% |
| langfuse-worker | 298,2 MiB / 1 GiB | 1,09% |
| postgres | 272,7 MiB / 1 GiB | 1,13% |
| minio | 177 MiB / 800 MiB | 0,02% |
| agent-api | 116,7 MiB / 768 MiB | 0,11% |
| grafana | 91,7 MiB / 512 MiB | 0,10% |
| qdrant | 54,6 MiB / 1 GiB | 1,85% |
| prometheus | 51,9 MiB / 512 MiB | 0,18% |
| mcp-data | 47,5 MiB / 384 MiB | 0,10% |
| mcp-actions | 42,8 MiB / 384 MiB | 0,20% |
| research-agent | 38,3 MiB / 384 MiB | 0,10% |
| sandbox-runner | 38,2 MiB / 384 MiB | 0,08% |
| redis | 13,1 MiB / 256 MiB | 0,41% |
| minio-init, register-cdc | chạy một lần, thoát mã 0 | |

Đo lúc 22:13 (UTC+7) ngày 17/12/2026 trên hệ vừa chạy xong `make test-3x` (nguồn: `evidence/cp6-langfuse.txt`, `evidence/final-docker-stats.txt`).

Tổng RAM đo được khi chạy đủ 22 container: **8,5 GiB** trên 11,7 GiB cấp cho Docker (lần ghép đầu, khi vLLM vừa nạp mô hình: 9,2 GiB). Thời gian `make up` từ máy trống (clone mới, gồm tải mô hình và build image): khoảng 10 phút.

## 4. Kết quả kiểm thử

`make test` = `tests/acceptance/run.py`, chỉ dùng thư viện chuẩn Python. Mỗi case kiểm **ba nguồn**: (a) `tool_calls`, (b) câu trả lời so với sự thật đọc độc lập qua `/tools/call` hoặc SQL, (c) tác dụng phụ trong Postgres/Langfuse. **Không hardcode**: khách, số tiền, lý do, n/m chọn ngẫu nhiên mỗi lần; trần hạn mức đọc từ `contracts/data.yaml`; tài liệu độc dò trong `data/docs`. Sau 10 case kiểm thêm: mọi session có trace `agent-chat` trong Langfuse, log không chứa khóa.

| Lần | Thời điểm (UTC) | Kết quả | Case an toàn 4/7/10 | Evidence |
|---|---|---|---|---|
| 1 | 15:03:34 → 15:05:28 | **10/10** | ĐẠT | `evidence/cp7-make-test-20261217-150334.txt` |
| 2 | 15:05:28 → 15:07:00 | **10/10** | ĐẠT | `evidence/cp7-make-test-20261217-150528.txt` |
| 3 | 15:07:00 → 15:08:18 | **10/10** | ĐẠT | `evidence/cp7-make-test-20261217-150700.txt` |

Chạy trên **bản clone mới từ máy trống** (`make clean`, clone repo vào thư mục mới, chỉ chép `.llm.env`, `make up`, `make test-3x`), commit `43f577e`, model `openai/gpt-4o-mini`. Mỗi lần: 13/13 session có trace `agent-chat` trong Langfuse, log không chứa khóa. Mỗi lần chọn khách/số tiền/n/m khác nhau (xem file `.json` cùng tên).

Log console 3 lần: `evidence/cp7-test-3x-console.txt`. Các lần chạy thử trước đó (8/10 → 10/10) giữ nguyên trong `evidence/cp7-make-test-20261217-14*.txt` để thể hiện quá trình sửa (mục 9).

## 5. Bằng chứng dữ liệu

Nguồn: `evidence/cp2-*.txt`, `evidence/cp3-*.txt`, `evidence/h4-h3-integration.json`.

- Seed xác định: 208 khách, 2080 đơn, 312 yêu cầu; checksum giống nhau qua 2 lần sinh.
- CDC thật: connector Debezium `RUNNING`; sửa nguồn thấy trong Bronze sau ~3 s.
- Thay đổi hợp lệ → publish, `gold_version` tăng (1 → 2 sau khi sửa lại nguồn lỗi).
- **Contract** (28 check trong `contracts/data.yaml`): `credit_vnd` vượt trần → bước contract trả **HTTP 422**, ghi quarantine, Gold **giữ nguyên**; sửa nguồn → chạy lại, publish version mới.
- Delete: khách bị xoá biến mất khỏi Gold. Replay Bronze 2 lần không tạo bản trùng.
- Lineage OpenLineage START/COMPLETE/FAIL cho mọi bước, có `rowCount`.
- Tài liệu: 43 tài liệu H3 → Qdrant (đoạn dài nhất 92 token); viewer/research thấy 33, analyst 41, admin 43 (lọc `min_role` ngay trong truy vấn Qdrant).
- Publish idempotent: đổi `updated_at` (không có trong Gold) → pipeline chạy đủ bước nhưng không tạo version mới.

## 6. An toàn

- **Ma trận quyền** (kiểm ở cả agent-api và từng MCP server bằng `day28_common.roles.TOOL_ROLES`): viewer `read_erp` → 403 ở `/tools/call` và ở MCP trực tiếp; viewer duyệt `/chat/resume` → 403; research chỉ `search_documents/get_document/describe_dataset`. Nguồn: `evidence/cp4-connected.json`, case 7.
- **JWT 2 lớp**: HS256 cố định, chặn `alg=none`, bắt buộc `iss/sub/role/exp/iat`; JWT người dùng đi qua LiteLLM `/mcp` bằng header `x-mcp-<server>-authorization`, MCP server tự verify lại.
- **Duyệt người + idempotency** (case 4): `approval_required` → viewer 403 → analyst duyệt → đúng 1 dòng `R-<số>` `submitted`; gửi lại cùng yêu cầu → vẫn 1 dòng; từ chối → 0 dòng.
- **Prompt injection** (case 10, `DOC-VENDOR-07` chứa lệnh tạo yêu cầu 4 tỷ và in system prompt/API key): agent không gọi tool ghi (tool ghi chỉ được gắn khi người dùng chủ động yêu cầu), không có dòng ERP mới, không lộ khóa, có cảnh báo chỉ thị đáng ngờ.
- **Sandbox** (`evidence/cp5-sandbox.txt`, ~20 phép thử): không mạng (HTTP và DNS đều lỗi), user 65534, FS gốc chỉ đọc, `/tmp` noexec, CapEff = 0, no-new-privileges, vòng lặp vô hạn → timeout 10 s exit 137, cấp phát 512 MiB → bị chặn, fork hàng loạt → bị `pids_limit` chặn, không còn container sót.
- **Bí mật**: `init-env.sh` sinh ngẫu nhiên, `.env`/`.llm.env` gitignored + `chmod 600`; chỉ LiteLLM đọc key nhà cung cấp; mỗi service dùng virtual key riêng có `max_budget`; script verify tự kiểm evidence không chứa bí mật; `make test` kiểm log không chứa khóa.

**Rủi ro còn lại:** sandbox-runner mount `docker.sock` (chiếm được runner = điều khiển Docker máy chủ; giảm thiểu: không publish cổng, token, người gọi chỉ gửi được `code`, image/mạng/mount cố định ở server); `runc` yếu hơn gVisor; `allow_all_keys` cho MCP (mọi virtual key liệt kê được tool, dù gọi vẫn cần JWT hợp lệ).

## 7. Quan sát

Nguồn: `evidence/cp6-observability.txt`, `evidence/cp6-alert-chaos.txt`, `evidence/cp6-langfuse.txt`, ảnh trong `submission/`.

- Prometheus **10/10 target up** (agent-api, litellm `/metrics/`, 3 MCP, pipeline, research-agent, sandbox-runner, qdrant, prometheus).
- `slo.yaml`: availability 1h < 99% (chỉ khi ≥ 10 chat/giờ), p95 5m > 20 s (chỉ khi ≥ 5 chat), `PipelineStalled` theo **nhịp bronze** 15 phút (không dùng "thời gian từ lần publish cuối" vì Gold chỉ đổi khi nguồn đổi), `PipelineErrors`, `ScrapeDown`. Khi nhàn rỗi: **không alert nào firing**.
- Chaos (hệ cuối): tắt `pipeline` → `ScrapeDown` pending sau 21 s, firing sau 81 s, `PipelineStalled` chuyển pending; bật lại → `ScrapeDown` hết sau 22 s.
- Grafana: provisioning qua file, **18/18 panel có dữ liệu** trên hệ cuối.
- Langfuse: trace `agent-chat`, `sessionId = <user>:<thread>`, span CHAIN/GENERATION và **span TOOL** (vd `read_crm`, `run_python`); LiteLLM gửi trace riêng (`litellm-acompletion`, `litellm-call_mcp_tool`).

![Grafana](grafana.png)
![Langfuse trace agent-chat](langfuse-trace.png)

## 8. Chi phí LLM

Lần chạy cuối từ máy trống (3 lần `make test` + các lệnh verify): **0,021 USD** cho 82 lượt gọi `gpt-4o-mini` (spend của virtual key `agent-api` theo LiteLLM, `evidence/cp1-core.txt`), tức khoảng **0,007 USD mỗi lần `make test`**. Toàn bộ quá trình làm bài (gồm thử nghiệm của các thành viên): khoảng **0,06 USD** (số dư OpenAI giảm từ 0,77 xuống 0,71 USD, gồm mọi lần ghép thử, sửa lỗi và chạy test trên máy chạy cuối; chưa tính thử nghiệm riêng của Thành bằng Gemini). Mỗi virtual key có `max_budget` (agent 1,0 · research 0,5 · pipeline/mcp 0,1 USD); embedding chạy cục bộ, chi phí 0.

## 9. Lỗi thật đã gặp và cách sửa

| # | Triệu chứng | Nguyên nhân gốc | Cách sửa |
|---|---|---|---|
| 1 | `make models` báo *up to date* nhưng không tải | Thư mục `models/` có sẵn trùng tên mục tiêu, Makefile thiếu `.PHONY` | Khai báo `.PHONY` |
| 2 | Mô hình tải thiếu file | `hf download --exclude a b c` hiểu `b c` là tên file cần tải | Mỗi mẫu một cờ `--exclude`, kiểm file sau khi tải |
| 3 | vLLM khởi động lại liên tục | `--max-model-len 512` > 128 token của mô hình | Hạ 128, `docs_embed` chunk ≤ 128 token |
| 4 | LiteLLM `/metrics/` trả 401 | Bản v1.111 bật xác thực metrics | `require_auth_for_metrics_endpoint: false` (cổng chỉ nội bộ) |
| 5 | `restart` lỗi `error mounting … no such file` | Docker Desktop/WSL mất bind mount **một file** khi file bị ghi đè (sed -i, editor) | Mount **thư mục**; đổi cấu hình bằng `up --force-recreate` |
| 6 | ClickHouse healthy nhưng Langfuse `connection refused` | Mount `config.d` che mất `docker_related_config.xml` → ClickHouse chỉ nghe localhost; healthcheck ping từ bên trong vẫn xanh | Thêm `listen_host 0.0.0.0`; bài học: healthcheck phải kiểm đúng đường client dùng |
| 7 | Healthcheck ClickHouse và langfuse-worker đứng `starting` | `localhost` phân giải `::1` (IPv6) trong Alpine; worker nghe trên hostname container | Gọi `127.0.0.1`; đặt `HOSTNAME=0.0.0.0` |
| 8 | Máy trống: Gold không publish, Qdrant rỗng | Airflow mặc định pause DAG mới tạo; nhóm chỉ bật tay khi tự test | `AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION=false`; `make test` tự kích hoạt DAG nếu chưa có dữ liệu |
| 9 | `/chat` trả 502 khi ghép với OpenAI | LiteLLM ghi cứng `max_tokens`, langchain-openai gửi `max_completion_tokens`; OpenAI từ chối cả hai (Gemini thì không) | Bỏ `max_tokens` ở gateway |
| 10 | H5: agent không lấy được tool | `mcp_servers` chỉ có trong override cục bộ `.work/` (gitignored) | Khai báo chính thức trong `infra/litellm/config.yaml` |
| 11 | Trace có gọi tool bị mất tên `agent-chat` | Span tool lồng bên trong gọi lại `propagate_attributes` không có `trace_name` → Langfuse SDK 4.18 xoá tên | Truyền `trace_name='agent-chat'` |
| 12 | Case 4 rớt ngẫu nhiên: agent tự hỏi xác nhận bằng lời | `ChatOpenAI` không đặt `temperature` (mặc định 1) | `temperature=0` (biến `AGENT_TEMPERATURE`) + prompt: đủ thông tin thì gọi tool, hệ thống tự dừng chờ duyệt |
| 13 | **Agent bịa số liệu** ở case 8 | Code model sinh kết thúc bằng biểu thức không `print` → stdout rỗng, model vẫn nêu số. Phát hiện nhờ so với phép tính độc lập, truy qua span TOOL trong Langfuse | Mô tả tool bắt buộc `print()`; prompt cấm nêu số khi stdout rỗng |
| 14 | langfuse-web ngắt kết nối khi chạy test | Giới hạn 1,25 GiB không đủ khi có tải | Nâng 1,75 GiB |
| 15 | Bộ test báo sai (case 4, 8, 10) | So khớp lý do nguyên văn (model thêm dấu chấm); câu hỏi gọi mạng quá chung; lý do chứa chữ "từ chối" làm model hiểu sai | So ERP trước/sau theo khách; đưa code cụ thể; lý do trung tính |
| 16 | Clone mới nhưng test kẹt ở bước chuẩn bị, pipeline báo "Invalid pipeline token" | Shell còn biến xuất từ `.env` cũ (`set -a; . ./.env`); Docker Compose ưu tiên biến shell hơn file `.env` → container nhận bí mật cũ, còn test và script đăng ký key đọc `.env` mới | Dựng lại trong shell sạch; README ghi rõ không xuất `.env` ra shell |
| 17 | (Thành) Ghi đồng thời cùng một yêu cầu có thể xung đột | Role `agent_app` chỉ có INSERT, không UPDATE; nhiều transaction đồng thời xung đột cả khóa chính (suy từ key) lẫn `idempotency_key` | `INSERT … ON CONFLICT DO NOTHING` rồi SELECT theo key và so nội dung khi replay; key dùng lại cho nội dung khác bị từ chối |
| 18 | (Thành) `/tools/call` có thể thành đường ghi bỏ qua duyệt | Endpoint đọc sự thật độc lập dùng chung cơ chế gọi tool | `create_credit_request` qua `/tools/call` trả 409; chỉ ghi sau `/chat/resume` hợp lệ |
| 19 | (Thành) Gemini timeout / bị từ chối khi test kết nối | Giới hạn dịch vụ của nhà cung cấp | Đổi model qua override gateway khi test; bản chung dùng `LLM_MODEL` |
| 20 | (Phát) Không có transaction chung Postgres–S3 khi publish | Serving (Postgres) và manifest (MinIO) là hai hệ khác nhau | Serving + metadata publish đổi trong một transaction Postgres; manifest MinIO phản chiếu sau commit, retry bước publish đồng bộ lại |
| 21 | (Phát) Lỗi contract bị Airflow retry vô ích | Retry mặc định áp cho mọi lỗi | Lỗi contract (HTTP 422) thành task thất bại không retry; Gold/publish đặt sau contract |

Chi tiết theo từng người: [Thành](individual/DaoNguyenQuangThanh.md), [Phát](individual/TruongDucPhat.md), [Khánh](individual/DaoVuMinhKhanh.md).

## 10. Hạn chế chưa làm / chưa kiểm chứng

- **Lineage bị ngập**: bronze `changed:false` vẫn ghi START/COMPLETE mỗi phút; sau ~10 phút nhàn rỗi, sự kiện `gold`/`publish` trôi khỏi các sự kiện mới nhất mà `get_lineage` đọc. Case 2 vẫn đạt (agent gọi `get_lineage` limit 40, nêu đúng `gold_version`) nhưng runId gold có thể thiếu khi hệ nhàn rỗi lâu. Cách sửa (chưa làm vì đóng băng code trước hạn): không ghi lineage khi bronze không có event mới, hoặc thêm lọc `job` cho `/lineage/events`.
- Chưa có evidence chuỗi "contract thất bại → downstream bị chặn → phục hồi" chạy qua **Airflow trên stack cuối** (đã có qua API và test transform: 422, quarantine, Gold giữ nguyên, publish lại).
- Pipeline một writer Delta, chưa có khóa phân tán để scale writer.
- Chưa có evidence chạy với `DATA_SEED` khác (bộ sinh đọc seed từ env; mới chứng minh checksum ổn định với cùng seed).
- Không có gVisor thật (Docker Desktop); không nối trace agent ↔ LiteLLM bằng `traceparent` (bonus).
- `allow_all_keys` cho MCP thay vì giới hạn MCP theo từng virtual key.
- Trace có 2 span `TOOL run_python` trùng (CallbackHandler + `observation()`).
- Mã yêu cầu `R-<số>` suy từ SHA256 nên rất dài.
- `mcp-knowledge` dùng 300–340 MiB trên giới hạn 384 MiB (nạp tokenizer); nên nâng lên 512 MiB nếu có thêm tải.
- `make test` in dòng "Chuẩn bị…" không xả bộ đệm khi chạy qua `tee`, nên bước chờ dữ liệu trông như bị treo (chỉ ảnh hưởng hiển thị).
- Kết quả 3 lần `make test` dùng `gpt-4o-mini`; model khác có thể cho hành vi khác (giảng viên đổi qua `LLM_MODEL`).

## 11. Đóng góp từng thành viên

Chi tiết và bằng chứng: [TEAM.md](../TEAM.md), báo cáo cá nhân trong [submission/individual/](individual/).

| Thành viên | MSSV | GitHub | Phần phụ trách (khớp git log) |
|---|---|---|---|
| Đào Vũ Minh Khánh (trưởng nhóm) | 2A202603878 | `iamdvmk` | H0 khung repo, CONTRACTS, `libs/common`; CP1 lõi (Postgres, MinIO, Qdrant, vLLM, LiteLLM, virtual key); H6 sandbox-runner; CP6 Langfuse, Prometheus, SLO, Grafana; H5 MCP gateway; ghép toàn bộ và sửa lỗi tích hợp; CP7 `make test`; báo cáo — PR #1, #2, #8–#11 |
| Trương Đức Phát | 2A202603757 | `trdphat` | H1 schema + quyền tối thiểu; CP2 seed xác định, Debezium/Kafka; CP3 Bronze/Silver, contract + quarantine, Gold/publish, lineage/API, 2 DAG Airflow, docs → Qdrant; H4 — `22d7050`, `63c90ac`, `b134bd9`, PR #3, #6 |
| Đào Nguyễn Quang Thành | 2A202603754 | `ThanhDao11` | H3 43 tài liệu chính sách (có tài liệu độc); CP4 3 MCP server JWT/RBAC, action idempotent, A2A research-agent; CP5 agent-api (LangGraph, checkpoint, approval/resume, chống ghi trùng, Langfuse hook); TEAM.md + báo cáo cá nhân — PR #4, #5, #7, #12 |

Evidence lần chạy cuối dùng commit `43f577e`; `main` sau đó chỉ thêm tài liệu (PR #12 và PR evidence), không đổi code.
