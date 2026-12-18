PYTHON311 := /opt/homebrew/bin/python3.11
VENV := .venv
PY := $(VENV)/bin/python
PIP := $(VENV)/bin/pip
PYTEST := $(VENV)/bin/pytest
RUFF := $(VENV)/bin/ruff
MYPY := $(VENV)/bin/mypy

.PHONY: setup test lint dev

setup:
	@if [ ! -d "$(VENV)" ]; then $(PYTHON311) -m venv $(VENV); fi
	@$(PIP) install --require-hashes -r requirements.lock

test:
	@$(PYTEST) tests ; r=$$?; if [ $$r -eq 0 ] || [ $$r -eq 5 ]; then true; else exit $$r; fi

lint:
	@$(RUFF) check .
	@$(MYPY)

dev:
	@$(VENV)/bin/uvicorn api.main:app --host 127.0.0.1 --port 8000 --workers 1
