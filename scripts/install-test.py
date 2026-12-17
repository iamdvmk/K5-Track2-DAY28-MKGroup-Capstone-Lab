"""Nối `make test` / `make test-3x` vào tests/acceptance/run.py. Chạy lại an toàn."""
import re
from pathlib import Path

p = Path(__file__).resolve().parent.parent / "Makefile"
m = p.read_text()
new_test = "test:\n\t@python3 tests/acceptance/run.py\n"
m, n = re.subn(r"^test:\n(\t.*\n)+", new_test, m, count=1, flags=re.M)
if n == 0 and "tests/acceptance/run.py" not in m:
    m = m.rstrip("\n") + "\n\n" + new_test
if "test-3x:" not in m:
    m = re.sub(r"^(\.PHONY:.*)$", r"\1 test-3x", m, count=1, flags=re.M)
    m = m.rstrip("\n") + ("\n\ntest-3x:            # 3 lần liên tiếp cho evidence CP7 (không dừng khi 1 lần rớt)\n"
                          "\t@for i in 1 2 3; do echo \"===== LẦN $$i =====\"; python3 tests/acceptance/run.py; done\n")
p.write_text(m)
print("Makefile: test -> tests/acceptance/run.py, thêm test-3x")
