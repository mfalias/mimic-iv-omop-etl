# mimic-iv-omop-etl — repo conventions

MIMIC-IV → OMOP CDM 5.4 ETL. The deliverable is **the pipeline and the data model**, not a clinical finding. No cohort study, no model, no analysis on top.

## Working principles

- **State success criteria before drafting; self-critique against them before delivering.** Code, docs, and plans alike.
- **Verification method belongs inside the criterion.** "The mapping is correct" is not a criterion. "DQD result JSON committed, every failure named in `docs/dqd-failures.md`" is.
- **Verify, don't recall.** Read the file, run the check. This repo exists because assumptions about clinical data are expensive.
- **Surgical changes.** Touch only what the task requires.
- Commit only when asked. ~~Don't push unless told.~~ **Push rule changed 2026-08-03** (decision in the vault; old wording struck, not deleted, on the `text-to-sql-eval-harness` precedent of 2026-07-31). **The test is verified-and-stable.** Three branches, and they are exhaustive by design — a fourth case is a gap in the rule, not a judgement call to make in the moment:
  - **A closed Now-milestone criterion pushes automatically** — `make check` green *and* the verdict recorded in a committed artifact. No one needs to be asked.
  - **A gate-green infrastructure or tooling change pushes on completion** — `make check` green and the change complete and stable. Guards, Makefile targets, conventions, scripts. *(Added 2026-08-03, the same day, after commit `a383ab9` fell between the first two branches. A "verdict" was never the criterion; it is just the shape verified-and-stable takes when the work is a criterion close. Tooling reaches the same bar without producing a verdict, so it gets its own branch rather than a standing exception.)*
  - **WIP commits are held and batched.** Scaffolding, half-built modules, anything whose criterion is still open.
  - **`make preflight` runs before every push, and a non-zero exit blocks it.** This is the actual safety gate, not the human pause. It became a script on the same day for exactly that reason: while someone had to be asked, the asking *was* the gate — the pre-flight had run **twice in the repo's life**, and not on the 2026-07-31 push. Removing the pause without automating the check would have left no gate at all.
- **No trailers by standing rule** — neither a co-author nor a session link is added automatically.
- Run through the venv with the src path: `.venv/bin/python -m …`, tests with `.venv/bin/python -m pytest -q`.
- **Model choice.** Opus for mapping decisions, the three guards, licensing-adjacent docs, and any conformance criterion. Sonnet for loader plumbing, config wiring, and tests with a stated expected row count. If work surfaces a decision mid-task, stop and raise it rather than deciding it on whichever model is loaded.

## Two hard boundaries

**1. Data never leaves this repo.** The MIMIC-IV demo is ODbL v1.0, and share-alike binds derivative databases — the built CDM is one. So: `data/` gitignored, no dumps or CDM exports in commits or releases, **synthetic rows in documentation, never real demo rows**. That last one is the trap: it looks like ordinary documentation. Reasoning in `docs/licensing.md`; read it before adding any example output.

**2. No clinical claim of any kind.** This is infrastructure. No result about patients is produced or implied, in code, docs, or commit messages.

## What the demo cannot evidence

Three guards, and they are not interchangeable:

- **`scale_evidence: none`** — 100 patients. No claim about volume, throughput, ingest time, or query performance, anywhere, until full MIMIC-IV access lands.
- ~~**`hosp_only_admissions: untested-on-demo`** — all 100 demo patients have ≥1 ICU stay; full MIMIC-IV is majority hospital-only. That branch never executes here, so it is covered by a **synthetic fixture** rather than merely disclosed. An untested branch is a correctness risk, not a claim you can decline.~~ **→ RETIRED FOR v1, 2026-08-06** (decision in the vault; old wording struck, not deleted, on the push-rule precedent above). Two things were wrong with it. **The fixture never existed** — `tests/fixtures/` has only held `.gitkeep`, so "is covered by" was false for the guard's whole life. And **there is no branch to cover**: `visit_occurrence` and `observation_period` derive from `admissions` alone and never read `icustays`, because ICU stays are `visit_detail`, which is out of v1 scope. Writing the fixture now would produce a test that passes without exercising anything — the exact vacuous-pass pattern `sql/checks/etl_row_level.sql` exists to expose. **Reopen if a derivation ever consults `icustays`, or v1 gains `visit_detail`.** The manifest records the retirement with its reason and reopen condition, and a test asserts both.
- **Mapping coverage denominators are codes *used*, never dictionary size.** `d_icd_diagnoses` ships complete: 109,775 rows against 1,472 codes actually used.

Synthetic fixtures prove the code matches intent, never that intent is right. Label them as such wherever a number derived from them appears.

## Configuration discipline

`config/config.yaml` is the only place data paths, versions, and URLs live. **No path literal, version literal, or URL anywhere under `src/`.** This is what makes "swapping to full MIMIC-IV is a config change" testable rather than asserted — and it is enforced by test, not by convention.

Schema specs (`config/schema/mimic-<version>.yaml`) are **generated from real downloads**, never hand-written. `mimic-3.1.yaml` is a deliberate stub with null columns; the loader refuses that version until it is generated.

## Layout

```
config/     config.yaml + per-version schema specs (the conformance gate)
src/        mimic_omop package; ingest/ now, cdm/ and mapping/ when those Nows start
sql/        ddl/ generated from OHDSI CommonDataModel; checks/ FK integrity suite
tests/      pytest; fixtures/ holds synthetic data only
docs/       licensing, version-gap, reference-etl, vocabulary-setup
manifests/  committed row counts and checksums
data/       GITIGNORED — never tracked
```
