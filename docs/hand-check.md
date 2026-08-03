# 50-code mapping hand-check — method and verdict

Now #3's fourth acceptance criterion:

> **50 mapped rows hand-checked against their source records, zero mismatches**, the check committed.

**Verdict: 0 mismatches across 52 lines. Criterion met** (MF, 2026-08-03).

Every case raised during review was resolved by an **independent** Athena lookup —
source code plus `"Maps to"`, checked against the vocabulary rather than against
what the sample sheet asserted. That independence is the point: a hand-check that
reads the artifact it is checking verifies transcription, not mapping.

## Why concept names do not appear in this document

The sample carries `target_concept_id` and never `target_concept_name`. Concept
names are Athena vocabulary content and fall under the redistribution terms that
keep `vocab/` untracked — a **different licence** from the ODbL boundary that
governs the demo data, and it binds independently. The reviewer's working sheet
carries the names and is written to `review/`, which is gitignored.

The rule this follows is the one already settled for unmapped-code frequencies on
2026-07-30: a code or an id is a public identifier; the vocabulary's description
of it is licensed content. Consequently the findings below name **concept ids**,
and a reader who wants the labels resolves them against their own Athena download.

## What this establishes, and what it does not

**Establishes:** mapping correctness — a source code resolves to the right
standard concept. The failure modes in scope were a mis-canonicalised code (the
ICD dot rule or the NDC zero-pad producing a valid but *different* code), a wrong
per-row vocabulary assignment, and a target that is standard but wrong.

**Does not establish:** ETL row-level correctness — that a given source row became
the right target row, with the right person and dates, neither dropped nor
duplicated. **Nothing is loaded**; all six v1 domains held 0 rows when this check
ran. That is a separate criterion and it activates only once rows exist.

## Method

Drawn by `scripts/hand_check_sample.py`; sample committed as
`manifests/hand-check-sample.json`.

| | |
|---|---|
| Design | Row-weighted without replacement (Efraimidis–Spirakis), proportional to source row frequency |
| Seed | `20260803`, fixed in the script **before** the draw |
| Size | 25 codes per mapping path, **50 codes → 52 lines** (2 drawn codes carry two targets each) |
| Fan-out | **Every** standard target of a sampled code is checked |
| Paths | `mimiciv.diagnoses_icd.icd_code` (ICD9CM/ICD10CM), `mimiciv.prescriptions.ndc` (NDC) |
| Frame | 1,451 and 1,228 mapped distinct codes respectively |

The sampler runs the **production** mapping expression — `mapping.maps_to_sql`
over the production source CTEs — rather than a re-implementation. A check that
exercises different SQL from the pipeline checks the wrong thing.

**Row-weighted, so the sample is unbiased for how much of the data maps
correctly** — the quantity the 98.80% / 97.39% row-coverage figures report. It is
*not* unbiased for the vocabulary surface: rare codes are under-drawn by
construction, and rare codes are exactly where canonicalisation misfires. That
gap is what the adversarial set below exists to probe.

**25/25 rather than proportional to row count.** A proportional split gives
roughly 11 conditions to 39 drugs and leaves the ICD dot rule — worth 4.8% → 100%
of condition row resolution — thinly checked.

## Adversarial set — diagnostic only, not counted toward the 50

45 lines across four categories: `icd9_e_code`, `icd10_7char`, `multi_target`,
`cross_domain`. Kept **separate from the criterion's evidence** because mixing a
targeted bug-hunt into a random sample turns an unbiased estimate into a
selection statistic. No mismatches here either, but its findings are diagnostic
and are recorded as such.

## Findings — both are fidelity notes, neither is a mismatch

The mapping is correct in every case below. These are recorded because they shape
the **load design**, not because anything is wrong with the vocabulary join.

### Finding 1 — administrative collapse, spanning both vocabularies

**Seven source codes route to two generic standard concepts**, verified by
independent `"Maps to"` lookups:

| target concept id | source codes | vocabularies | where |
|---|---|---|---|
| `1340204` | `Z85.46`, `Z86.718`, `Z95.5`, `V10.05`, `V15.52` | ICD10CM ×3, ICD9CM ×2 | 3 in-sample, 2 adversarial |
| `438046` | `E870.0`, `E876.8` | ICD9CM | in-sample |

The first is the **personal-history code family**, not a handful of unrelated
codes — which is what makes it structural rather than incidental. Distinct
clinical histories become one indistinguishable target, and `1340204` is in the
`Observation` domain, so these rows also fall under the cross-domain routing
question. **Post-coordinated detail present in the source code is not recoverable
from the target concept alone**, which is precisely why the ETL row-level
criterion requires `*_source_value` and `*_source_concept_id` on every clinical
row: the mapping stays disputable after the fact rather than being taken on trust.

### Finding 2 — shared generic target, but anatomical site is preserved

`715.35` and `715.36` (ICD9CM) both map to `72990`, a site-unspecified concept.
**Each also carries a second, site-specific target**, so this is a fan-out, not a
loss:

| source code | targets |
|---|---|
| `715.35` | `72990` (site-unspecified) + `444206` (site-specific) |
| `715.36` | `72990` (site-unspecified) + `4324765` (site-specific) |

Both targets are in the `Condition` domain, so unlike Finding 1 this is
domain-preserving. **Because the criterion checks every target of a multi-target
code, both site-specific concepts were in the reviewed set** — a single-target
sampling rule would have shown only the shared generic concept and made this look
like a granularity collapse. That is the fan-out decision paying out.

## Standing constraint on this check

The sample and the review process touch **only code-level fields already present
in the coverage artifacts** — never raw MIMIC row content. No patient or admission
identifier is read, reasoned about, or committed. A process that never reads a
patient record cannot leak one, which closes the question at the source rather
than at the commit.
