.PHONY: help env models up status verify verify-cp1 verify-sandbox test stop clean verify-langfuse verify-obs verify-obs-chaos test-3x
SHELL := /bin/bash
DC := docker compose
.DEFAULT_GOAL := help

help:
	@echo "make env | models | up | status | verify | verify-cp1 | test | stop | clean"

env:
	@bash scripts/init-env.sh

models:
	@bash scripts/download-model.sh

up: env models
	@test -f .llm.env || { echo "Thiếu .llm.env (LLM_API_KEY, LLM_MODEL)"; exit 1; }
	$(DC) up -d --build --remove-orphans
	@bash scripts/wait-ready.sh
	@bash scripts/litellm-keys.sh

status:
	@$(DC) ps -a --format 'table {{.Name}}\t{{.State}}\t{{.Status}}\t{{.Ports}}'

verify-cp1:
	@bash scripts/verify-cp1.sh

verify-sandbox:
	@bash scripts/verify-sandbox.sh

verify: verify-cp1 verify-sandbox verify-langfuse verify-obs     # CP2..CP6 thêm dần: verify-cp2 (Phát), verify-cp4 (Thành)...

test:
	@python3 tests/acceptance/run.py

stop:
	$(DC) stop

clean:            # xoá sạch volume: dùng để thử "máy trống"
	$(DC) down -v --remove-orphans

.PHONY: verify-cp4 verify-cp4-local
verify-cp4:
	@.venv/bin/python scripts/verify-cp4.py

verify-cp4-local:
	docker build -f services/tools/Dockerfile -t day28-tools:cp4-test .
	@.venv/bin/python scripts/verify-cp4-local.py

.PHONY: verify-cp5 verify-cp5-local
verify-cp5:
	@.venv/bin/python scripts/verify-cp5-connected.py --case read

verify-cp5-local:
	@.venv/bin/python scripts/verify-cp5-local.py

verify-langfuse:
	@bash scripts/verify-langfuse.sh

verify-obs:
	@bash scripts/verify-obs.sh

verify-obs-chaos:
	@bash scripts/verify-obs.sh --chaos

test-3x:            # 3 lần liên tiếp cho evidence CP7 (không dừng khi 1 lần rớt)
	@for i in 1 2 3; do echo "===== LẦN $$i ====="; python3 tests/acceptance/run.py; done
