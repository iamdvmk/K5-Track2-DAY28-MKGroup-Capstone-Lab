#!/usr/bin/env bash
# Tự kiểm Langfuse stack + trace từ LiteLLM -> evidence/cp6-langfuse.txt
set -uo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
OUT=evidence/cp6-langfuse.txt
mkdir -p evidence
LF=http://127.0.0.1:28109
L=http://127.0.0.1:28108
AUTH="$LANGFUSE_PUBLIC_KEY:$LANGFUSE_SECRET_KEY"
FAIL=0
ok()   { echo "  [OK] $*"; }
bad()  { echo "  [FAIL] $*"; FAIL=1; }
step() { echo; echo "=== $* ==="; }
now()  { date -u +%Y-%m-%dT%H:%M:%S.%3NZ; }
uuid() { cat /proc/sys/kernel/random/uuid; }

wait_trace() {  # wait_trace TRACE_ID GIÂY -> 0 nếu thấy
  local id=$1 max=$2 i
  for ((i=0; i<max; i+=5)); do
    [[ $(curl -s -o /dev/null -w '%{http_code}' -u "$AUTH" "$LF/api/public/traces/$id") == 200 ]] && return 0
    sleep 5
  done
  return 1
}

{
step "Thời điểm / commit"
date -Iseconds; git rev-parse --short HEAD

step "Container observability"
docker compose ps clickhouse redis langfuse-worker langfuse-web --format 'table {{.Name}}\t{{.Status}}\t{{.Ports}}'

step "ClickHouse / Redis"
docker compose exec -T clickhouse wget -qO- http://127.0.0.1:8123/ping | grep -q Ok && ok "clickhouse ping" || bad "clickhouse ping"
docker compose exec -T redis sh -c 'redis-cli -a "$REDIS_AUTH" --no-auth-warning ping' | grep -q PONG && ok "redis ping (có mật khẩu)" || bad "redis ping"
docker compose exec -T redis redis-cli ping 2>&1 | grep -q NOAUTH && ok "redis từ chối khi thiếu mật khẩu" || bad "redis không yêu cầu mật khẩu"

step "Langfuse web health + xác thực API"
curl -fsS $LF/api/public/health; echo
c=$(curl -s -o /dev/null -w '%{http_code}' $LF/api/public/projects); echo "không key: $c"
[[ $c == 401 ]] && ok "API từ chối khi thiếu key" || bad "API trả $c khi thiếu key"
proj=$(curl -fsS -u "$AUTH" $LF/api/public/projects)
echo "$proj" | jq -c '[.data[] | {id, name}]'
[[ $(echo "$proj" | jq -r '.data[0].id') == day28-capstone ]] && ok "project day28-capstone khởi tạo qua env" || bad "chưa có project"

step "Ghi trace thử qua Ingestion API (trace + span TOOL)"
TID=$(uuid); T0=$(now)
body=$(jq -nc --arg tid "$TID" --arg t "$T0" --arg e1 "$(uuid)" --arg e2 "$(uuid)" --arg sid "$(uuid)" '{batch: [
  {id: $e1, timestamp: $t, type: "trace-create", body: {id: $tid, name: "day28-selftest", sessionId: "selftest:cp6", input: "ping", output: "pong", tags: ["selftest"]}},
  {id: $e2, timestamp: $t, type: "span-create", body: {id: $sid, traceId: $tid, name: "TOOL selftest", startTime: $t, endTime: $t, input: {q: 1}, output: {a: 2}}}
]}')
curl -fsS -u "$AUTH" -H 'Content-Type: application/json' -X POST $LF/api/public/ingestion -d "$body" | jq -c '{successes: (.successes|length), errors: (.errors|length)}'
if wait_trace "$TID" 90; then
  ok "trace selftest đã vào ClickHouse (worker xử lý được)"
  curl -fsS -u "$AUTH" "$LF/api/public/traces/$TID" | jq -c '{name, sessionId, observations: [.observations[]? | (if type=="object" then .name else . end)]}'
else bad "sau 90 s chưa thấy trace selftest (xem log langfuse-worker)"; fi

step "Trace từ LiteLLM (callback langfuse)"
LTID=$(uuid | tr -d '-')   # LiteLLM dùng trace id dạng OTEL: 32 hex, không gạch
curl -fsS $L/v1/chat/completions -H "Authorization: Bearer $AGENT_LLM_KEY" -H 'Content-Type: application/json' \
  -d "$(jq -nc --arg tid "$LTID" '{model: "llm", max_tokens: 50,
        messages: [{role: "user", content: "Trả lời một từ: xin chào"}],
        metadata: {trace_id: $tid, trace_name: "day28-litellm-selftest", session_id: "selftest:cp6"}}')" \
  | jq -c '{answer: .choices[0].message.content, usage}'
if wait_trace "$LTID" 120; then
  ok "LiteLLM đẩy trace lên Langfuse"
  curl -fsS -u "$AUTH" "$LF/api/public/traces/$LTID" | jq -c '{name, sessionId, totalCost, latency}'
else bad "sau 120 s chưa thấy trace LiteLLM (xem: docker compose logs litellm | grep -i langfuse)"; fi

step "RAM thực tế (docker stats)"
docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}' | sort
docker stats --no-stream --format '{{.MemUsage}}' | awk '{v=$1; u=v; gsub(/[0-9.]/,"",u); gsub(/[A-Za-z]/,"",v); m=(u=="GiB")?v*1024:(u=="KiB")?v/1024:v; s+=m} END{printf "TỔNG ĐANG DÙNG: %.1f GiB\n", s/1024}'

step "KẾT QUẢ"; [[ $FAIL == 0 ]] && echo "LANGFUSE ĐẠT" || echo "LANGFUSE CHƯA ĐẠT"
} 2>&1 | tee "$OUT"

# Không để bí mật lọt vào evidence
set -a; . ./.llm.env; set +a
for v in $(grep -E '^[A-Z_]+=' .env | grep -vE '^(COMPOSE_|MINIO_ROOT_USER|DATA_SEED|LANGFUSE_ADMIN_EMAIL|LANGFUSE_PUBLIC_KEY)' | cut -d= -f2-) "$LLM_API_KEY"; do
  [[ -n "$v" ]] && grep -qF "$v" "$OUT" && { echo "!!! evidence chứa bí mật — KHÔNG commit"; exit 1; }
done
echo "evidence sạch bí mật -> $OUT"
grep -q "LANGFUSE ĐẠT" "$OUT"
