.PHONY: help env models up status verify verify-cp1 verify-sandbox test stop clean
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

verify: verify-cp1 verify-sandbox     # CP2..CP6 thêm dần: verify-cp2 (Phát), verify-cp4 (Thành)...

test:
	@echo "CP7: tests/acceptance (chưa có)"; exit 1

stop:
	$(DC) stop

clean:            # xoá sạch volume: dùng để thử "máy trống"
	$(DC) down -v --remove-orphans
