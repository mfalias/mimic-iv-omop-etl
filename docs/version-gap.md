# MIMIC-IV v2.2 (demo) → v3.1 (full): what changes

Checked against PhysioNet release notes and the verified v2.2 demo download, 2026-07-27.

## What does *not* change

**No tables were added, removed, or renamed** between v2.2 and v3.0/v3.1. The `hosp` and `icu` module structure is unchanged. This is what makes the swap config-shaped rather than a rewrite.

## What does change

| | demo v2.2 | full v3.1 |
|---|---:|---:|
| Patients | 100 | 364,627 |
| Admissions | 275 | 546,028 |
| ICU stays | 140 | 94,458 |
| Size | 15.5 MB | ~7 GB |
| Access | open (ODbL) | credentialed |

v3.0 added records from 2020–2022. **v3.1 fixed bugs** in `d_labitems`, `labevents`, `diagnoses_icd`, `icustays` and others — data corrections, not schema changes.

## The sampling difference, which matters more than the size

**All 100 demo patients have at least one ICU stay** (verified 100/100 against `icustays` joined to `patients`). Full MIMIC-IV has 364,627 patients against 94,458 ICU stays, so the majority of real patients are **hospital-only**.

The demo therefore contains **zero hospital-only patients**, and any code path specific to an admission without an ICU stay never executes against it. That is covered by a synthetic fixture and flagged `hosp_only_admissions: untested-on-demo` rather than left silent.

Second sampling artefact: **the `d_` dictionary tables ship complete, not subset.** `d_icd_diagnoses` carries 109,775 rows against 1,472 distinct ICD codes actually used in `diagnoses_icd`. Any mapping-coverage rate must use **codes used** as its denominator; coverage over dictionary size is meaningless.

## What column-level equality is *not* established

PhysioNet documents the table set as unchanged. It does **not** document column-level equality, and this has not been verified against a real v3.1 release.

`config/schema/mimic-3.1.yaml` is therefore committed as a **stub with null column lists**, and the loader refuses `version: "3.1"` until it is generated from a real download:

```bash
make schema-spec MIMIC_VERSION=3.1
```

Filling that spec by assuming it matches v2.2 would defeat the conformance gate — the gate's whole value is that the spec is ground truth rather than an expectation.
