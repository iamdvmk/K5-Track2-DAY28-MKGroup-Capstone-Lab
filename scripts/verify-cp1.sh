#!/usr/bin/env bash
set -uo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
OUT=evidence/cp1-core.txt
mkdir -p evidence
DC="docker compose"
L=http://127.0.0.1:28108
Q=http://127.0.0.1:28107
FAIL=0
ok()   { echo "  [OK] $*"; }
bad()  { echo "  [FAIL] $*"; FAIL=1; }
step() { echo; echo "=== $* ==="; }

{
step "Thời điểm / commit / máy"
date -Iseconds; git rev-parse --short HEAD; uname -srm
docker info --format 'Docker {{.ServerVersion}} · CPUs {{.NCPU}} · RAM {{.MemTotal}}'

step "Container và cổng (phải bind 127.0.0.1)"
$DC ps -a --format 'table {{.Name}}\t{{.State}}\t{{.Status}}\t{{.Ports}}'
$DC ps --format '{{.Ports}}' | grep -E '0\.0\.0\.0|:::' && bad "có cổng bind ra ngoài 127.0.0.1" || ok "mọi cổng bind 127.0.0.1"

step "mem_limit"
for c in $($DC ps -q); do docker inspect -f '{{.Name}} {{.HostConfig.Memory}}' "$c"; done | \
  awk '{print} $2==0{z=1} END{exit z}' && ok "mọi container có mem_limit" || bad "có container không có mem_limit"

step "Postgres: pg_isready, \\dx, wal_level, DB, role"
$DC exec -T postgres pg_isready -U postgres -d capstone && ok "pg_isready"
$DC exec -T postgres psql -U postgres -d capstone -c '\dx'
[[ $($DC exec -T postgres psql -U postgres -d capstone -tAc "select count(*) from pg_extension where extname='vector'") == 1 ]] && ok "có extension vector" || bad "thiếu vector"
[[ $($DC exec -T postgres psql -U postgres -tAc 'show wal_level') == logical ]] && ok "wal_level=logical" || bad "wal_level"
$DC exec -T postgres psql -U postgres -tAc "select datname from pg_database where datname in ('capstone','airflow','litellm','langfuse','agent') order by 1"
$DC exec -T postgres psql -U postgres -tAc "select rolname, rolreplication from pg_roles where rolname in ('cdc','ingest','agent_app','airflow','litellm','langfuse','agent_state') order by 1"

step "MinIO: 3 bucket"
$DC exec -T minio sh -c 'mc alias set l http://localhost:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null && mc ls l'
n=$($DC exec -T minio sh -c 'mc ls l' | grep -cE ' (lake|artifacts|langfuse)/$')
[[ $n == 3 ]] && ok "đủ 3 bucket" || bad "bucket: $n/3"

step "Qdrant: thiếu api-key -> 401, có key -> 200"
c1=$(curl -s -o /dev/null -w '%{http_code}' $Q/collections); echo "không key: $c1"
c2=$(curl -s -o /dev/null -w '%{http_code}' -H "api-key: $QDRANT_API_KEY" $Q/collections); echo "có key: $c2"
[[ $c1 == 401 && $c2 == 200 ]] && ok "Qdrant từ chối khi thiếu key" || bad "Qdrant auth"

step "LiteLLM: liveliness, key sai -> 401"
curl -fsS $L/health/liveliness; echo
c=$(curl -s -o /dev/null -w '%{http_code}' -H 'Authorization: Bearer sk-sai-roi' $L/v1/models); echo "key sai: $c"
[[ $c == 401 ]] && ok "key sai bị 401" || bad "key sai trả $c"

step "LiteLLM: virtual key (alias, budget)"
for k in "$AGENT_LLM_KEY" "$RESEARCH_LLM_KEY" "$PIPELINE_LLM_KEY" "$MCP_LLM_KEY"; do
  curl -fsS -H "Authorization: Bearer $LITELLM_MASTER_KEY" "$L/key/info?key=$k" | jq -c '.info | {key_alias, max_budget, models}'
done

step "LiteLLM: chat qua alias llm (key agent-api)"
resp=$(curl -fsS $L/v1/chat/completions -H "Authorization: Bearer $AGENT_LLM_KEY" -H 'Content-Type: application/json' \
  -d '{"model":"llm","messages":[{"role":"user","content":"Trả lời đúng một câu ngắn bằng tiếng Việt: thủ đô Việt Nam là gì?"}],"max_tokens":200}')
echo "$resp" | jq -c '{model, answer: .choices[0].message.content, usage}'
[[ -n $(echo "$resp" | jq -r '.choices[0].message.content // empty') ]] && ok "chat trả lời được" || bad "chat rỗng"

step "LiteLLM: embeddings qua alias embed -> 384 chiều"
dim=$(curl -fsS $L/v1/embeddings -H "Authorization: Bearer $PIPELINE_LLM_KEY" -H 'Content-Type: application/json' \
  -d '{"model":"embed","input":["Ai được phê duyệt hạn mức tín dụng?"]}' | jq '.data[0].embedding | length')
echo "số chiều: $dim"
[[ $dim == 384 ]] && ok "embed 384 chiều" || bad "embed $dim chiều"

step "LiteLLM: spend được ghi (chờ ~70 s vì ghi theo lô)"
sleep 70
curl -fsS -H "Authorization: Bearer $LITELLM_MASTER_KEY" "$L/key/info?key=$AGENT_LLM_KEY" | jq -c '.info | {key_alias, spend, max_budget}'
curl -fsS -H "Authorization: Bearer $LITELLM_MASTER_KEY" "$L/spend/logs" | \
  jq -c '[.[] | {model, spend, key_alias: (.metadata.user_api_key_alias // null)}] | group_by(.model) | map({model: .[0].model, calls: length, spend: (map(.spend)|add)})'

step "LiteLLM: /metrics/ có chuỗi litellm_*"
m=$(curl -fsS $L/metrics/ | grep -c '^litellm_'); echo "số dòng litellm_*: $m"
curl -fsS $L/metrics/ | grep '^litellm_' | head -5
(( m > 0 )) && ok "có metrics litellm_*" || bad "không có metrics"

step "vllm-embedding không lộ ra host"
$DC port vllm-embedding 8000 2>/dev/null && bad "vllm-embedding publish cổng" || ok "vllm-embedding không publish cổng"

step "Log không chứa khóa"
set -a; . ./.llm.env; set +a
hits=$($DC logs --no-color 2>/dev/null | grep -cF "$LLM_API_KEY")
[[ $hits == 0 ]] && ok "log không chứa LLM_API_KEY" || bad "log chứa key ($hits dòng)"

step "KẾT QUẢ"; [[ $FAIL == 0 ]] && echo "CP1 ĐẠT" || echo "CP1 CHƯA ĐẠT"
} 2>&1 | tee "$OUT"

# Bảo đảm evidence không chứa bí mật
set -a; . ./.llm.env; set +a
for v in $(grep -E '^[A-Z_]+=' .env | grep -vE '^(COMPOSE_|MINIO_ROOT_USER|DATA_SEED)' | cut -d= -f2-) "$LLM_API_KEY"; do
  [[ -n "$v" ]] && grep -qF "$v" "$OUT" && { echo "!!! evidence chứa bí mật — KHÔNG commit"; exit 1; }
done
echo "evidence sạch bí mật -> $OUT"
grep -q "CP1 ĐẠT" "$OUT"
