# Data Quality Dashboard — setup, and what an empty-CDM run evidences

The OHDSI [Data Quality Dashboard](https://github.com/OHDSI/DataQualityDashboard)
is this project's acceptance instrument. The point of a common data model is
that someone else's tools run against it unmodified; DQD is how that gets
tested rather than asserted.

## R is required. So is a JVM. There is no Python path.

Stated plainly because the alternative is tempting and would be dishonest.

DQD imports `rJava` **directly**, and its two dependencies both declare a Java
system requirement — checked against the packages' own `DESCRIPTION` files on
2026-07-27:

| Package | Version | Declares |
|---|---|---|
| `DataQualityDashboard` | 2.8.9 | `Imports: … rJava, SqlRender (>= 1.10.1)`, `Depends: DatabaseConnector (>= 2.0.2)` |
| `SqlRender` | 1.19.5 | `Imports: rJava`, `SystemRequirements: Java (>= 8)` |
| `DatabaseConnector` | 7.2.0 | `Imports: rJava, SqlRender`, `SystemRequirements: Java (>= 8)` |

DatabaseConnector does offer a DBI escape hatch (`createDbiConnectionDetails`)
that avoids the JDBC driver, so it is reasonable to hope the JVM is avoidable.
**It is not:** SqlRender's translation step needs the JVM, and DQD loads
`rJava` itself regardless of how the connection was made.

**This project does not write a Python substitute.** Re-deriving DQD's checks
in SQL from its check-description CSV would produce something that tests this
author's reading of those definitions — the exact failure mode that pinning the
CDM DDL and generating the source schema spec exist to prevent. The claim being
evidenced is that *someone else's* tool runs against this model unmodified. A
hand-rolled equivalent does not weaken that claim; it inverts it.

DQD does have a `sqlOnly = TRUE` mode that emits SQL without executing it. That
is useful for inspection and is **not** a substitute for a run, and is not used
as one here.

## Install

Two steps need a password and so are not scripted:

```bash
brew install --cask temurin@17     # arm64 JDK, to match arm64 R
sudo R CMD javareconf
```

**The arm64 point is the one that costs an afternoon.** An x86 JDK builds an
`rJava` that will not load into arm64 R, and the error does not say so. Check
with `R --version` (expect `aarch64-apple-darwin20`) and `java -version`.

There is a related trap: `R CMD config JAVA_HOME` may report a path baked in by
the CRAN build machine — on this machine it reported
`/Library/Java/JavaVirtualMachines/jdk-11.0.18+10`, a JDK that was not
installed. R therefore *appears* to have Java configured while
`/usr/libexec/java_home` fails outright. `javareconf` is what corrects this.

Then:

```bash
make r-install
```

which installs `rJava`, `ParallelLogger`, `SqlRender`, `DatabaseConnector`,
`DataQualityDashboard` (pinned to tag `v2.8.9`), `Achilles`, and the PostgreSQL
JDBC driver. It refuses to proceed without a working JVM rather than failing
later inside a package build.

Set `DATABASECONNECTOR_JAR_FOLDER` in `~/.Renviron` so later runs find the
driver.

## Run

```bash
make dqd        # Data Quality Dashboard
make achilles   # Achilles smoke test
```

Both read `config/config.yaml` for the database and schema, so the R side
observes the same configuration boundary as `src/` — otherwise the "swapping to
full MIMIC-IV is a config change" claim would be false for exactly the tooling
that is supposed to verify the model.

Outputs land in `manifests/`:

| File | What |
|---|---|
| `dqd-cdm-v5.4.2-empty.json` | DQD result JSON, verbatim |
| `dqd-environment-<state>.json` | R, JDK and OHDSI package versions, plus counts. State-named so a populated run cannot overwrite the empty run's record |
| `achilles-smoke.json` | Achilles outcome, labelled non-evidentiary |

The result file is named from the CDM state actually observed (`empty` or
`populated`), determined by counting `person` rows — not from a flag someone
forgets to change. The two produce very different evidence and must never land
in the same file.

### The result JSON is committed verbatim, and it is large

`dqd-cdm-v5.4.2-empty.json` is about **4 MB** — mostly `queryText`, repeated
across 2,374 checks. It is committed **unedited**, and that is deliberate:
"verbatim except for the parts I removed" is not verbatim, and pruning it would
apply exactly the judgement the artefact exists to remove. Four megabytes is
trivial beside the dataset this repository gitignores.

**Re-running rewrites every per-check `executionTime`, plus the run
timestamps.** A re-run therefore produces a large diff by construction, even
when nothing about the CDM changed. That is a reason to **re-run only when the
CDM actually changes** — not a reason to strip the file. A diff that is large
because the model changed is informative; a diff that is large because someone
re-ran the same check suite is noise, and the cheapest way to avoid it is not
to generate it.

Those timings are **not a benchmark** and no timing claim may be drawn from
them. `scale_evidence: none` applies here as everywhere else.

## What an empty-CDM run evidences — and what it does not

This is the Now #2 conformance step: the DDL applies, the constraints hold, and
the tooling runs against an empty but valid CDM. Mapping is Now #3.

**On an empty CDM, essentially every row-level check resolves to Not
Applicable — not to Pass.** From DQD's own `calculateNotApplicableStatus.R`:
`tableIsEmpty` is derived from `measureValueCompleteness` returning
`numDenominatorRows == 0`, and any check on an empty table returns *not
applicable* before any other rule is consulted.

What remains genuinely evaluated is the two check types the package
special-cases so they never go NA while their table exists:

- **`cdmTable`** — is every expected table present (explicitly *"should never
  be marked as NA, no matter what"*)
- **`cdmField`** — is every expected field present (NA only if the table itself
  is missing)

Everything else — `isRequired`, `cdmDatatype`, `isPrimaryKey`, `isForeignKey`,
`standardConceptRecordCompleteness`, every plausibility and temporal check —
has a zero denominator and returns NA.

**Consequence, and the reason results are recorded as counts:** a pass rate over
an empty CDM approaches 100% and means nothing, because the denominator is
empty. The recorded figures are therefore

> *N* tables present, *M* fields present, *K* checks Not Applicable, 0 errors

and never a rate. This is the same discipline as `scale_evidence: none`: a
number that does not mean what it appears to mean is worse than no number.

### Guards carried by this run

Alongside the two standing project guards:

```
scale_evidence:        none
hosp_only_admissions:  untested-on-demo    # ← retired for v1 2026-08-06, no branch to defend
dqd_evidence:          structural-only     # ← retired 2026-08-06 by the run below
```

The values above are what *this* run carried and are left as written. The
annotations mark guards retired since.

**`dqd_evidence: structural-only` is retired, and this is the event that
retired it.** `make dqd` ran against the populated CDM on **2026-08-06** in 70
seconds: **2,374 checks · 1,325 not applicable · 1,049 evaluated · 30 failed ·
0 errored**, recorded in
[`manifests/dqd-environment-populated.json`](../manifests/dqd-environment-populated.json)
with `dqd_evidence: populated`. All 30 failures are named individually with a
class in [`docs/dqd-failures.md`](dqd-failures.md). The structural-only label
applied to the empty run and still describes it accurately; it no longer
describes the project's DQD evidence, which is now over real rows.

Stated as a completed event with its date, counts and artefact, because the
earlier version of this line was the opposite: it read *"← retired by the Now #3
populated run"* while that run had not happened, describing an anticipated
retirement in language indistinguishable from a real one. That was corrected on
2026-08-06 before this run, and the general lesson is recorded below.

> **A guard annotated with the event that *will* retire it reads, later, as
> though that event occurred.** `hosp_only_admissions` above is a real
> retirement — the event happened, and it carries a reason and a reopen
> condition. `dqd_evidence` was an anticipation wearing the same clothes for
> nine days. A retired-by note is only safe once the retiring event is in the
> past, which is why this one names a duration, a date, five counts and a file.

The general point, since this is the second instance in one session: **a guard
annotated with the event that *will* retire it reads, later, as though that
event occurred.** `hosp_only_admissions` below is a real retirement — the event
happened and is recorded with its reason and its reopen condition. This one was
an anticipation wearing the same clothes.

`hosp_only_admissions` was retired because `visit_occurrence` derives from
`admissions` alone and never reads `icustays` — there is no untested branch for
a fixture to defend in v1. Reopen if a derivation ever consults `icustays`.

### Also not exercised here

**The vocabulary tables are empty.** The Athena download is gated on a UMLS
licence, so `concept`, `concept_relationship` and the rest exist but hold no
rows. Concept-level checks resolve Not Applicable via `conceptIsMissing`. This
is recorded rather than glossed, because a reader seeing *not applicable*
against a concept check will otherwise assume it passed.

**The orphan foreign-key suite is vacuous here.** While the constraints are
applied Postgres enforces them, so `sql/checks/orphan_foreign_keys.sql`
necessarily reports zero across all 176 keys. That proves the constraints are
present, not that data is sound. The suite earns its keep in Now #3, where
constraints are deferred until after the load and it becomes the pre-flight
naming which columns would fail.

## Achilles — a criteria amendment, recorded not absorbed

Now #2's original acceptance wording asked that **"Achilles runs to completion
and its output is committed"**. Against an empty CDM every Achilles analysis is
empty, for the same zero-denominator reason DQD's checks are Not Applicable. It
would run to completion and evidence nothing about data.

**First amendment.** Now #2 requires Achilles to run to completion without
error against the empty CDM, output labelled non-evidentiary; Now #3 carries the
substantive criterion of Achilles analyses over populated data.

**Second amendment — because the first one turned out not to be true.**

Achilles does **not** run to completion against an empty CDM. The run stops at
**analysis 2004** (*"Number of distinct patients that overlap between specific
domains"*) with `ERROR: division by zero`, because that analysis divides by the
number of persons, which is zero by construction here.

Measured, not inferred:

```
analyses started        183
analyses completed      182
schema errors             0
failed analysis        2004   division by zero
CDM structure accepted TRUE
```

So the criterion is amended a second time, to what the evidence actually
supports:

> **Now #2 requires that Achilles accepts the CDM structure** — evidenced by
> 182 of 183 analyses executing with **zero schema or column errors** — **with
> completion deferred to Now #3**, since analysis 2004 divides by a patient
> count that is zero by construction on an empty model.

**The failing analysis was deliberately not excluded.** Achilles accepts an
analysis-id filter, and passing one would have produced a green "runs to
completion". That would be selecting the evidence to fit the criterion, which
is the move this repository exists to avoid. The criterion was changed instead,
because it is better for a criterion to be *true* than *met*.

The distinction the run actually turns on is between a **structural** failure
and an **arithmetic** one. A schema or column error would mean Achilles rejected
the model — that is the claim under test, and it would be a real failure. A
division by zero means Achilles accepted the model and then divided by an empty
patient count. `manifests/achilles-smoke.json` records which of the two
happened, in a `failure_class` field, rather than leaving a reader to infer it
from an error string.

Both amendments are recorded rather than absorbed quietly, because they are
changes to the criteria, not readings of them. No count from the smoke run is
quotable as a result.

## How failures are named

Every DQD check that reports `failed == 1` **or** `isError == 1` is listed
individually in [`docs/dqd-failures.md`](dqd-failures.md), classified as:

- **defect** — the ETL is wrong; fix it
- **sample artefact** — caused by the demo being a 100-patient sample.
  Pre-registered in `config/dqd-expectations.yaml`, with the condition that
  retires it at full scale
- **vocabulary-not-loaded** — caused by the OMOP vocabulary being absent, not
  by the data or the sample. Would fail identically on full MIMIC-IV, so it is
  *not* pre-registered as a sample artefact; it states a retirement condition
  naming what loading the vocabulary changes
- **accepted divergence** — permanent, with the reason, and no retirement
  condition

The third class exists because the empty run produced exactly one failure that
fits nowhere else: `cdm_source.cdm_version_concept_id` cannot resolve into an
empty `CONCEPT` table. It is not a defect — no ETL code produced it — and it is
not a sample artefact, because patient count is not a variable in it. Forcing
it into either category would have recorded the wrong cause.

An errored check is not a passed check, and DQD's own logic keeps `isError`
separate from `failed`; so does the doc.

`tests/test_dqd_results.py` reconciles the committed result JSON against the
doc and **fails in both directions** — a failure missing from the doc, and a
doc entry with no corresponding failure. Stale entries rot exactly the way an
unenforced convention does. The test never reads a pass rate, so the criterion
cannot be satisfied by summarising.

`config/dqd-expectations.yaml` is written **before** the populated run and is
empty for Now #2. That is the point: classifying a failure as a sample artefact
after seeing it fail is post-hoc rationalisation and is indistinguishable, in
the committed artefact, from excusing a real defect.

## Open question for Now #3, not for now

The empty run's result JSON contains only zeroes and check metadata, so it
raises no licensing question. **The populated run's JSON will carry aggregate
counts derived from real demo records**, and whether those may be committed
under the demo's ODbL share-alike terms needs checking against
[`docs/licensing.md`](licensing.md) rather than assuming. Aggregate counts are
plausibly not a "substantial part" of the database — but that is a judgement to
make explicitly, and it is exactly the kind of thing that looks like ordinary
documentation right up until it is not.
