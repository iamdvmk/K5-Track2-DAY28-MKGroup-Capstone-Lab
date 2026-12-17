#!/usr/bin/env bash
# Sinh/ bổ sung .env với secret ngẫu nhiên. Chạy lại an toàn: không ghi đè giá trị đã có.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
touch .env
rnd() { openssl rand -hex 16; }

put() {  # put NAME VALUE  -> chỉ thêm nếu NAME chưa có
  grep -q "^$1=" .env || echo "$1=$2" >> .env
}

put COMPOSE_PROJECT_NAME vin-day28
put COMPOSE_FILE compose.yaml:compose.data.yaml:compose.agents.yaml:compose.obs.yaml
put COMPOSE_PROFILES data,agents,observability
put MINIO_ROOT_USER day28admin
put DATA_SEED 28

for v in PG_ADMIN_PASSWORD CDC_PASSWORD INGEST_DB_PASSWORD APP_DB_PASSWORD AIRFLOW_DB_PASSWORD \
         LITELLM_DB_PASSWORD LANGFUSE_DB_PASSWORD AGENT_DB_PASSWORD MINIO_ROOT_PASSWORD \
         QDRANT_API_KEY JWT_SECRET PIPELINE_TOKEN SANDBOX_TOKEN A2A_TOKEN \
         ANALYST_PASSWORD VIEWER_PASSWORD; do
  put "$v" "$(rnd)"
done

# LiteLLM yêu cầu key bắt đầu bằng sk-
put LITELLM_MASTER_KEY "sk-master-$(rnd)"
put AGENT_LLM_KEY      "sk-agent-$(rnd)"
put RESEARCH_LLM_KEY   "sk-research-$(rnd)"
put PIPELINE_LLM_KEY   "sk-pipeline-$(rnd)"
put MCP_LLM_KEY        "sk-mcp-$(rnd)"

# --- Observability (Langfuse, ClickHouse, Redis) ---
for v in CLICKHOUSE_PASSWORD REDIS_AUTH LANGFUSE_SALT NEXTAUTH_SECRET LANGFUSE_ADMIN_PASSWORD; do
  put "$v" "$(rnd)"
done
put LANGFUSE_ENCRYPTION_KEY "$(openssl rand -hex 32)"   # đúng 64 ký tự hex
put LANGFUSE_PUBLIC_KEY "pk-lf-$(rnd)"
put LANGFUSE_SECRET_KEY "sk-lf-$(rnd)"
put LANGFUSE_ADMIN_EMAIL admin@day28.local

put GRAFANA_ADMIN_PASSWORD "$(rnd)"

chmod 600 .env
[ -f .llm.env ] && chmod 600 .llm.env || echo "CẢNH BÁO: chưa có .llm.env (LLM_API_KEY, LLM_MODEL)"
echo ".env sẵn sàng"
