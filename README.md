# MIMIC-IV → OMOP CDM 5.4

An ETL that transforms MIMIC-IV critical-care data into the **OMOP Common Data Model v5.4**, with a conformance gate on the source schema and data-quality verification on the output.

> ### Built and validated on **100 patients**
> This runs on the [MIMIC-IV Clinical Database Demo v2.2](https://physionet.org/content/mimic-iv-demo/2.2/) — an openly-licensed 100-patient subset requiring no credentialing. That is a deliberate choice: **the deliverable is the pipeline and the data model, not a clinical finding**, and a pipeline that correctly ingests, validates and maps 100 patients is the same pipeline that handles 300,000.
>
> **What 100 patients cannot evidence, and what this repo therefore does not claim:**
> - **Scale.** No claim is made about volume, throughput, ingest time, or query performance. Run records carry `scale_evidence: none`.
> - **Hospital-only admissions.** All 100 demo patients have at least one ICU stay, while full MIMIC-IV is majority hospital-only. ~~Run records carry `hosp_only_admissions: untested-on-demo`. That code path is covered by a synthetic fixture — defended, not merely disclosed.~~ **RETIRED FOR v1, 2026-08-06.** No such fixture ever existed, and in v1 there is no branch for it to defend: `visit_occurrence` and `observation_period` derive from `admissions` alone and never read `icustays`, because ICU stays are `visit_detail` in CDM 5.4 and v1 does not load that table. A fixture written now would pass without exercising anything — *better for a criterion to be true than met*. Run records carry `hosp_only_admissions: retired-v1` alongside the reason and the reopen condition, and a test asserts both are present. **Reopen if a derivation ever consults `icustays`, or v1 gains `visit_detail`.** The sampling difference itself is real and unchanged — it is why the swap to full MIMIC-IV needs the derivation revisited rather than assumed.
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

~~*Scope, not state: **the CDM currently holds 0 rows in every domain** — the load is the next milestone and has not run.*~~ **The load ran 2026-08-06** — see [Building the CDM](#building-the-cdm) for what it wrote. `measurement` holds **33 rows, none of them a lab result**.

## Concept mapping, measured rather than claimed

Source codes reach standard concepts through Athena's `concept_relationship "Maps to"`, with **no string matching anywhere in the mapping path** — enforced by [`tests/test_mapping_discipline.py`](tests/test_mapping_discipline.py), which walks the module's AST for similarity imports and calls **and** scans the generated SQL for `LIKE`/`ILIKE`/pg_trgm, since pushing a fuzzy match into the database is the same violation one layer down.

**Coverage is a rate with a stated denominator, and the denominator is codes *used in the source data*** — never dictionary size. `d_icd_diagnoses` ships complete at 109,775 rows against **1,474** `(code, vocabulary)` pairs actually used, so a rate over the dictionary would be a flattering number about nothing.

| domain | source | rows mapped | row coverage | codes mapped | code coverage |
|---|---|---:|---:|---:|---:|
| `condition_occurrence` | `mimiciv.diagnoses_icd.icd_code` | 4,452 / 4,506 | **98.80%** | 1,451 / 1,474 | **98.44%** |
| `drug_exposure` | `mimiciv.prescriptions.ndc` | 15,053 / 15,456 | **97.39%** | 1,228 / 1,249 | **98.32%** |

Every unmapped code is named individually in [`docs/mapping-coverage.md`](docs/mapping-coverage.md), worst-first, with the frequencies withheld under ODbL — a residual you can name is evidence, a residual you summarise is not.

**The two row denominators are not the same kind of number, and the drug one is a prefix.** 4,506 is every diagnosis row. 15,456 is *not* every prescription row: `prescriptions` holds **18,087**, of which **2,631 carry no NDC at all** and are excluded before coverage is computed. So 97.39% is coverage of prescriptions *that carry a code*, and coverage of all prescription rows is 15,053 / 18,087 = **83.23%**. Both reconcile exactly in `manifests/cdm-load.json` under `accounting` (15,053 mapped + 403 unmapped-and-named + 2,631 no-code = 18,087). Neither figure is wrong; quoting the first without the second would be.

**These rates are not CDM table sizes.** They measure whether a source *code* resolves, not how many rows any table holds — and the load widened that gap rather than closing it, because rows route by the **target** concept's `domain_id` and a code whose targets span two domains is written to both. The 4,452 mapped `diagnoses_icd` rows became **4,710** target rows across four tables, of which `condition_occurrence` holds **3,824**. The mapping figures above yield none of that; [Building the CDM](#building-the-cdm) does.

### The mapping was hand-checked, and the check is the evidence

**50 codes, 52 lines, 0 mismatches** — reviewed by MF on 2026-08-03, verdict recorded in [`manifests/hand-check-sample.json`](manifests/hand-check-sample.json) beside the sample it was passed over.

The sample is **row-weighted without replacement** (Efraimidis–Spirakis), 25 codes per path, drawn against a frame of 1,451 and 1,228 mapped codes. **Seed `20260803`, fixed before the draw** and recorded as such — a seed chosen after seeing the result selects the result. 50 codes yield 52 lines because every standard target of a sampled code is checked, not just the first. Every case raised was resolved by an **independent Athena lookup against the vocabulary**, not against the manifest being checked.

**Two fidelity findings, neither a mismatch:** seven codes across ICD9CM and ICD10CM collapse onto two generic targets (`1340204`, `438046`); and `715.35`/`715.36` share a generic target but each retains a site-specific one, so site survives — a fan-out, not a loss.

A separate **45-line adversarial set** covers four branches a row-weighted draw under-samples by construction — ICD-9 E-codes, 7-character ICD-10, multi-target and cross-domain codes — since canonicalisation misfires concentrate in rare codes, which is exactly where row weighting does not look. It also returned 0 mismatches and is **deliberately not counted toward the 50**, because a diagnostic set chosen for difficulty is not a random sample and averaging the two would misreport both.

**What this verdict does not cover:** whether a source *row* became the right target *row*. That is a separate criterion, checked since 2026-08-06 by [`sql/checks/etl_row_level.sql`](sql/checks/etl_row_level.sql) and reported under [Row-level correctness](#row-level-correctness-and-how-much-of-it-is-real) — including how much of it could not have failed.

## Building the CDM

```bash
make cdm-ddl STEPS=ddl,primary_keys      # empty shell
make cdm-source                          # the CDM's own metadata row
.venv/bin/python scripts/load_vocabulary.py
make cdm-load                            # the ten v1 tables
make cdm-checks                          # orphan foreign keys
make cdm-ddl STEPS=constraints NO_RECREATE=1
make achilles                            # OHDSI Achilles over the populated CDM
```

**Achilles completes over the populated model — 194 of 194 analyses, 0 schema errors** — and its counts agree with the loader's on all 7 tables it exposes, which is three independent code paths over one model. It evidences nothing about population-level epidemiology, and [`docs/achilles.md`](docs/achilles.md) is explicit about why: 100 patients is not a population, most of the CDM is deliberately empty, and **the calendar axis is an artefact of de-identification** — MIMIC relocates each patient's dates into a random future window, so demo visits span 91 years. Every catalogue entry is classified `interpretable` (181), `date-shifted-uninterpretable` (35) or `out-of-v1-scope` (78), and the results table itself is never committed. **194 executed of 294 in the catalogue** — Achilles runs its own default set (`is_default`), and no analysis-id filter was passed by this project; the 100 non-default analyses never ran and produced nothing.

**The order is the design.** Constraints go last because most of the CDM's foreign keys point at `CONCEPT`, so the load runs in a window where they are not yet enforced — and `make cdm-checks` is the pre-flight for that window, naming every column and row count involved instead of surfacing one opaque `ALTER TABLE` error. `make cdm-load` writes parents before children regardless, so the suite finds nothing because the design is right rather than because nothing was examined.

**v1 is ten tables**, and rows route by the **target concept's** `domain_id` rather than by the table they came from — so `diagnoses_icd` feeds four tables and `prescriptions` feeds two:

| table | rows | source |
|---|---:|---|
| `person` | 100 | `patients` + `admissions` |
| `observation_period` | 100 | derived from admission spans |
| `visit_occurrence` | 275 | `admissions` |
| `death` | 31 | `patients.dod` |
| `condition_occurrence` | 3,824 | `diagnoses_icd`, `Condition` targets |
| `observation` | 817 | `diagnoses_icd`, `Observation` targets |
| `procedure_occurrence` | 36 | `diagnoses_icd`, `Procedure` targets |
| `measurement` | 33 | `diagnoses_icd`, `Measurement` targets — **not labs** |
| `drug_exposure` | 15,128 | `prescriptions`, `Drug` targets |
| `device_exposure` | 9 | `prescriptions`, `Device` targets |

Counts from `manifests/cdm-load.json`. **Counts, not a benchmark** — 100 patients evidence nothing about throughput.

**Target rows exceed source rows, and that is the design rather than a double-count.** 4,506 diagnosis rows produce 4,710 CDM rows: a source code with several `"Maps to"` targets correctly becomes several rows, and 33 rows whose targets span two domains are written to both tables. No precedence rule is applied — ranking one standard concept above another is a judgement this project has no basis for. The manifest reports the two fan-outs separately (`fan_out_across_domains`, `fan_out_within_domain`) because they are different quantities.

**Every source row is accounted for**, in exactly one of three states summing to the total — mapped, unmapped-and-named, or excluded by a stated rule. The loader refuses to commit otherwise, and separately asserts that **no row carrying a mappable code produced zero CDM rows**, which is the inner-join-where-a-left-join-belonged failure.

### Row-level correctness, and how much of it is real

`make cdm-checks` runs [`sql/checks/etl_row_level.sql`](sql/checks/etl_row_level.sql) alongside the orphan-FK suite. It answers a different question from the 50-code hand-check: that check verified a source *code* resolves to the right concept, this one asks whether a source *row* became the right target row.

**Every check reports whether it was capable of failing**, and the headline number is deliberately unflattering:

```
checks_run | capable_of_failing | vacuous | pre_registered_exceptions
        44 |                 18 |      26 |                         4
```

**26 of 44 checks could not have failed.** Two reasons, both computed per run rather than asserted in a comment:

- `VACUOUS-BY-CONSTRUCTION` — `diagnoses_icd` carries **no date column**, so every row routed out of it takes its date from the admission, which is also where the visit window comes from. `condition_occurrence`, `observation`, `procedure_occurrence` and `measurement` have date ≡ `visit_start_date` in **100%** of rows. Containment there is arithmetic, not evidence. `drug_exposure` and `device_exposure` have independent dates and are the only real containment evidence in the build.
- `VACUOUS-BY-CONSTRAINT` — a foreign key already forbids the failure, so the orphan query cannot return non-zero while constraints are applied.

Because the verdict is derived from the data, a future release that gives those tables a date of their own flips them to `REAL` automatically. A comment would have rotted.

**Four pre-registered exceptions**, each named with its mechanism and an **exact** count — 61 and 301 rows for prescription orders outside the admission window (at date and datetime granularity), 7 persons / 56 rows for deaths preceding a last recorded event. The predicate is never loosened; the violations are counted in full. Drift fails the suite **in either direction**, so fixing one of these forces the record to be updated deliberately rather than the exception quietly becoming permanent.

They are classed `source-data-property`, not `sample-artefact` — these are properties of how MIMIC records prescription times and will persist at full scale, so filing them with the sample distortions would falsely predict that more data fixes them.

**Two clauses of the criterion are not in this suite, and it says so in its own output.** Cardinality accounting and no-silent-drops both need the `"Maps to"` join, and a copy of that join in a `.sql` file would be a mapping path outside the guard that walks the Python generating it. Both are enforced at load time by `make cdm-load`, which refuses to commit a load that fails them.

**Race, ethnicity and visit type have no source code to join through.** They come from [`config/source-to-concept.yaml`](config/source-to-concept.yaml), which maps MIMIC's categorical values to **existing** standard concepts, one examinable entry at a time, with values that have no defensible target left at `0` and named. It mints no concept — the loader verifies that against the vocabulary before writing a row. `gender` is deliberately absent from it: `M`/`F` are concept codes in the `Gender` vocabulary, so the ETL joins for them.

**`visit_concept_id` uses two signals, unioned.** `admission_type` is not MIMIC's only record that a patient arrived through the emergency department — `admissions.edregtime` is an ED registration timestamp, and the two disagree on **59 of 275** demo admissions in *both* directions: 53 typed plain Inpatient carry an ED registration before admission, and 6 `EW EMER.` rows assert an emergency-ward admission with no ED timestamps at all. A visit is typed *Emergency Room and Inpatient Visit* when **either** signal asserts ED, because each is evidence of ED involvement and neither absence is evidence against it. The rule can only promote, never demote.

**The visit *window* uses the same timestamp.** `visit_start` is `LEAST(admittime, edregtime)` — care starts at ED registration, not at the later inpatient admission — and `observation_period` widens with it, because moving one without the other would put 14 visits before their own observation period. This turned **797 rows across three tables** from containment checks that could not fail into real ones that pass, and cut datetime violations **301 → 255**. It changes nothing at DATE granularity (61 either way), which is worth knowing before reading too much into it. **This is not the curated lab crosswalk this project declines** — that one would mint 1,401 custom concepts for a source vocabulary that has no `"Maps to"` path at all, and labs stay deferred.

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
