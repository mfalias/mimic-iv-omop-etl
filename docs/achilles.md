# Achilles over the populated CDM

`make achilles` runs [OHDSI Achilles](https://github.com/OHDSI/Achilles) against the built model. It has been run twice, against two different CDM states, and **both records are kept** because they evidence different things:

| run | record | what it evidences |
|---|---|---|
| empty CDM, 2026-07-27 | `manifests/achilles-smoke.json` | a second, independent OHDSI tool **accepts this CDM's structure** — 182 of 183 analyses, 0 schema errors |
| populated CDM, 2026-08-06 | `manifests/achilles-populated.json` | Achilles **completes** its full battery over real rows — 194 of 194, 0 schema errors |

The empty run did *not* complete: analysis 2004 divides by a patient count that was zero by construction. That was recorded as a criterion amendment rather than worked around, and the populated run is what closes it — with 100 persons, the division is defined and the battery finishes.

## What this run does and does not evidence

**It does evidence** that a third-party tool computes its whole descriptive battery over this model without modification, and that its counts agree with the ETL's own.

**It does not evidence anything about population-level epidemiology.** Three separate reasons, and only the first is the obvious one:

1. **100 patients is not a population.** `scale_evidence: none`, as everywhere else in this repo.
2. **The calendar axis is an artefact of de-identification.** MIMIC relocates each patient's dates into a random future window. In the demo, visit dates span **2110-04-11 to 2201-12-11 — 91 years** — and birth years run **2030 to 2149**. Any Achilles analysis keyed on year or month therefore describes the shifting, not clinical reality.
3. **Most of the CDM is deliberately empty.** v1 loads 10 tables.<!-- visit_start moved to LEAST(admittime, edregtime) on 2026-08-06; Achilles was re-run and its classification and loader cross-check were unchanged. --> Analyses over `cost`, `payer_plan_period`, `provider`, `location`, `care_site`, `note`, `condition_era` and `drug_era` return nothing because those tables are out of scope, not because the data is missing.

Point 2 is the dangerous one. An empty result is obviously empty; **a date-shifted trend looks like a finding.** That is why it is labelled rather than dropped.

## The three classes

Every analysis is classified in `manifests/achilles-populated.json`:

| class | in catalogue | executed | never run | produced rows | meaning |
|---|---:|---:|---:|---:|---|
| `interpretable` | 181 | 109 | 72 | 96 | in scope, not keyed on calendar time |
| `date-shifted-uninterpretable` | 35 | 34 | 1 | 32 | numbers exist; the time axis is synthetic. **Not quotable.** |
| `out-of-v1-scope` | 78 | 51 | 27 | 1 | the category's CDM table holds no rows. Empty **by construction**, not a finding. |
| **total** | **294** | **194** | **100** | **129** | |

### Two denominators, and why they differ

**294 is the catalogue. 194 is what executed.** They are different measurements and the first version of this page put them side by side without saying so.

`Achilles::achilles()` with `analysisIds = NULL` runs its **default** set, and `achilles_analysis.is_default` splits the catalogue exactly **194 / 100**. The 100 non-default analyses were never executed: they produced no rows in either results table and no `achilles_performance` entry.

This is Achilles' own curation, not a filter this project applied and not a schema-applicability judgement. Verified three ways:

- `achilles_performance` holds **194** rows — one per default analysis
- **0** default analyses lack a performance row
- **0** performance rows lack a catalogue entry

So nothing was skipped silently: `outcome: completed`, 0 schema errors, and the executed counts sum to 194 exactly (109 + 34 + 51).

**One error did occur and was swallowed, and `schema_errors: 0` would not have caught it.** On the first run against a fresh results schema, Achilles emits a malformed statement — `drop index cdm_results.` — and DatabaseConnector writes an `errorReportSql.txt`. It is non-fatal, internal to Achilles' index handling, and does not recur once the tables exist. It is **not** a schema error against this CDM: the `schema_errors` counter greps for *does not exist* and *undefined column*, and this is a syntax error in SQL Achilles generated for itself. Named here because "0 schema errors" is a narrower claim than "nothing went wrong", and the difference should not have to be rediscovered. That file is now gitignored; one copy was committed unintentionally in `528dcab` and carries no path, secret or demo data.

**Scope is derived, not declared.** A category is in scope when the CDM table it describes actually holds rows — read from the database on every run. So if v1 later loads `visit_detail`, its 15 analyses reclassify themselves with nobody editing a list. v1 has already widened twice (six domains → eight → ten tables), and a hardcoded roster would have rotted both times.

**No analysis-id filter was passed by this project.** Achilles accepts one and it was deliberately not used, on the precedent set when the empty run's failing analysis was left in: *using it to avoid awkward output is selecting the evidence to fit the criterion*. Classification happens in the artifact, after the fact, where a reader can see what was classified and disagree.

That is not the same as *"all 294 ran"* — an earlier version of this page said so and it was wrong. Not filtering is the deliberate act; running 194 is Achilles' default, described above.

**`analyses_producing_rows` counts both `achilles_results` and `achilles_results_dist`.** The first version counted only the former, which undercounted it at 104 against an actual 129 — an analysis writing only distribution rows looked as though it produced nothing.

### The one out-of-scope analysis that produced rows

Analysis **1326**, *"Number of records by domain by visit_detail_concept_id"*, is categorised `Visit Detail` and so lands in `out-of-v1-scope` — yet it returns 6 rows. Not a defect: it reports on **in-scope clinical records**, stratified by a `visit_detail_concept_id` that is 0 for all of them because `visit_detail` is empty.

It is the one case where the category-based scope rule and an analysis's actual subject disagree, and it is recorded rather than special-cased. Carving an exception for it would be the start of a roster the derivation exists to avoid.

## Cross-check against the loader

The part of this run that is evidence about the **ETL** rather than about the toolchain. Achilles counts the CDM independently of `src/mimic_omop/cdm/etl.py` and of the SQL suites, so agreement is three code paths over one model — the same shape of check that caught the accounting defect on 2026-08-06, where two paths disagreed by exactly one row.

**7 tables compared, 0 disagreements.** `person` from analysis 1; the six clinical tables from analysis 1326. `observation_period`, `visit_occurrence` and `death` are not covered — Achilles' default battery does not expose an unstratified record count for them, and inventing one would mean writing the query this check exists to be independent of.

## Why the results table is not committed

`cdm_results.achilles_results` **stays in Postgres and is never committed**, the same treatment `vocab/` and `data/` get.

It holds per-concept frequency counts over real demo records — *"this concept occurs N times in these 100 patients"* — which is exactly the class the [2026-07-30 licensing decision](mapping-coverage.md) withheld: codes are published, frequencies are not. `manifests/achilles-populated.json` carries counts **of analyses**, never a value **from** one.

`smallCellCount` is therefore `0`. Suppression would protect nothing when nothing is published, while making the local artifact incomplete for inspection. **Not committing is a clearer boundary than a threshold nobody has justified for this dataset.** If output is ever published, choosing that threshold is part of that decision, not this one.

## Running it

```bash
make r-install     # once; needs a JDK, see docs/dqd-setup.md
make achilles
```

The run takes seconds at demo scale. That is not a performance claim — `scale_evidence: none`, and 20,353 rows is not a benchmark.
