# Use the project venv when present; fall back to system python3 otherwise.
PY := $(shell test -x backend/.venv/bin/python && echo backend/.venv/bin/python || echo python3)

.PHONY: bootstrap test-backend test-frontend lint typecheck build compose-check verify

## Create the Python venv, install backend deps and frontend deps.
bootstrap:
	bash scripts/bootstrap.sh

## Run the backend unit tests (must be executed from the repo root).
test-backend:
	$(PY) -m unittest discover -s backend -p 'test_*.py' -v

## Run the frontend unit tests.
test-frontend:
	npm test

## Lint the frontend sources.
lint:
	npm run lint

## Typecheck the frontend sources.
typecheck:
	npm run typecheck

## Build the production frontend bundle.
build:
	npm run build

## Validate the docker compose file (requires dummy credentials in env).
compose-check:
	cd backend && docker compose config --quiet

## Full local verification gate: the same checks CI runs.
verify: lint typecheck test-frontend test-backend build
