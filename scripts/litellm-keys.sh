#!/usr/bin/env bash
# Chờ mọi container của project: healthy, hoặc đã thoát 0 (one-shot). Timeout mặc định 600 s.
set -euo pipefail
cd "$(dirname "$0")/.."
TIMEOUT=${TIMEOUT:-600}
deadline=$(( $(date +%s) + TIMEOUT ))

while :; do
  pending=()
  for cid in $(docker compose ps -aq); do
    read -r name state health code < <(docker inspect -f \
      '{{.Name}} {{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}} {{.State.ExitCode}}' "$cid")
    name=${name#/}
    if [[ "$state" == "exited" ]]; then
      [[ "$code" == "0" ]] || { echo "LỖI: $name thoát mã $code"; docker logs --tail 30 "$cid"; exit 1; }
    elif [[ "$health" != "healthy" && "$health" != "none" ]]; then
      pending+=("$name($health)")
    elif [[ "$state" != "running" ]]; then
      pending+=("$name($state)")
    fi
  done
  [[ ${#pending[@]} -eq 0 ]] && break
  (( $(date +%s) > deadline )) && { echo "HẾT GIỜ, còn chờ: ${pending[*]}"; exit 1; }
  echo "đang chờ: ${pending[*]}"; sleep 5
done

# Kiểm ngoài cho service không có curl trong image
curl -fsS http://127.0.0.1:28107/readyz >/dev/null && echo "qdrant /readyz OK"
echo "Tất cả sẵn sàng"
