PY := .venv/bin/python
PIP := .venv/bin/pip

.PHONY: venv fetch verify gate load test lint typecheck check schema-spec clean-artifacts \
        cdm-verify cdm-ddl cdm-source cdm-load cdm-checks test-count preflight r-install dqd achilles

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

## Re-hash the vendored OMOP CDM DDL against its committed checksum manifest.
## Touches no database.
cdm-verify:
	$(PY) -m mimic_omop.cdm.ddl --verify-only

## Drop and rebuild the CDM schema from the pinned OHDSI DDL: tables, primary
## keys, indices, then foreign keys. Constraints go last because the populated
## build must interleave a load before them — see src/mimic_omop/cdm/ddl.py.
##   make cdm-ddl STEPS=ddl,primary_keys      # empty shell, load to follow
##   make cdm-ddl STEPS=indices,constraints NO_RECREATE=1
STEPS ?= ddl,primary_keys,indices,constraints
cdm-ddl:
	$(PY) -m mimic_omop.cdm.ddl --steps $(STEPS) $(if $(NO_RECREATE),--no-recreate,)

## Populate cdm_source, the CDM's own metadata row. Not optional: the Data
## Quality Dashboard refuses to start without it. No patient record is
## involved. Must run BEFORE constraints while the vocabulary is unloaded —
## cdm_version_concept_id carries a foreign key into an empty CONCEPT table.
cdm-source:
	$(PY) -m mimic_omop.cdm.source --cdm-release-date $(shell date +%F)

## Load the ten v1 CDM tables from the mimiciv staging schema. Runs in the
## window where foreign keys are NOT yet applied — see cdm-checks, which is the
## pre-flight for that window, and src/mimic_omop/cdm/etl.py for why the order
## is what it is. Re-runnable: it truncates children first and rebuilds.
##   make cdm-load DRY_RUN=1     # build, check, roll back, keep nothing
cdm-load:
	$(PY) -m mimic_omop.cdm.etl $(if $(DRY_RUN),--dry-run,)

## Orphan foreign-key suite. A stranger runs this against their own build.
cdm-checks:
	$(PY) -m mimic_omop.cdm.checks

## OHDSI R toolchain. Requires a JDK already installed and R reconfigured:
##   brew install --cask temurin@17 && sudo R CMD javareconf
## R is not optional here — the Data Quality Dashboard imports rJava directly.
## See docs/dqd-setup.md.
r-install:
	Rscript r/install.R

## Run the Data Quality Dashboard against the CDM and commit its result JSON.
dqd:
	Rscript r/run_dqd.R

## Achilles. Against an empty CDM this is a toolchain smoke test only and its
## output is labelled non-evidentiary — see docs/dqd-setup.md.
achilles:
	Rscript r/run_achilles.R

test:
	$(PY) -m pytest

## Re-derive the test count into manifests/test-count.json. Run after adding or
## removing a test; tests/test_claim_discipline.py fails until it is current.
## A test count is machine-readable, so it gets an artifact rather than a
## hand-typed number — see that test's docstring for the three facts that
## earned this guard.
test-count:
	$(PY) scripts/update_test_count.py

## Leak pre-flight over the WHOLE history — data/vocab/review paths ever tracked,
## absolute paths, secret-shaped strings, and the ignore rules still being in
## place. Run before every push; the auto-push rule in CLAUDE.md depends on it.
## Became a script on 2026-08-03 when push stopped requiring a human to be asked:
## while someone had to be asked, the asking was the gate.
preflight:
	$(PY) scripts/preflight.py

## scripts/ added 2026-08-03. It was outside the gate for the repo's whole
## history, so three scripts were reported clean by a check that never read
## them. mypy still covers src only.
lint:
	.venv/bin/ruff check src tests scripts
	.venv/bin/ruff format --check src tests scripts

typecheck:
	.venv/bin/mypy src

check: lint typecheck test

## Regenerate a version's schema spec from a real download. This is how
## mimic-2.2.yaml was produced and how mimic-3.1.yaml must be produced —
## never by hand, never by assuming one version matches another.
schema-spec:
	$(PY) -m mimic_omop.ingest.schema_spec --version $(MIMIC_VERSION)
