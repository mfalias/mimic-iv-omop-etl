# MIMIC-IV → OMOP CDM 5.4

An ETL that transforms MIMIC-IV critical-care data into the **OMOP Common Data Model v5.4**, with a conformance gate on the source schema and data-quality verification on the output.

> ### Built and validated on **100 patients**
> This runs on the [MIMIC-IV Clinical Database Demo v2.2](https://physionet.org/content/mimic-iv-demo/2.2/) — an openly-licensed 100-patient subset requiring no credentialing. That is a deliberate choice: **the deliverable is the pipeline and the data model, not a clinical finding**, and a pipeline that correctly ingests, validates and maps 100 patients is the same pipeline that handles 300,000.
>
> **What 100 patients cannot evidence, and what this repo therefore does not claim:**
> - **Scale.** No claim is made about volume, throughput, ingest time, or query performance. Run records carry `scale_evidence: none`.
> - **Hospital-only admissions.** All 100 demo patients have at least one ICU stay, while full MIMIC-IV is majority hospital-only. That code path is covered by a synthetic fixture and flagged `hosp_only_admissions: untested-on-demo` — defended, not merely disclosed.
>
> Moving to full MIMIC-IV is a **configuration change**, by design — see [Swapping in full MIMIC-IV](#swapping-in-full-mimic-iv).

## Why OMOP CDM 5.4

**v5.4 is the current supported release** (latest tag `v5.4.2`). v6.0 exists but carries an explicit *"CDM v6.0 IS NOT SUPPORTED BY OHDSI TOOLS OR METHODS"* — so 5.4 is not merely the conservative choice, it is the only one on which Achilles and the Data Quality Dashboard will run. DDL is **generated from the official OHDSI `CommonDataModel` package at a pinned tag**, never hand-written, so a stranger regenerates it byte-identically.

## Quickstart

```bash
make venv      # .venv + dev dependencies
make fetch     # download the demo, verify against PhysioNet's SHA256SUMS.txt
make gate      # check the mounted dataset against its schema spec — no database touched
make load      # gate, render typed DDL, COPY every table, write the row-count manifest
make check     # lint, typecheck, tests
```

`make fetch` is idempotent and resumable — a complete download re-transfers nothing.

`make load` runs **gate → DDL → COPY → count**, in that order and for that reason: nothing is created in the database until the mounted dataset has been proved to match its committed spec, so a rejected dataset cannot leave a half-populated schema behind. Row counts are then written to `manifests/`, and every subsequent load asserts against that committed manifest — exiting non-zero and naming the table on any drift in row count *or* source checksum.

The staging schema is **typed from the spec, not `TEXT`-everywhere**, and `NOT NULL` is carried through. Both are inferred from 100 patients and may not hold at full scale; a load that aborts naming a column is the intended way to discover that. The fix at that point is regenerating the spec from the real release, not widening the staging types.

## The OHDSI vocabulary

Source codes are mapped to OMOP standard concepts through the Athena vocabulary's `concept_relationship` `"Maps to"` edges, and through nothing else — no string matching anywhere in the mapping path, enforced by a test rather than by convention. Download the vocabulary from [athena.ohdsi.org](https://athena.ohdsi.org) (free account), unzip it into `vocab/`, then:

```bash
.venv/bin/python scripts/load_vocabulary.py    # idempotent; each table is truncated before its load
```

**The load is version-gated.** `VOCABULARY.csv` is read and asserted against `config.vocabulary.key_versions` *before a single row is inserted*, so the versions recorded here cannot drift from the files actually on disk — a mismatch aborts the load naming the vocabulary. This is what makes the table below a fact about the build rather than a note someone remembered to update.

**Athena download: 2026-07-30.**

| vocabulary | version |
|---|---|
| `SNOMED` | 2025-02-01 SNOMED CT International Edition; 2025-03-01 SNOMED CT US Edition; 2025-04-09 SNOMED CT UK Edition |
| `ICD9CM` | ICD9CM v32 master descriptions |
| `ICD10CM` | ICD10CM FY2026 code descriptions |
| `RxNorm` | RxNorm 20260105 |
| `NDC` | NDC 20260222 |
| `LOINC` | LOINC 2.80 |

### Vocabulary files are never committed

`vocab/` is gitignored, and **no vocabulary file appears in any commit in this repository's history.** Athena's redistribution terms cover vocabulary content — including concept names — and this is a **separate licence from the ODbL terms on the demo data** described under [Licensing](#licensing); the two bind independently. `make preflight` enforces it across the whole history rather than the working tree, and blocks any push that would violate it. You download your own copy; the versions above are what a reproduction has to match.

### CPT-4 needs a personal UMLS licence — and v1 does not need CPT-4

CPT-4 is in Athena's *default* selection, so skipping it takes a deliberate deselection. Its descriptions ship empty and are reconstituted locally by a `cpt4.jar` run against the UMLS API, which requires a **personal UMLS licence** (issued to individuals rather than organisations, reviewed in up to three business days) and takes hours, with restarts common.

**None of that is on the critical path here** — though the reason is narrower than it was before 2026-08-04, when `procedure_occurrence` entered v1. CPT-4 and HCPCS reach the CDM only through **`hosp/hcpcsevents`** (61 rows in the demo), and **that table is not a v1 source**. The `procedure_occurrence` rows v1 does write arrive by domain routing from **ICD diagnosis codes**, which need no CPT-4. So the pick list still deliberately **deselects `CPT4`**, and `config.vocabulary.cpt4_reconstituted` records `false`. Deselect it and you skip both the licence and the multi-hour step; select it and you must do both. Full pick list and steps in [`docs/vocabulary-setup.md`](docs/vocabulary-setup.md).

### Laboratory results are not mapped in v1

MIMIC-IV v2.2's `hosp/d_labitems` has four columns — `itemid`, `label`, `fluid`, `category` — and **no `loinc_code`**. Labs therefore carry no source code to join through `"Maps to"`; the only signal is free text. Mapping them would need either a curated label→LOINC crosswalk, which means minting custom concepts this project declines to mint (reasoning in [`docs/reference-etl.md`](docs/reference-etl.md)), or string matching, which the mapping path forbids and a test enforces.

So **lab mapping is deferred rather than attempted and failed** — a domain shipped at near-zero coverage under a "no string matching" banner would be technically honest and practically misleading. `LOINC` is in the download above so labs can be picked up later without a second round trip.

**`measurement` is nonetheless in v1's scope, and this is not a contradiction.** OMOP routes a row by the **target concept's** `domain_id`, not by the table the row came from. A small number of ICD diagnosis codes have a standard target that is a measurement concept, so those rows belong in `measurement` and v1 is designed to write them there. **They are not lab results, and no `labevents` row is read anywhere in v1.** The same routing rule sends a few diagnosis-derived rows to `procedure_occurrence`.

Read the two together: **`measurement` is in scope, and lab coverage is zero by decision.** Both are true, and the second is the one this section is about.

*Scope, not state: **the CDM currently holds 0 rows in every domain** — the load is the next milestone and has not run. This section describes what v1 maps, not what has been written.*

## Swapping in full MIMIC-IV

Everything version- and location-specific lives in `config/config.yaml`. **No path literal, version literal, or URL appears anywhere under `src/`.**

```yaml
mimic:
  version: "3.1"                     # was "2.2"
  data_root: "data/mimic-iv-3.1"
  base_url: "https://physionet.org/files/mimiciv/3.1/"
```

The loader validates whatever is mounted against `config/schema/mimic-<version>.yaml` and **exits non-zero naming the offending table and column** on any mismatch, so a wrong or partial dataset fails loudly rather than loading quietly.

`config/schema/mimic-3.1.yaml` is committed **as a deliberate stub**: PhysioNet's release notes establish that no tables were added, removed, or renamed between v2.2 and v3.x, but column-level equality is *not* documented and has not been verified. Populating that spec from memory would defeat the gate, so the loader refuses `version: "3.1"` until the spec is generated from a real download via `make schema-spec MIMIC_VERSION=3.1`.

Full MIMIC-IV requires [PhysioNet credentialing](https://physionet.org/settings/credentialing/) — CITI *Data or Specimens Only Research* training and a signed data use agreement.

## Relationship to other MIMIC tooling

- **[OHDSI/MIMIC](https://github.com/OHDSI/MIMIC)** is the reference ETL, and this project works *against* it rather than *from* it. It is **actively maintained** (last commit on `main` 2025-10-20, checked 2026-07-27) and targets **CDM 5.3.1** on **BigQuery** with Python orchestration. The divergence here is therefore about what it targets, not about its currency: CDM 5.4 on local Postgres, so that a stranger can run the whole thing without a cloud account. Its concept-mapping decisions are the valuable part and are credited where adopted; its stack is not. Divergences — including what this project gives up by diverging — are documented in [`docs/reference-etl.md`](docs/reference-etl.md).
- **[healthylaife/MIMIC-IV-Data-Pipeline](https://github.com/healthylaife/MIMIC-IV-Data-Pipeline)** is *not* an OMOP pipeline, despite superficial similarity — it is an ML feature-extraction and cohort-building framework producing model-ready datasets, not a common data model. Different deliverable entirely.

## Deliberately out of scope

Stated so these read as decisions rather than omissions:

- **No serving surface.** No FastAPI app, no container endpoint, no inference API. The deliverable is the pipeline and the data model; a containerised endpoint is evidenced separately in [unet-segmentation](https://github.com/mfalias/unet-segmentation).
- **No laboratory results in v1** — lab mapping is deferred, for the reason given [above](#laboratory-results-are-not-mapped-in-v1). Not an oversight and not a failed attempt. Note this is a statement about **labs**, not about the `measurement` table, which is populated by domain routing from diagnosis codes.

## Licensing

**Code in this repository is Apache-2.0.** See [`LICENSE`](LICENSE).

**Data is never distributed here.** The MIMIC-IV demo is licensed under the **Open Data Commons Open Database License v1.0 (ODbL)**, whose share-alike provision binds *derivative databases* — and the OMOP CDM this pipeline builds is one. This repository therefore publishes **code only and never conveys the built database**: `data/` is gitignored, no dumps or CDM exports are committed or released, and documentation uses synthetic illustrative rows rather than real records. Reasoning in [`docs/licensing.md`](docs/licensing.md).

Contains information from the **MIMIC-IV Clinical Database Demo**, made available under the [Open Database License (ODbL)](https://physionet.org/content/mimic-iv-demo/view-license/2.2/).

### Citation

> Johnson, A., Bulgarelli, L., Pollard, T., Celi, L. A., Mark, R., & Horng, S. (2023). *MIMIC-IV Clinical Database Demo* (version 2.2). PhysioNet. https://doi.org/10.13026/dp1f-ex47

> Goldberger, A., et al. (2000). PhysioBank, PhysioToolkit, and PhysioNet: Components of a new research resource for complex physiologic signals. *Circulation*, 101(23), e215–e220.
