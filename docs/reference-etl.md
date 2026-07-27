# Divergence from the reference ETL

[OHDSI/MIMIC](https://github.com/OHDSI/MIMIC) is the reference MIMIC-IV → OMOP
implementation. This project works **against** it rather than **from** it: its
mapping decisions are the expensive, hard-won part and are credited where
adopted; its stack is not.

This document covers the **structural** divergences — the ones actually settled
by the conformance work in Now #2. Mapping divergences are deliberately absent;
see [Deferred](#deferred-mapping-divergences) below.

All facts about the reference implementation were checked against the
repository on **2026-07-27** and are dated, because they will age.

## A correction to this project's earlier characterisation

Earlier drafts of this repository's README and planning notes described
OHDSI/MIMIC as having "last seen a commit in February 2023" and framed the
divergence partly as working around an abandoned project. **That was wrong.**

Checked against the GitHub API on 2026-07-27:

| | |
|---|---|
| Default branch | `main` |
| Last commit on `main` | **2025-10-20** |
| Recent substantive commits | `Update procedure filter to align with updated birth year`; `correct anchor_year to anchor_age` |

It is an actively maintained project. The correction matters more than the
detail: **the case for diverging cannot rest on the reference being stale,
because it is not.** It has to rest on what the reference targets, which is a
different and more defensible argument — and is the one made below.

Recording the error rather than quietly fixing it, on the same principle that
governs the rest of this repo: a claim in a README is a claim like any other,
and this one was made without being checked.

## Structural divergences

### 1. CDM version — 5.4 here, 5.3.1 there

**Reference:** targets CDM **5.3.1**, evidenced by `etl/ddl/ddl_cdm_5_3_1.sql`
and `etl/ddl/ddl_voc_5_3_1.sql`.

**Here:** CDM **5.4**, DDL taken verbatim from the pinned OHDSI
`CommonDataModel` tag `v5.4.2`.

**Why:** 5.4 is the current supported release. v6.0 exists but carries an
explicit *"CDM v6.0 IS NOT SUPPORTED BY OHDSI TOOLS OR METHODS"*, so the real
choice is between 5.3.1 and 5.4, not between 5.4 and something newer. 5.4 is
chosen because it is current and because the OHDSI tooling this project uses as
its acceptance instrument targets it.

The cost is real and is stated rather than hidden: **a mapping decision taken
from the reference may need adjusting for 5.4's changes**, and that adjustment
is this project's responsibility, not a defect in the reference. Where that
happens, Now #3 will say so per-decision.

### 2. Platform — local Postgres here, BigQuery there

**Reference:** BigQuery, with Python orchestration driving SQL workflows
(`scripts/run_workflow.py`, `conf/*.etlconf`), and an intermediate "ETL dataset"
holding prefixed working tables (`src_`, `lk_`, `cdm_`, `voc_`) before an
`unload` step copies the finished CDM into a separate dataset.

**Here:** local PostgreSQL 16, single database, `mimiciv` staging schema and
`cdm` target schema.

**Why:** three reasons, in order of weight.

1. **Reproducibility without an account.** A stranger can run this end to end
   with Postgres and an open 100-patient dataset. The reference's path requires
   a GCP project and billing before the first row moves.
2. **Cost.** This project's standing constraint is $0 in cloud and API spend.
3. **The deliverable is the pipeline and the data model.** A cloud warehouse
   would demonstrate a different skill than the one being evidenced, and would
   put a billing boundary between a reader and the code.

**What is given up, stated plainly:** the reference's architecture is the
better one at full MIMIC-IV scale, and this project makes no claim otherwise.
`scale_evidence: none` applies here too — nothing about this choice has been
tested against 364,627 patients.

The reference's two-dataset separation (working tables, then a clean unload)
is a good idea that this project has **not** adopted, because with a single
mapping pass into a schema that is dropped and rebuilt there is nothing yet for
it to protect against. If incremental loads arrive (explicitly Later work), it
should be revisited.

### 3. DDL provenance — pinned upstream artefact here, vendored copy there

**Reference:** carries its own `ddl_cdm_5_3_1.sql` in-repo.

**Here:** the four `OMOPCDM_postgresql_5.4_*.sql` files are downloaded
byte-identical from the `CommonDataModel` tag `v5.4.2`, checksummed into
`manifests/checksums-omop-cdm-v5.4.2.json`, and re-verified on every
application. The only transformation at run time is `@cdmDatabaseSchema`
substitution, asserted line-by-line by `tests/test_cdm_ddl.py`.

**Why:** the difference is not the vendoring — both vendor — it is whether the
copy is **pinned and re-verified**. A vendored DDL with no recorded upstream
tag and no checksum cannot be distinguished, later, from a vendored DDL someone
edited. This is the same reasoning that made `config/schema/mimic-2.2.yaml`
generated from a real download: a hand-maintained model verifies the
maintainer, not conformance.

### 4. Vocabulary handling

**Reference:** implements a `vocabulary_refresh` workflow that loads Athena
vocabularies plus **custom concepts generated beforehand** into a working
vocabulary dataset, and its changelog records runs against OMOP vocabularies
`v16-JAN-23`.

**Here:** not yet built — Athena access is gated on a UMLS licence. When it
lands, the Athena vocabulary version will be recorded in the README and the
files will be gitignored and never tracked.

**Divergence already committed to:** the reference's custom-concept generation
is a genuine solution to codes that have no standard mapping. This project's
Now #3 criterion instead requires mapping through Athena
`concept_relationship` `"Maps to"` with **no hand-rolled string matching**, and
reports coverage as a rate with its denominator stated, listing unmapped codes
individually rather than minting custom concepts to close the gap. That is a
deliberate difference in what counts as done: **an unmapped code named is
evidence; an unmapped code given a custom concept is a decision that needs its
own justification.** Whether to adopt custom concepts later is a Now #3
question, and adopting them would require restating coverage.

### 5. Scope

**Reference:** broader — includes waveform handling and a `metrics` workflow.

**Here:** waveforms, clinical notes, FHIR, and any serving surface are
explicitly out of scope. The demo excludes notes in any case.

## Deferred: mapping divergences

**Not yet written, and deliberately so.** Now #3 produces the concept mapping;
documenting divergences from the reference's mapping decisions before making
any of them would be documenting decisions that do not exist yet.

That is the same reasoning that keeps `config/schema/mimic-3.1.yaml` a stub
with null columns rather than a guess: an assumption written down in the shape
of a finding is worse than an acknowledged gap, because it reads as verified.

When Now #3 lands, this section covers, per domain:

- where a mapping decision was **taken from** the reference, and the file it
  came from
- where it was **overridden**, and why
- where CDM 5.4 required a change to a decision that was correct for 5.3.1
