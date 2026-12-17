# Báo cáo cá nhân — Trương Đức Phát

GitHub: [trdphat](https://github.com/trdphat). MSSV: **2A202603757**.

## Công việc đã thực hiện

| Phần | Thay đổi | Commit |
|---|---|---|
| H1 | Schema CRM/ERP/serving; CHECK/FK/idempotency unique; GRANT quyền tối thiểu; publication CDC | `22d7050` |
| CP2 | Sinh dữ liệu xác định theo seed; Postgres, Kafka KRaft, Debezium, đăng ký connector; snapshot và CDC | `63c90ac` |
| CP3 | Bronze/Silver, contract YAML, quarantine, Gold/publish, Delta/MinIO, lineage; API đọc bản đã publish; hai DAG Airflow và ingest tài liệu vào Qdrant qua LiteLLM embedding | `63c90ac` |
| H4 | Nghiệm thu corpus H3 sau merge: API, embedding/chunk, quyền role và chạy lại DAG | `b134bd9`, PR #6 |

Mã chính: `services/pipeline/`, `data/generator/`, `airflow/dags/`, `infra/postgres/init/`, `contracts/data.yaml`, `compose.data.yaml`. Bàn giao tại [DATA-HANDOFF](../../docs/DATA-HANDOFF.md).

## Kiểm thử và kết quả

- Snapshot: 208 khách, 2.080 đơn, 312 yêu cầu; tổng 2.602 dòng Bronze. CDC update xuất hiện sau 3,04 giây trong lần đo.
- Contract vượt trần trả HTTP 422, có quarantine và Gold không đổi; sửa nguồn rồi publish version 2.
- Delete được phản ánh; replay Bronze không đổi; có lineage START/COMPLETE/FAIL; kiểm manifest, metric và bearer gate.
- Có bằng chứng import/chạy DAG Airflow smoke và test transform.
- H4: 43 tài liệu/43 point, embedding 384 chiều, chunk dài nhất 92 token, 6 kiểm tra contract đạt; chạy lại không đổi index. Viewer/research thấy 33 tài liệu, analyst 41, admin 43.

Bằng chứng: [cp2-cp3-data-local.txt](../../evidence/cp2-cp3-data-local.txt), [cp3-airflow-dag-smoke-local.txt](../../evidence/cp3-airflow-dag-smoke-local.txt), [cp3-transform-tests-local.txt](../../evidence/cp3-transform-tests-local.txt), [h4-h3-integration.json](../../evidence/h4-h3-integration.json).

## Bàn giao và quyết định vận hành

- H1 cho Thành: schema/grants để Tools đọc nguồn và chỉ INSERT `erp.credit_requests`.
- Nhận corpus H3 của Thành; H4 trả API publication/facts/region summary/tables/lineage và Qdrant thật cho Tools/Agent.
- H8 cho Khánh: `/health`, `/metrics`, heartbeat `day28_pipeline_bronze_last_run_seconds`; giới hạn một writer Delta và giữ thứ tự CDC theo partition.

## Vấn đề đã xử lý và giới hạn

- Dữ liệu vượt trần bị contract từ chối với HTTP 422, chuyển quarantine và giữ nguyên Gold; đã kiểm thử sửa nguồn rồi publish lại qua API.
- DAG chuyển lỗi contract thành task thất bại không retry và đặt Gold/publish sau bước contract. Đã có log DAG chạy thành công; chưa có bằng chứng chuỗi contract thất bại, downstream bị chặn rồi phục hồi qua Airflow trên stack cuối.
- Serving và metadata publish đổi trong một transaction Postgres. Manifest MinIO phản chiếu sau commit và đồng bộ lại qua retry; không có transaction nguyên tử chung Postgres–S3.
- Pipeline mặc định một writer Delta; chưa bổ sung khóa phân tán để scale writer. Script test ghi/sửa/xóa dữ liệu giả và thay collection phải dùng project riêng.
- PR nghiệm thu H4 xác nhận Data/API/Qdrant với corpus thật; không bao gồm nghiệm thu MCP/Agent. Evidence pipeline target up và chaos firing/phục hồi là kết quả tích hợp metric H8.
