PYTHON := backend/.venv/bin/python
UVICORN := backend/.venv/bin/uvicorn
NPM := npm

.PHONY: help build seed dev dev-prod test e2e

help:
	@echo "AI Interviewer Studio UI targets:"
	@echo "  make build     - Compile TypeScript and build bundled frontend assets"
	@echo "  make seed      - Load the 6 starter-kit sample candidates and JDs into SQLite"
	@echo "  make dev       - Build frontend & run local offline server on http://127.0.0.1:8000"
	@echo "  make test      - Run backend security/contract tests + Playwright/axe E2E tests"
	@echo "  make e2e       - Run Playwright E2E and axe accessibility suite"

build:
	cd frontend && $(NPM) run build

seed:
	cd backend && ../backend/.venv/bin/python -m app.seed

dev: build
	cd backend && ../backend/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1

e2e:
	cd frontend && $(NPM) run e2e

test:
	cd backend && ../backend/.venv/bin/pytest -v tests
	cd frontend && $(NPM) run build
	cd frontend && $(NPM) run e2e
