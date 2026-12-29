SHELL := /bin/bash

.PHONY: build up down logs restart shell health clean dev dev-backend dev-frontend \
        check check-backend check-frontend lint test test-backend test-frontend test-e2e \
        install-dev

IMAGE_NAME ?= basarai
CONTAINER_NAME ?= basarai-app
APP_PORT ?= 3001

# Docker
build:
	@source frontend/.env.local 2>/dev/null || true; \
	[ -n "$${NEXT_PUBLIC_SUPABASE_URL}" ] || { echo "ERROR: NEXT_PUBLIC_SUPABASE_URL not set (check frontend/.env.local or shell env)"; exit 1; }; \
	[ -n "$${NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY}" ] || { echo "ERROR: NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY not set (check frontend/.env.local or shell env)"; exit 1; }; \
	docker build \
		--build-arg NEXT_PUBLIC_SUPABASE_URL=$${NEXT_PUBLIC_SUPABASE_URL} \
		--build-arg NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY=$${NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY} \
		-t $(IMAGE_NAME):latest .

up: build
	docker run -d \
		--name $(CONTAINER_NAME) \
		-p $(APP_PORT):3000 \
		--env-file backend/.env \
		$(IMAGE_NAME):latest

down:
	-docker rm -f $(CONTAINER_NAME) 2>/dev/null || true

logs:
	docker logs -f $(CONTAINER_NAME)

restart: down up

shell:
	docker exec -it $(CONTAINER_NAME) bash

health:
	@docker inspect --format='{{.State.Health.Status}}' $(CONTAINER_NAME) 2>/dev/null || echo "Container not running"

clean:
	-docker rm -f $(CONTAINER_NAME) 2>/dev/null || true
	-docker rmi $(IMAGE_NAME):latest 2>/dev/null

# Local development (no Docker)
dev-backend:
	cd backend && source venv/bin/activate && uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

dev-frontend:
	cd frontend && npm run dev

dev:
	@echo "Run in two terminals:"
	@echo "  make dev-backend"
	@echo "  make dev-frontend"

# ---------------------------------------------------------------------------
# Static checks
#
# `make check` is the single entry point for every static check in this repo.
# If you add a checker, wire it in here -- a check that is not in `make check`
# is a check nobody runs.
#
# The ruff version is pinned in backend/requirements-dev.txt and enforced
# below, so the same code gives the same result on every machine and in CI.
# ---------------------------------------------------------------------------

RUFF_PIN := $(shell sed -n 's/^ruff==//p' backend/requirements-dev.txt)
RUFF := $(if $(wildcard backend/venv/bin/ruff),backend/venv/bin/ruff,ruff)

# Same reasoning for pytest: a bare `pytest` resolves to whatever is on PATH,
# which is usually the system one, without this project's dependencies
# installed. Prefer the project venv and fall back to PATH only if it is absent.
PYTEST := $(if $(wildcard $(CURDIR)/backend/venv/bin/pytest),$(CURDIR)/backend/venv/bin/pytest,pytest)

install-dev:
	backend/venv/bin/pip install -r backend/requirements-dev.txt
	cd frontend && npm ci

check: check-backend check-frontend
	@echo
	@echo "All static checks passed."

check-backend:
	@found=`$(RUFF) --version 2>/dev/null | awk '{print $$2}'`; \
	if [ -z "$$found" ]; then \
	  echo "ERROR: ruff not found. Install the pinned toolchain with: make install-dev"; \
	  exit 1; \
	fi; \
	if [ "$$found" != "$(RUFF_PIN)" ]; then \
	  echo "ERROR: ruff $$found is on PATH, but this repo pins $(RUFF_PIN)."; \
	  echo "       Different ruff versions report different problems."; \
	  echo "       Fix with: make install-dev"; \
	  exit 1; \
	fi; \
	echo "==> ruff $$found (pinned)"
	$(RUFF) check backend

check-frontend:
	@echo "==> eslint"
	cd frontend && npm run lint
	@echo "==> tsc --noEmit"
	cd frontend && npm run typecheck

# Back-compat alias: `make lint` runs the full static check set, so nobody
# can run a narrower subset out of habit.
lint: check

test: test-backend test-frontend

test-backend:
	cd backend && $(PYTEST)

test-frontend:
	cd frontend && npm test

# End-to-end tests: a real browser against the real app, signed in as the Clerk
# test user. Kept out of `make test` because it needs a browser and live
# credentials, which CI and the pre-commit hook do not have. See AGENTS.md.
test-e2e:
	cd frontend && npm run test:e2e
