# DQD failures, named individually

Every Data Quality Dashboard check that reports `failed == 1` **or**
`isError == 1` is listed here, one entry each, with a written reason. Nothing
is rolled into a pass rate — a residual you can name is evidence, a residual
you summarise is not.

Reconciliation is enforced by `tests/test_dqd_results.py`, which fails **in both
directions**: a failure present in the committed result JSON but absent here,
and an entry here with no corresponding failure in the JSON. Stale entries rot
exactly the way an unenforced convention does.

An **errored** check is not a passed check. DQD's own logic keeps `isError`
separate from `failed`, and so does this document.

## Run under review

| | |
|---|---|
| Result JSON | [`manifests/dqd-cdm-v5.4.2-empty.json`](../manifests/dqd-cdm-v5.4.2-empty.json) |
| Environment | [`manifests/dqd-environment-empty.json`](../manifests/dqd-environment-empty.json) |
| CDM state | **empty** — zero clinical rows; one metadata row in `cdm_source` |
| DQD | 2.8.9 |
| CDM DDL | OHDSI `CommonDataModel` `v5.4.2` |
| Guard | `dqd_evidence: structural-only` |

```
checks executed      2374
not applicable       1908
evaluated             466      (31 tables present + 391 fields present + 44 other)
failed                  1
errored                 0
```

**Counts, never a rate.** On an empty CDM a check whose table has no rows is
marked Not Applicable rather than Passed, so 1,908 of these checks were never
evaluated at all.

> **Do not quote DQD's own headline.** The result JSON's `Overview` block
> reports `percentPassed: 99.96`, because it counts all 1,908 Not Applicable
> checks as passed. That figure is recorded in `dqd-environment-empty.json` under
> `dqd_reported_percent_passed` — with a `do_not_quote` field attached to the
> number itself — so that it is identifiable and never cited. It is not a
> measure of anything about this CDM.

> **The result JSON carries per-check execution times.** They are not a
> benchmark and no timing claim may be drawn from them. `scale_evidence: none`
> applies here as everywhere else.

## Classification

Five classes. A failure must fall into exactly one, and the class determines
what has to happen next.

| Class | Meaning | Obligation |
|---|---|---|
| **defect** | The ETL is wrong. | Fix it. A defect is never closed by documenting it. |
| **sample artefact** | Caused by the 100-patient demo being a sample. | Must be **pre-registered** in [`config/dqd-expectations.yaml`](../config/dqd-expectations.yaml) before the run, with a retirement condition. |
| **vocabulary-not-loaded** | Caused by the OMOP vocabulary being absent, not by the data or the sample. Would fail identically on full MIMIC-IV. | Must state a retirement condition naming what loading the vocabulary changes. |
| **de-identification artefact** | Caused by MIMIC shifting every patient's dates into a synthetic future window. The data is correct; the *check's* premise is not. | Must name the check's absolute assumption and why shifting breaks it. **No retirement condition** — de-identification is permanent. |
| **accepted divergence** | A permanent, deliberate deviation. | Must state why it is permanent, and carries no retirement condition. |

**Why `de-identification artefact` is its own class** *(added 2026-08-06, before
the populated run, so it is a prediction rather than a label found convenient
afterwards)*. It is not a sample artefact: it has nothing to do with patient
count and **more data makes it worse, not better**, so filing it there would
falsely predict that full MIMIC-IV fixes it. It is not a defect: no ETL code is
at fault and the dates are exactly what the source supplies. And it is not an
accepted divergence: nothing was deliberately diverged from — the check is
right in general and wrong about *this* source.

The mechanism is narrow and worth stating precisely, because it does **not**
affect most temporal checks. MIMIC shifts each patient's dates **consistently**,
so every *relative* comparison survives intact — `plausibleAfterBirth`,
`plausibleBeforeDeath`, `plausibleDuringLife`, `plausibleTemporalAfter`,
`plausibleStartBeforeEnd` and `withinVisitDates` all compare two shifted dates,
and the shift cancels. **Their results are genuine and are classified normally.**

What breaks is any check against an **absolute calendar bound**. DQD's shipped
v5.4 field thresholds give every date field:

```
plausibleValueLow  = '19500101'                threshold 1%
plausibleValueHigh = DATEADD(dd,1,GETDATE())   threshold 1%
```

The demo's dates run **2110-04-11 to 2201-12-11**, so the 1950 floor passes on
all 29 applicable v1 fields, and the "no later than tomorrow" ceiling fails on
all **31**. That is the whole of this class, and it was identified from the
threshold file *before* running rather than discovered in the output.

**Why `vocabulary-not-loaded` is its own class rather than a kind of sample
artefact.** The distinction is not bookkeeping. A sample artefact is a
statement about the 100-patient demo and disappears when the data grows. The
failure below has nothing to do with patient count — it would fail identically
against full MIMIC-IV with the vocabulary unloaded. Filing it as a sample
artefact would attribute it to the wrong cause and would predict, falsely, that
the full-data run fixes it. Filing it as a defect would be equally wrong: no
ETL code is at fault. So it gets an honest home, and a future failure of the
same kind has somewhere to go that does not require distorting it.

For the same reason it is **not** recorded in `config/dqd-expectations.yaml`,
which is specifically the pre-registration of sample artefacts.

---

## 1. `field_isforeignkey_cdm_source_cdm_version_concept_id`

**Class: vocabulary-not-loaded**

| | |
|---|---|
| Check | `isForeignKey` (FIELD level) |
| Table / field | `CDM_SOURCE` . `CDM_VERSION_CONCEPT_ID` |
| Category | Conformance → Relational (Verification) |
| SQL | `is_foreign_key.sql` |
| Violated | 1 of 1 rows (100%), threshold 0% |
| `isError` | 0 — the check ran correctly and the failure is real |

> The number and percent of records that have a value in the
> CDM_VERSION_CONCEPT_ID field in the CDM_SOURCE table that does not exist in
> the CONCEPT table.

### What happened

`cdm_source.cdm_version_concept_id` is set to **`0`**, and `CONCEPT` is empty,
so the value does not resolve. DQD is correct: this is a genuine referential
failure, reported accurately.

### Why the value is 0

Not an oversight, and not a placeholder chosen for convenience. The CDM 5.4
field specification says this value must be obtained by lookup:

```sql
SELECT * FROM concept WHERE vocabulary_id = 'CDM' AND concept_class = 'CDM'
```

That requires the Athena vocabulary, which is not yet available — the download
is gated on a UMLS licence. The available options were:

1. **Guess an integer.** Rejected. An unverified number written into a
   committed artefact is indistinguishable, later, from a verified one. This is
   the same reasoning that keeps `config/schema/mimic-3.1.yaml` a stub with
   null columns rather than a plausible guess.
2. **Insert a fabricated `CONCEPT` row** so the key resolves. Rejected, and
   more firmly: a hand-made vocabulary row is exactly the kind of thing that
   later reads as real data.
3. **Use `0`** — OMOP's own *"no matching concept"* — and let the check fail
   honestly. Chosen.

`0` is not merely the least-bad option. It is semantically correct for "not yet
determined", and it satisfies this foreign key **without modification** once
the vocabulary is loaded, because concept `0` exists in the Athena `CONCEPT`
table. The value does not need to change for the key to resolve; it needs to
change because a real CDM version concept is more informative than `0`.

### Why this is not a sample artefact

It is unrelated to the demo being 100 patients. Run against full MIMIC-IV with
the vocabulary unloaded, this check fails identically, for the identical
reason. Patient count is not a variable in it.

### Why this is not a defect

No ETL code produced this value from source data — there is no mapping path
involved. It originates in `config/config.yaml`
(`cdm.source_metadata.cdm_version_concept_id`), where it is documented as
unverifiable, and it is locked by
`tests/test_cdm_source.py::test_unverifiable_vocabulary_values_are_still_flagged_as_such`
so that anyone filling in a real concept id is obliged to retire the note
calling it unknown at the same time.

### Retirement condition

**Retired when the Athena vocabulary is loaded and
`cdm.source_metadata.cdm_version_concept_id` is set to the concept id looked up
from `CONCEPT` (`vocabulary_id = 'CDM'`, `concept_class = 'CDM'`) rather than
left at `0`.**

At that point this check passes without any change to ETL logic. If it still
fails after the vocabulary is loaded and the lookup performed, it is no longer
a `vocabulary-not-loaded` failure — it is a **defect**, and must be reclassified
rather than carried forward.

This is a Now #3 task. It is not a detail to fill in quietly.

---

## Related: what this run could not exercise

Not failures, so not listed above — but they are the reason the failure count
is 1 rather than a larger number, and omitting them would make that 1 look more
meaningful than it is.

- **1,908 checks were Not Applicable** because their table is empty. Almost
  every plausibility, completeness and temporal check is in this group. They
  did not pass.
- **Concept-level checks are Not Applicable** via `conceptIsMissing`, because
  the vocabulary tables are empty — the same root cause as failure 1, showing
  up as absence rather than as a failure.
- **The orphan foreign-key suite is vacuous in this state.** DQD ran against a
  CDM with constraints deferred (they cannot be applied while `cdm_source`
  references an empty `CONCEPT` — see `src/mimic_omop/cdm/source.py`). The
  constraints were separately proved to apply cleanly to an empty schema:
  `manifests/cdm-ddl-applied.json`, 39 tables / 28 primary keys / 70 indices /
  176 foreign keys.
- **DQD checks 31 of the CDM's 39 tables** — it applies no table-level checks
  to the 8 vocabulary tables. That 31 is unrelated to the 31 MIMIC source
  tables in the staging schema; the coincidence is noted so the two are never
  conflated.
