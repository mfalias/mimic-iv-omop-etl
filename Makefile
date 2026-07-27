PY := .venv/bin/python
PIP := .venv/bin/pip

.PHONY: venv fetch verify gate load test lint typecheck check schema-spec clean-artifacts

venv:
	python3 -m venv .venv
	$(PIP) install -q --upgrade pip
	$(PIP) install -q -e ".[dev]"

## Download the configured MIMIC release and verify against PhysioNet's
## published SHA256SUMS.txt. Idempotent — a complete download re-transfers
## nothing.
fetch:
	$(PY) -m mimic_omop.fetch

## Verify only, no download.
verify:
	$(PY) -c "from mimic_omop.config import load; from mimic_omop.fetch import verify; \
	c,f = verify(load().mimic.data_root); \
	print(f'verified {c-len(f)}/{c}'); raise SystemExit(1 if f else 0)"

## Run the conformance gate alone. Touches no database — use it to check a
## dataset before committing to a load.
gate:
	$(PY) -m mimic_omop.ingest.load --gate-only

## Gate, render typed DDL, COPY every table, write the row-count manifest.
## Nothing reaches the database until the gate passes.
load:
	$(PY) -m mimic_omop.ingest.load

test:
	$(PY) -m pytest

lint:
	.venv/bin/ruff check src tests
	.venv/bin/ruff format --check src tests

typecheck:
	.venv/bin/mypy src

check: lint typecheck test

## Regenerate a version's schema spec from a real download. This is how
## mimic-2.2.yaml was produced and how mimic-3.1.yaml must be produced —
## never by hand, never by assuming one version matches another.
schema-spec:
	$(PY) -m mimic_omop.ingest.schema_spec --version $(MIMIC_VERSION)
