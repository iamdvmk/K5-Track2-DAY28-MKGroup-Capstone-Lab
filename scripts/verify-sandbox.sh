#!/usr/bin/env bash
# Tự kiểm sandbox-runner -> evidence/cp5-sandbox.txt
set -uo pipefail
cd "$(dirname "$0")/.."
OUT=evidence/cp5-sandbox.txt
mkdir -p evidence
{
echo "=== sandbox-runner tự kiểm ==="
date -Iseconds; git rev-parse --short HEAD
docker compose ps sandbox-runner --format 'table {{.Name}}\t{{.Status}}\t{{.Ports}}'

# Chạy bộ kiểm BÊN TRONG container runner (runner không publish cổng ra host)
docker compose exec -T sandbox-runner python - <<'PY'
import json, os, urllib.request, urllib.error

BASE = "http://localhost:8000"
TOKEN = os.environ["SANDBOX_TOKEN"]
fails = 0

def call(path, body=None, token=TOKEN, method=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method or ("POST" if data else "GET"))
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read().decode()
            return r.status, (json.loads(raw) if raw.startswith("{") else raw)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()

def check(name, ok, detail=""):
    global fails
    print(f"  [{'OK' if ok else 'FAIL'}] {name}" + (f"  -> {detail}" if detail else ""))
    fails += 0 if ok else 1

def run(code):
    s, r = call("/run", {"code": code})
    assert s == 200, (s, r)
    return r

print("\n--- xác thực ---")
check("thiếu token -> 401", call("/run", {"code": "print(1)"}, token=None)[0] == 401)
check("token sai -> 401", call("/run", {"code": "print(1)"}, token="sai")[0] == 401)

print("\n--- tham số ---")
check("code rỗng -> 422", call("/run", {"code": ""})[0] == 422)
check("code > 8000 ký tự -> 422", call("/run", {"code": "#" * 8001})[0] == 422)
check("gửi thêm image/network -> 422", call("/run", {"code": "print(1)", "image": "alpine", "network": "host"})[0] == 422)

print("\n--- tính toán (case 8) ---")
r = run("n=100\nm=50\nprint(sum(range(1,n+1)), sum(1 for k in range(2,m) if all(k%d for d in range(2,int(k**0.5)+1))))")
check("tổng 1..100 = 5050, số nguyên tố < 50 = 15", r["stdout"].split() == ["5050", "15"] and r["exit_code"] == 0, r["stdout"].strip())
check("có runtime", r["runtime"] in ("runc", "runsc"), r["runtime"])
print("    kết quả mẫu:", json.dumps({k: r[k] for k in ("exit_code","timed_out","oom_killed","runtime","seconds")}))

print("\n--- cô lập ---")
r = run("import urllib.request\nurllib.request.urlopen('http://1.1.1.1', timeout=3)")
check("gọi mạng thất bại", r["exit_code"] != 0, (r["stderr"].strip().splitlines() or [""])[-1][:120])
r = run("import socket\nsocket.getaddrinfo('google.com', 80)")
check("phân giải DNS thất bại", r["exit_code"] != 0, (r["stderr"].strip().splitlines() or [""])[-1][:120])
r = run("import os; print(os.getuid(), os.getgid())")
check("chạy với user 65534", r["stdout"].split() == ["65534", "65534"], r["stdout"].strip())
r = run("open('/etc/x','w').write('x')")
check("FS gốc chỉ đọc", r["exit_code"] != 0 and ("Read-only" in r["stderr"] or "Permission" in r["stderr"]), (r["stderr"].strip().splitlines() or [""])[-1][:120])
r = run("open('/tmp/a.txt','w').write('ok'); print(open('/tmp/a.txt').read())")
check("/tmp ghi được", r["stdout"].strip() == "ok")
r = run("import os,shutil\nshutil.copy('/bin/true','/tmp/t'); os.chmod('/tmp/t',0o755); os.execv('/tmp/t',['t'])")
check("/tmp noexec", r["exit_code"] != 0 and "Permission" in r["stderr"], (r["stderr"].strip().splitlines() or [""])[-1][:120])
r = run("print([l for l in open('/proc/self/status') if l.startswith('CapEff')][0].split()[1])")
check("không capability nào (CapEff=0)", r["stdout"].strip() == "0000000000000000", r["stdout"].strip())
r = run("print([l for l in open('/proc/self/status') if l.startswith('NoNewPrivs')][0].split()[1])")
check("no-new-privileges", r["stdout"].strip() == "1", r["stdout"].strip())

print("\n--- giới hạn tài nguyên ---")
r = run("while True: pass")
check("vòng lặp vô hạn -> timeout, exit 137", r["timed_out"] and r["exit_code"] == 137, f"{r['seconds']} s")
r = run("x = bytearray(512*1024*1024)\nprint('cấp phát được')")
check("cấp phát 512 MiB -> bị chặn (OOM hoặc MemoryError)", r["exit_code"] != 0, f"oom_killed={r['oom_killed']}")
r = run("import os, time\nn = 0\ntry:\n    for _ in range(200):\n        if os.fork() == 0:\n            time.sleep(2); os._exit(0)\n        n += 1\nexcept OSError as e:\n    print('chặn fork sau', n, 'tiến trình, errno', e.errno)")
check("fork hàng loạt bị chặn bởi pids_limit", "chặn fork" in r["stdout"] or r["exit_code"] != 0, r["stdout"].strip()[:80])

print("\n--- probe & metrics ---")
s, p = call("/probe")
check("GET /probe", s == 200 and p.get("kernel") and p.get("runtime"), json.dumps(p) if s == 200 else str(s))
s, m = call("/metrics", token=None)
check("metrics day28_sandbox_runs_total", s == 200 and "day28_sandbox_runs_total" in m)
print("\n".join("    " + l for l in m.splitlines() if l.startswith("day28_sandbox_runs_total")))

print("\nKẾT QUẢ SANDBOX:", "ĐẠT" if fails == 0 else f"CHƯA ĐẠT ({fails} lỗi)")
raise SystemExit(1 if fails else 0)
PY
rc=$?

echo; echo "--- không còn container sandbox sót lại ---"
left=$(docker ps -aq --filter label=day28.sandbox | wc -l)
echo "container còn lại: $left"
[ "$left" = 0 ] && echo "  [OK] đã xoá hết" || { echo "  [FAIL] còn container sót"; rc=1; }
exit $rc
} 2>&1 | tee "$OUT"
rc=${PIPESTATUS[0]}
echo "-> $OUT"
exit $rc
