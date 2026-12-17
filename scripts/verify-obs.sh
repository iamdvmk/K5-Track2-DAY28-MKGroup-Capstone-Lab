#!/usr/bin/env bash
# CP6 · tự kiểm Prometheus + SLO + Grafana -> evidence/cp6-observability.txt
#   bash scripts/verify-obs.sh           # target, rule, alert khi nhàn rỗi, panel có dữ liệu
#   bash scripts/verify-obs.sh --chaos   # thêm: tắt pipeline -> ScrapeDown firing -> bật lại -> hết
set -uo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
CHAOS=0; [[ "${1:-}" == "--chaos" ]] && CHAOS=1
OUT=evidence/cp6-observability.txt; [[ $CHAOS == 1 ]] && OUT=evidence/cp6-alert-chaos.txt
mkdir -p evidence
PROM=http://127.0.0.1:28106
GRAF=http://127.0.0.1:28105
AGENT=http://127.0.0.1:28101
FAIL=0
ok()   { echo "  [OK] $*"; }
bad()  { echo "  [FAIL] $*"; FAIL=1; }
step() { echo; echo "=== $* ==="; }
alerts() { curl -fsS "$PROM/api/v1/alerts" | jq -c '[.data.alerts[] | {alert: .labels.alertname, job: (.labels.job // .labels.step // ""), state}]'; }

{
step "Thời điểm / commit"
date -Iseconds; git rev-parse --short HEAD
docker compose ps prometheus grafana --format 'table {{.Name}}\t{{.Status}}\t{{.Ports}}'

if [[ $CHAOS == 0 ]]; then
step "Tạo chút lưu lượng để panel có dữ liệu"
if [[ -x .venv/bin/python ]]; then
  make -s verify-cp4 >/dev/null 2>&1 && echo "  verify-cp4 (gọi MCP, viewer bị từ chối, embed): xong" || echo "  verify-cp4 lỗi (bỏ qua)"
fi
TOK=$(curl -fsS $AGENT/auth/login -H 'Content-Type: application/json' \
      -d "$(jq -nc --arg p "$ANALYST_PASSWORD" '{username:"analyst",password:$p}')" | jq -r .access_token)
curl -fsS $AGENT/sandbox/probe -H "Authorization: Bearer $TOK" | jq -c . || true
curl -fsS $AGENT/chat -H "Authorization: Bearer $TOK" -H 'Content-Type: application/json' \
  -d '{"message":"Dùng Python tính tổng các số từ 1 đến 100."}' | jq -c '{status, tool_calls}' || true
echo "  chờ 35 s để Prometheus scrape..."; sleep 35

step "Target (cần 10/10 up)"
targets=$(curl -fsS "$PROM/api/v1/targets?state=active")
echo "$targets" | jq -r '.data.activeTargets[] | "  \(.labels.job)\t\(.health)\t\(.lastError)"' | sort
up=$(echo "$targets" | jq '[.data.activeTargets[] | select(.health=="up")] | length')
total=$(echo "$targets" | jq '.data.activeTargets | length')
echo "  up: $up/$total"
[[ $up == 10 && $total == 10 ]] && ok "Prometheus 10/10 target up" || bad "target up $up/$total"

step "Rule SLO đã nạp"
curl -fsS "$PROM/api/v1/rules" | jq -r '.data.groups[] | .name as $g | .rules[] | "  \($g)\t\(.type)\t\(.name)\t\(.health)"'
need="AgentAvailabilityLow AgentLatencyP95High PipelineStalled PipelineErrors ScrapeDown"
have=$(curl -fsS "$PROM/api/v1/rules?type=alert" | jq -r '.data.groups[].rules[].name')
miss=0; for a in $need; do grep -qx "$a" <<<"$have" || { echo "  thiếu $a"; miss=1; }; done
[[ $miss == 0 ]] && ok "đủ 5 alert SLO" || bad "thiếu alert"
bad_rules=$(curl -fsS "$PROM/api/v1/rules" | jq '[.data.groups[].rules[] | select(.health != "ok")] | length')
[[ $bad_rules == 0 ]] && ok "mọi rule health=ok" || bad "$bad_rules rule lỗi"

step "Alert khi hệ nhàn rỗi (không được có alert SLO firing sai)"
alerts
idle_bad=$(curl -fsS "$PROM/api/v1/alerts" | jq '[.data.alerts[] | select(.state=="firing" and (.labels.alertname|test("AgentAvailabilityLow|AgentLatencyP95High|PipelineStalled|ScrapeDown")))] | length')
[[ $idle_bad == 0 ]] && ok "không có alert SLO firing khi nhàn rỗi" || bad "$idle_bad alert SLO đang firing"
echo "  (PipelineErrors có thể firing ≤10 phút sau khởi động nếu DAG tài liệu chạy trước khi key LiteLLM được đăng ký: đó là lỗi thật, không phải báo sai)"

step "Panel Grafana có dữ liệu (cần ≥ 12)"
python3 - "$PROM" <<'PY'
import json, sys, urllib.parse, urllib.request, math
prom = sys.argv[1]
dash = json.load(open("observability/grafana/dashboards/day28-overview.json"))
n_ok = 0
for p in dash["panels"]:
    got = 0
    for t in p["targets"]:
        q = urllib.parse.urlencode({"query": t["expr"]})
        r = json.load(urllib.request.urlopen(f"{prom}/api/v1/query?{q}", timeout=10))
        for s in r["data"]["result"]:
            v = s["value"][1]
            if v not in ("NaN", "+Inf", "-Inf"):
                got += 1
    n_ok += got > 0
    print(f"  {'có ' if got else 'TRỐNG'}  {p['title']}  ({got} chuỗi)")
print(f"  panel có dữ liệu: {n_ok}/{len(dash['panels'])}")
open("/tmp/day28_panels_ok", "w").write(str(n_ok))
PY
n=$(cat /tmp/day28_panels_ok 2>/dev/null || echo 0)
(( n >= 12 )) && ok "Grafana: $n panel có dữ liệu" || bad "chỉ $n panel có dữ liệu"

step "Grafana: health, datasource, dashboard provisioning"
curl -fsS $GRAF/api/health | jq -c .
curl -fsS -u "admin:$GRAFANA_ADMIN_PASSWORD" $GRAF/api/datasources | jq -c '[.[] | {name, type, url}]'
d=$(curl -fsS -u "admin:$GRAFANA_ADMIN_PASSWORD" "$GRAF/api/dashboards/uid/day28-overview" | jq '.dashboard.panels | length')
[[ "$d" -ge 12 ]] 2>/dev/null && ok "dashboard day28-overview nạp qua file, $d panel" || bad "chưa thấy dashboard"
c=$(curl -s -o /dev/null -w '%{http_code}' $GRAF/api/datasources); echo "  không đăng nhập: $c"
[[ $c == 401 ]] && ok "Grafana yêu cầu đăng nhập" || bad "Grafana trả $c khi không đăng nhập"

else
step "Chaos: tắt pipeline -> ScrapeDown{job=pipeline} phải firing"
alerts
T0=$(date +%s); docker compose stop pipeline >/dev/null 2>&1; echo "  $(date -Iseconds) đã dừng pipeline"
fired=0
for i in $(seq 1 24); do
  st=$(curl -fsS "$PROM/api/v1/alerts" | jq -r '[.data.alerts[] | select(.labels.alertname=="ScrapeDown" and .labels.job=="pipeline") | .state][0] // "none"')
  echo "  +$(( $(date +%s)-T0 ))s ScrapeDown(pipeline)=$st"
  [[ $st == firing ]] && { fired=1; break; }; sleep 10
done
[[ $fired == 1 ]] && ok "ScrapeDown firing sau $(( $(date +%s)-T0 )) s" || bad "ScrapeDown không firing trong 4 phút"
alerts

step "Bật lại pipeline -> alert phải hết"
T1=$(date +%s); docker compose start pipeline >/dev/null 2>&1; echo "  $(date -Iseconds) đã bật pipeline"
cleared=0
for i in $(seq 1 24); do
  st=$(curl -fsS "$PROM/api/v1/alerts" | jq -r '[.data.alerts[] | select(.labels.alertname=="ScrapeDown" and .labels.job=="pipeline") | .state][0] // "none"')
  echo "  +$(( $(date +%s)-T1 ))s ScrapeDown(pipeline)=$st"
  [[ $st == none ]] && { cleared=1; break; }; sleep 10
done
[[ $cleared == 1 ]] && ok "ScrapeDown hết sau $(( $(date +%s)-T1 )) s" || bad "ScrapeDown chưa hết sau 4 phút"
alerts
fi

step "KẾT QUẢ"; [[ $FAIL == 0 ]] && echo "OBSERVABILITY ĐẠT" || echo "OBSERVABILITY CHƯA ĐẠT"
} 2>&1 | tee "$OUT"

# Không để bí mật lọt vào evidence
set -a; . ./.llm.env; set +a
for v in $(grep -E '^[A-Z_]+=' .env | grep -vE '^(COMPOSE_|MINIO_ROOT_USER|DATA_SEED|LANGFUSE_ADMIN_EMAIL|LANGFUSE_PUBLIC_KEY)' | cut -d= -f2-) "$LLM_API_KEY"; do
  [[ -n "$v" ]] && grep -qF "$v" "$OUT" && { echo "!!! evidence chứa bí mật — KHÔNG commit"; exit 1; }
done
echo "evidence sạch bí mật -> $OUT"
grep -q "OBSERVABILITY ĐẠT" "$OUT"
