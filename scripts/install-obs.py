"""Gộp Prometheus + Grafana vào repo mà không ghi đè phần của người khác.
Chạy từ gốc repo: python3 scripts/install-obs.py   (chạy lại an toàn)
"""
import re
from pathlib import Path

root = Path(__file__).resolve().parent.parent

# 1. compose.obs.yaml: chèn 2 service trước khối volumes: cấp gốc, thêm 2 volume
p = root / "compose.obs.yaml"
s = p.read_text()
frag = (root / "observability/compose-fragment.yaml").read_text()
if "\n  prometheus:\n" not in s:
    m = re.search(r"^volumes:\n", s, flags=re.M)
    assert m, "compose.obs.yaml không có khối volumes: cấp gốc"
    s = s[: m.start()] + frag + s[m.start():]
    s = s.rstrip("\n") + "\n  prometheus-data: {}\n  grafana-data: {}\n"
    p.write_text(s)
    print("compose.obs.yaml: đã thêm prometheus, grafana")
else:
    print("compose.obs.yaml: đã có prometheus, bỏ qua")

# 2. init-env.sh: thêm mật khẩu Grafana
p = root / "scripts/init-env.sh"
s = p.read_text()
if "GRAFANA_ADMIN_PASSWORD" not in s:
    s = s.replace("\nchmod 600 .env", '\nput GRAFANA_ADMIN_PASSWORD "$(rnd)"\n\nchmod 600 .env', 1)
    p.write_text(s)
    print("init-env.sh: đã thêm GRAFANA_ADMIN_PASSWORD")

# 3. Makefile: mục tiêu verify-obs và verify-obs-chaos
p = root / "Makefile"
m = p.read_text()
if "verify-obs:" not in m:
    m = re.sub(r"^(\.PHONY:.*)$", r"\1 verify-obs verify-obs-chaos", m, count=1, flags=re.M)
    m = re.sub(r"^(verify:.*?)(\s*#.*)?$", lambda x: x.group(1) + " verify-obs" + (x.group(2) or ""), m, count=1, flags=re.M)
    m = m.rstrip("\n") + ("\n\nverify-obs:\n\t@bash scripts/verify-obs.sh\n"
                          "\nverify-obs-chaos:\n\t@bash scripts/verify-obs.sh --chaos\n")
    p.write_text(m)
    print("Makefile: đã thêm verify-obs, verify-obs-chaos")
