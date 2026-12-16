#!/usr/bin/env bash
# Đăng ký virtual key (giá trị sinh sẵn trong .env). Chạy lại an toàn.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
BASE=http://127.0.0.1:28108
AUTH=(-H "Authorization: Bearer $LITELLM_MASTER_KEY" -H "Content-Type: application/json")

register() {  # register ALIAS KEY BUDGET MODELS_JSON
  local alias=$1 key=$2 budget=$3 models=$4
  if curl -fsS "${AUTH[@]}" "$BASE/key/info?key=$key" >/dev/null 2>&1; then
    echo "key $alias: đã có"
    return
  fi
  curl -fsS "${AUTH[@]}" -X POST "$BASE/key/generate" \
    -d "{\"key\":\"$key\",\"key_alias\":\"$alias\",\"max_budget\":$budget,\"models\":$models}" >/dev/null
  echo "key $alias: đã tạo (budget $budget USD)"
}

register agent-api      "$AGENT_LLM_KEY"    1.0 '["llm","embed"]'
register research-agent "$RESEARCH_LLM_KEY" 0.5 '["llm","embed"]'
register pipeline       "$PIPELINE_LLM_KEY" 0.1 '["embed"]'
register mcp-knowledge  "$MCP_LLM_KEY"      0.1 '["embed"]'
