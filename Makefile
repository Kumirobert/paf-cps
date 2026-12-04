# Local development against a PostgreSQL 16 server on localhost.
PG_OWNER ?= postgresql://postgres@localhost:5432/pafcps
PG_APP   ?= postgresql://pafcps_app:pafcps_app@localhost:5432/pafcps
ENV = PAFCPS_OWNER_DSN=$(PG_OWNER) PAFCPS_APP_DSN=$(PG_APP)

.PHONY: demo up data seed test acceptance validate frontend serve

up:            ## Full stack in Docker: http://localhost:8000
	docker compose up --build

data:          ## Regenerate synthetic data (seeded, deterministic)
	python3 datagen/generate.py

seed:          ## Reset the database and load the demo
	cd backend && $(ENV) python3 -m pafcps.seed

frontend:
	cd frontend && npm ci && npm run build

acceptance:    ## Appendix B scenarios + integrity tests (resets the database)
	cd backend && $(ENV) python3 -m pytest -v tests

test: acceptance

validate:      ## Section 15 metrics on held-out data -> docs/validation/ (resets the database)
	cd backend && $(ENV) python3 -m pafcps.validate --with-tests

serve:
	cd backend && $(ENV) uvicorn pafcps.main:app --port 8000

demo: data frontend seed serve
