# Licensing — why data never leaves this repository

**The rules are short; the reasoning is what protects them.** A future contributor reading only the rules will not know which edits are licence-relevant — and the specific trap here is that the risky edit looks like ordinary documentation.

## The situation

The [MIMIC-IV Clinical Database Demo v2.2](https://physionet.org/content/mimic-iv-demo/2.2/) is licensed under the **Open Data Commons Open Database License v1.0 (ODbL)**. It is openly accessible — no credentialing — and commercial use is explicitly permitted.

**ODbL carries share-alike, and it binds derivative databases.** The OMOP CDM this pipeline builds *is* a derivative database: it is substantially derived from the licensed database and reorganised, not merely a report about it.

So publishing the built CDM would oblige it — and anything derived from a fork of it — to be ODbL or a compatible licence. That is a licensing decision taken on behalf of every future user of this repository, in exchange for very little.

## The decision

**Publish the code. Never publicly convey the database.**

Because no derivative database is ever conveyed, share-alike is never triggered, and the code can be Apache-2.0.

Concretely:

| Rule | Why it exists |
|---|---|
| `data/` is gitignored and never tracked | Source files and built CDM alike. This is a licensing boundary, not repo hygiene — hence the comment at the top of `.gitignore`. |
| No `pg_dump`, CDM export, or database file in a commit or release | These are the database, in the plainest sense. A GitHub release asset counts as public conveyance. |
| **Documentation uses synthetic illustrative rows, never real demo rows** | The non-obvious one. Adding a "sample output" table to a README with real mapped records looks like documentation and is arguably conveying database contents. Synthetic rows cost nothing and remove the question entirely. |
| ODbL notice + MIMIC citation in the README | Attribution is required regardless of everything above. It is not contingent on redistribution. |

## Why this was caught early

This is **project 1's licensing failure, caught at selection time rather than at publication**.

There, the U-Net segmentation weights inherited CC BY-NC-SA 4.0 from the LGG training data. Training-data terms are inherited by the model weights and **cannot be relicensed afterwards** — the discovery came late and constrained the finished artefact. The rule that came out of it was: *check the licence at selection time, because downstream artefacts inherit terms.*

Applying that rule here, before writing any code, surfaced ODbL's share-alike on the CDM. The cost of acting on it now is one gitignore entry and a documentation convention. The cost of discovering it at publication would have been the licence of the whole deliverable.

## When to revisit

If publishing a built CDM becomes genuinely desirable — as a demo artefact, or so someone without PhysioNet access can reproduce results — this is **not a small change**. The entire deliverable would move to ODbL, and the Apache-2.0 licence on the code would no longer describe what recipients actually receive. Treat it as a new decision, not an extension of this one.

## Second, unrelated licence: the OHDSI vocabularies

Concept mapping requires the OHDSI vocabularies from [Athena](https://athena.ohdsi.org). Separate terms, same discipline:

- **Vocabulary files are gitignored and never committed.**
- **CPT-4 descriptions require a personal UMLS licence** (issued to individuals, never to organisations) and a separate `cpt4.jar` reconstitution step against the UMLS API.
- The Athena vocabulary version used is recorded in the README so results are reproducible by someone who fetches their own copy.

Setup steps: [`vocabulary-setup.md`](vocabulary-setup.md).
