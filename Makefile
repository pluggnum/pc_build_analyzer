PYTHON ?= python3.12
VENV   ?= .venv
BIN    := $(VENV)/bin
HOST   ?= 127.0.0.1
PORT   ?= 8000

.PHONY: help install dev up test lint fmt clean

help:
	@echo "make install  — создать $(VENV) и поставить зависимости (с dev)"
	@echo "make dev      — install + API на http://$(HOST):$(PORT) с автоперезагрузкой"
	@echo "make up       — то же в Docker Compose (порт 8000)"
	@echo "make test     — pytest с отчётом покрытия"
	@echo "make lint     — ruff + mypy"
	@echo "make fmt      — ruff --fix для своих файлов"
	@echo "make clean    — удалить кэши"

$(BIN)/python:
	$(PYTHON) -m venv $(VENV)
	$(BIN)/python -m pip install -q --upgrade pip

install: $(BIN)/python
	$(BIN)/python -m pip install -q -e ".[dev]"

dev: install
	$(BIN)/uvicorn src.api.app:app --reload --host $(HOST) --port $(PORT)

up:
	docker compose up --build

test: install
	$(BIN)/pytest --cov --cov-report=term

lint: install
	$(BIN)/ruff check .
	$(BIN)/mypy

fmt: install
	$(BIN)/ruff check --fix .

clean:
	rm -rf .pytest_cache .mypy_cache .ruff_cache .coverage htmlcov
	find . -name __pycache__ -type d -prune -not -path "./$(VENV)/*" -exec rm -rf {} +
