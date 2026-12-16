# Data CP2–CP3 · Phát

## H1 → Thành (đọc trực tiếp từ branch Data)
- Postgres `capstone`, `infra/postgres/init/20-schema.sql`, `30-grants.sql`, `40-publication.sql`.
- `agent_app` đọc CRM/ERP/serving; ghi duy nhất INSERT vào `erp.credit_requests`. Không dùng `ON CONFLICT DO UPDATE` với role này. Khi cần lấy lại yêu cầu đã có: INSERT ... ON CONFLICT (idempotency_key) DO NOTHING, rồi SELECT theo key.
- `cdc` có quyền đọc 3 bảng nguồn và REPLICATION; `ingest` ghi snapshot serving. Không cần key LLM thật để chạy CDC/Gold.
- Init SQL tự chạy trên Postgres volume mới; với volume lab đã có H0 nhưng chưa có bảng, chạy từng file mới với psql quyền admin theo thứ tự 20 → 25 → 30 → 35 → 40. Không xóa volume dùng chung.

## H3 từ Thành, H4 về Thành
- Chép tài liệu H3 theo `docs/CONTRACTS.md` vào `data/docs/`. Không đưa tài liệu thật chứa dữ liệu khách hàng vào repo.
- Qdrant `docs` (384, cosine) có `doc_id`, `min_role`, `category` keyword index. Payload có `title`, `content` (đoạn ≤128 token) và `chunk_index`. Đoạn đầu dùng UUID5 theo doc_id; đoạn sau theo doc_id#n. Khi dựng lại toàn bộ tài liệu, lấy theo doc_id và ghép theo chunk_index.
- API nội bộ `http://pipeline:8000`, cổng máy dev 28116: `/publication`, `/facts/{account_id}`, `/gold/region_summary`, `/tables`, `/lineage/events` theo hợp đồng. Đọc nghiệp vụ luôn từ bản đã publish, không đọc Delta đang tính dở.
- Docs dùng alias `embed` qua LiteLLM với `PIPELINE_LLM_KEY`, không gọi alias chat. Nếu hệ thống vừa khởi động lần đầu, chờ script H0 tạo virtual key rồi chạy DAG lại.
- Chạy DAG sau khi có corpus H3, demo câu “Ai được phê duyệt hạn mức tín dụng?” và xác minh riêng theo role. Không coi fixture smoke là corpus H3.

## H8 → Khánh
- `pipeline` có `/health` và `/metrics` trên obs-net. Dùng `day28_pipeline_bronze_last_run_seconds` làm nhịp Bronze, kể cả lúc không có bản ghi mới. Các metric tên chung giữ nguyên từ `day28_common`.
- 1 worker ghi Delta mặc định; đừng scale writer mà chưa bổ sung khóa phân tán. Kafka CDC offset bám topic/partition. Giữ một partition mỗi topic cho thứ tự theo khóa.
- Bảng serving và metadata publish đổi trong một transaction Postgres. `manifests/latest.json` trên S3 là bản phản chiếu sau commit (không có transaction chung hai hệ); retry bước publish sẽ đồng bộ lại manifest mà không ghi lại serving.
- Dùng project test riêng: `vin-day28-phat`. Script `scripts/verify-data-local.py` thực hiện UPDATE/INSERT/DELETE **dữ liệu giả trong project test này** để chứng minh CDC/phục hồi. Không dùng script đó để test môi trường chung. `scripts/verify-data-docs.py` cũng chỉ chạy trong pipeline của project test, vì nó thay đổi collection docs hiện tại bằng tài liệu giả.

## H4 · Nghiệm thu corpus đã merge

- Corpus từ PR #4: 43 tài liệu. DAG `day28_policy_to_qdrant` đã chạy đủ 4 bước; 6 kiểm tra contract đạt; LiteLLM `embed` trả vector 384 chiều, Qdrant có 43 point. Đoạn dài nhất 92 token. Chạy lại DAG không đổi index.
- Tìm câu “Ai được phê duyệt hạn mức tín dụng?” trong category `credit` trả về `DOC-CREDIT-01` và `DOC-CREDIT-02` trong nhóm đầu. Khi gọi Qdrant từ tool, áp dụng cùng bộ lọc `min_role` cho tìm kiếm lẫn tra cứu theo `doc_id`; dùng role đã xác thực, không dùng role do model gửi. Viewer/research thấy 33 tài liệu, analyst 41, admin 43.
- API trả dữ liệu đã publish: `/publication`, `/facts/C-1001`, `/gold/region_summary` cùng Gold version; `/tables` và lineage tài liệu đã kiểm tra. Kiểm tra luôn `/health`, `/metrics` cho H8. Khởi động test: chờ vLLM và LiteLLM sẵn sàng rồi mới chạy DAG.
- Chạy kiểm tra đọc-only sau DAG: `docker compose exec -T pipeline python - < scripts/verify-data-h4.py` (dùng Compose config của đội). Kết quả mẫu tại `evidence/h4-h3-integration.json`.
- Phạm vi đã nghiệm thu: Data, Airflow, LiteLLM và Qdrant; chưa chạy qua MCP Tools, Agent hay CP7. Thành có thể đổi các mock sang API/Qdrant thật rồi nghiệm thu phần Tools/Agent.
