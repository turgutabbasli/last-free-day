# One command each. On Windows without make, run the lines by hand.
ENV := $(wildcard .env)
UV := cd backend && uv run $(if $(ENV),--env-file ../.env)

.PHONY: setup run test eval

setup:
	cd frontend && npm ci && npm run build
	cd backend && uv sync

run: setup
	$(UV) python -m lfd.dev

test:
	cd backend && uv run ruff check . && uv run pytest

# Needs a real model in .env. Goes on where it stopped when a rate limit ends it.
eval:
	$(UV) python -m lfd.evaluate
