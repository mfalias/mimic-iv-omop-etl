#!/usr/bin/env python3
"""Measure concept-mapping coverage for the v1 domains and write the report.

Now #3's measurement step. Coverage is a rate with a stated denominator, and the
denominator is **codes used in the source data** — never dictionary size. Both a
row-weighted and a distinct-code rate are reported, because they answer different
questions and routinely diverge: a handful of very common codes failing to map
hurts the row rate far more than the code rate.

Unmapped codes are listed individually with their source vocabulary named, and
**ordered worst-first by row count without publishing the counts**. A residual you
can name is evidence; a residual you summarise is not.

Why the counts are withheld (decision 2026-07-30, MF): the demo is ODbL and
`docs/licensing.md` requires documentation to use synthetic rows rather than real
demo rows. That rule addresses *rows*; a per-code frequency is an *aggregate*, and
the document is **silent** on aggregates rather than permitting them. An ICD or
NDC code is a public coding standard and carries nothing from the demo; "this code
occurs 12 times in these 100 patients" is demo-derived. So the codes are published
and the frequencies are not. The aggregate coverage rates *are* published — they
are the measurement itself and are summary statistics over the whole table, not an
extract from it.

Writes `docs/mapping-coverage.md` and `manifests/mapping-coverage.json`.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from mimic_omop.cdm import mapping  # noqa: E402

TOP_N = 15


def q(db: str, sql: str) -> list[list[str]]:
    r = subprocess.run(["psql", "-d", db, "-Atc", sql], capture_output=True, text=True, check=True)
    return [ln.split("|") for ln in r.stdout.strip().splitlines() if ln]


def measure(
    db: str, schema: str, domain: str, cte: str, vocabs: tuple[str, ...], source: str
) -> tuple[mapping.Coverage, list[dict]]:
    base = cte + mapping.maps_to_sql(cdm_schema=schema)
    # Collapse the join fan-out BEFORE aggregating. A source code may legitimately
    # have more than one "Maps to" target (a combination drug maps to each of its
    # ingredients), so SUM(n_rows) over the joined rowset counts those rows once
    # per target and inflates the denominator as well as the numerator. Caught
    # 2026-07-30: condition_occurrence reported 4,764 rows against a table holding
    # 4,506. Same family as the dictionary-vs-codes-used denominator error the plan
    # already warns about — a rate whose denominator is not the thing it claims.
    agg = q(
        db,
        f"""
        WITH m AS ({base}),
        per_code AS (
            SELECT source_code,
                   source_vocabulary_id,
                   MAX(n_rows)                                   AS n_rows,
                   BOOL_OR(target_concept_id IS NOT NULL)        AS mapped
            FROM m GROUP BY 1, 2
        )
        SELECT COALESCE(SUM(n_rows),0),
               COALESCE(SUM(CASE WHEN mapped THEN n_rows ELSE 0 END),0),
               COUNT(*),
               COUNT(*) FILTER (WHERE mapped)
        FROM per_code;
    """,
    )[0]
    unmapped = q(
        db,
        f"""
        WITH m AS ({base}),
        per_code AS (
            SELECT source_code, source_vocabulary_id, MAX(n_rows) AS n_rows,
                   BOOL_OR(target_concept_id IS NOT NULL) AS mapped
            FROM m GROUP BY 1, 2
        )
        SELECT source_code, source_vocabulary_id, n_rows
        FROM per_code WHERE NOT mapped
        ORDER BY n_rows DESC, source_code
        LIMIT {TOP_N};
    """,
    )
    # Ordered by row count (the query does the sorting); the count itself is not
    # carried into the published artifact. See the licensing note in the docstring.
    rows = [{"source_code": c, "source_vocabulary_id": v} for c, v, _n in unmapped]
    cov = mapping.Coverage(
        domain=domain,
        source=source,
        vocabulary_ids=vocabs,
        rows_total=int(agg[0]),
        rows_mapped=int(agg[1]),
        codes_total=int(agg[2]),
        codes_mapped=int(agg[3]),
        unmapped_top=tuple(rows),
    )
    return cov, rows


def canonicalisation_checks(db: str, schema: str) -> dict:
    """Both canonicalisation properties, per source path, refusing on either.

    These back the claim in `mapping.py`'s docstring that notation alignment is
    not a similarity match. Until 2026-08-06 that claim said it was "pinned by a
    test" and nothing checked it, so the numbers are computed here — where the
    coverage figures they sit beside are computed — and the script exits non-zero
    rather than writing artifacts that would carry an unverified claim.

    The two counts are kept apart deliberately. Merging them is how the original
    sentence came to describe target-side cardinality (99, and legitimate) while
    meaning source-side uniqueness (0, and the actual evidence).
    """
    out: dict[str, dict[str, int]] = {}
    for path, cte in (
        ("condition_occurrence", mapping.condition_canonicalisation_cte()),
        ("drug_exposure", mapping.drug_canonicalisation_cte()),
    ):
        collapsed = int(q(db, mapping.raw_codes_collapsing_sql(canonicalisation_cte=cte))[0][0])
        ambiguous = int(
            q(
                db,
                mapping.ambiguous_source_concept_sql(cdm_schema=schema, canonicalisation_cte=cte),
            )[0][0]
        )
        out[path] = {
            "canonical_codes_matching_more_than_one_source_concept": ambiguous,
            "raw_codes_collapsing_onto_one_canonical_form": collapsed,
        }
        if ambiguous or collapsed:
            raise SystemExit(
                f"REFUSING TO WRITE: {path} canonicalisation is not unambiguous — "
                f"{ambiguous} canonical code(s) match more than one source concept, "
                f"{collapsed} canonical form(s) have more than one raw code. "
                "Fix the canonicalisation or record a decision; do not exempt a code."
            )
    return out


def main() -> None:
    cfg = yaml.safe_load((ROOT / "config" / "config.yaml").read_text())
    db, schema = cfg["database"]["name"], cfg["cdm"]["schema"]
    vcfg = cfg["vocabulary"]

    canon = canonicalisation_checks(db, schema)

    results = []
    for domain, cte, vocabs, source in [
        (
            "condition_occurrence",
            mapping.condition_source_cte(),
            ("ICD9CM", "ICD10CM"),
            "mimiciv.diagnoses_icd.icd_code",
        ),
        ("drug_exposure", mapping.drug_source_cte(), ("NDC",), "mimiciv.prescriptions.ndc"),
    ]:
        cov, _ = measure(db, schema, domain, cte, vocabs, source)
        results.append(cov)
        print(
            f"{domain:24s} rows {cov.rows_mapped:>7,}/{cov.rows_total:<7,} "
            f"= {cov.row_rate:.4f}   codes {cov.codes_mapped:>5,}/{cov.codes_total:<5,} "
            f"= {cov.code_rate:.4f}"
        )

    payload = {
        "athena_downloaded": vcfg["athena_downloaded"],
        "vocabulary_versions": vcfg["key_versions"],
        "cpt4_reconstituted": vcfg["cpt4_reconstituted"],
        # Ported verbatim from the 2026-07-30 correction in the project plan, and
        # attached to the payload rather than left in the plan — a caveat living
        # somewhere else is a caveat that travels separately from the figure it
        # qualifies. Same principle as the DQD manifest's do_not_quote field.
        "what_these_rates_are": (
            "The mapping is measured — the rate at which MIMIC's source codes resolve "
            "to standard concepts through the vocabulary. These rates are statements "
            "about code resolvability over source rows, NOT about how many rows any "
            "CDM table holds. A mapped source row is written to the table its TARGET "
            "concept's domain selects, and a code whose targets span two domains is "
            "written to both, so 4,452 mapped diagnoses_icd rows become 4,710 target "
            "rows across four tables, of which condition_occurrence holds 3,824. The "
            "reconciliation is in manifests/cdm-load.json under 'accounting' and "
            "cannot be derived from this file."
        ),
        # CORRECTED 2026-08-08. This field previously ended "It is NOT a populated
        # CDM ... Nothing downstream of the mapping has run." Both clauses became
        # false on 2026-08-06, when the load wrote 20,353 rows across ten tables and
        # Achilles and DQD both ran over them — and this manifest was regenerated
        # seven hours after that load, re-asserting them. Pinning the caveat in the
        # generator (2026-08-03) protected it from being dropped and did nothing to
        # stop it becoming untrue: a guard against deletion is not a guard against
        # expiry. Kept as a field rather than only in git history because the
        # superseded wording is quoted in the project plan.
        "what_these_rates_are_superseded": (
            "Until 2026-08-08 this manifest asserted 'It is NOT a populated CDM ... "
            "Nothing downstream of the mapping has run.' True when written "
            "2026-07-30, false from 2026-08-06."
        ),
        "denominator": "codes used in the source data, never dictionary size",
        # Field names state their referent. The claim these replace said "no
        # source code resolves to more than one concept", which read as
        # target-side cardinality (99, and legitimate) while meaning source-side
        # uniqueness (0). A name that carries the side cannot be misread the
        # same way.
        "canonicalisation": canon,
        "what_canonicalisation_checks_are": (
            "Two checks, and only one of them is evidence. "
            "raw_codes_collapsing_onto_one_canonical_form is the real guard: it must be 0, "
            "and it is verified capable of failing — a deliberately broken rule (ICD "
            "truncated to three characters) drives it to 313. Injectivity is what separates "
            "notation alignment from a similarity match, because the failure a heuristic "
            "produces here is information loss: merging 414.01 and 414.1 into one spelling. "
            "canonical_codes_matching_more_than_one_source_concept is "
            "VACUOUS-BY-CONSTRUCTION and backs nothing: (concept_code, vocabulary_id) is "
            "unique within ICD9CM, ICD10CM and NDC, so no canonicalisation can violate it. "
            "It stayed at 0 under that same broken rule. Retained only to catch a future "
            "Athena release duplicating a code within a source vocabulary. "
            "TARGET-side cardinality is a third, different quantity and is deliberately not "
            "asserted: 98 ICD codes and 1 NDC code carry more than one standard target, "
            "which is the vocabulary being specific, and those rows correctly fan out."
        ),
        "unmapped_row_counts_withheld": (
            "ODbL: docs/licensing.md requires synthetic rather than real demo rows in "
            "documentation. Codes are public coding standards; per-code frequencies are "
            "demo-derived, so the listings are ordered by frequency without publishing "
            "it. Decision 2026-07-30."
        ),
        "v1_domains_mapped_from_a_source_code": [c.domain for c in results],
        "v1_domains_needing_no_source_vocabulary": [
            "person",
            "observation_period",
            "visit_occurrence",
            "death",
        ],
        "measurement": (
            "deferred to Next 2026-07-30 — MIMIC-IV v2.2 d_labitems carries no "
            "lab code, only free text, so there is nothing to join through "
            "concept_relationship 'Maps to'"
        ),
        "coverage": [c.to_dict() for c in results],
    }
    (ROOT / "manifests" / "mapping-coverage.json").write_text(json.dumps(payload, indent=2) + "\n")

    lines = [
        "# Concept-mapping coverage",
        "",
        # First screen, above any result — the same placement rule the README uses
        # for "100 patients". Language ported from the 2026-07-30 correction in the
        # project plan rather than redrafted.
        "> ### What these rates are, and what they are not",
        ">",
        "> The mapping is **measured** — the rate at which MIMIC's source codes resolve",
        "> to standard concepts through the vocabulary. The rates below are statements",
        "> about **code resolvability over source rows**, never about how many rows any",
        "> CDM table holds.",
        ">",
        '> Read as *"how much of the source vocabulary this ETL can resolve"*, never as',
        '> *"how many rows were loaded"*. **The two differ, and by more than rounding.**',
        "> A mapped source row is written to the table its *target concept's* domain",
        "> selects, and a code whose targets span two domains is written to both — so",
        "> the **4,452** mapped `diagnoses_icd` rows below become **4,710** target rows",
        "> across four tables, of which `condition_occurrence` holds **3,824**. The",
        "> reconciliation lives in `manifests/cdm-load.json` under `accounting`; no",
        "> figure on this page yields it.",
        ">",
        '> **Corrected 2026-08-08.** This box previously read *"it is not a populated',
        '> CDM ... nothing downstream of the mapping has run"*. That was true when',
        "> written on 2026-07-30 and **false from 2026-08-06**, when the load wrote",
        "> 20,353 rows and Achilles and DQD ran over them. It survived because it was",
        "> pinned inside the generator so regeneration could not drop it — which",
        "> guarded it against deletion, not against expiry.",
        "",
        "Generated by `scripts/mapping_coverage.py`. Every figure below is a rate",
        "**with its denominator stated**, and the denominator is *codes used in the",
        "source data* — never dictionary size. `d_icd_diagnoses` ships complete at",
        "109,775 rows against roughly 1,500 codes actually used, so coverage over the",
        "dictionary would be a flattering number about nothing.",
        "",
        f"Athena download **{vcfg['athena_downloaded']}**. CPT-4 reconstituted: "
        f"**{'yes' if vcfg['cpt4_reconstituted'] else 'no'}** — not needed for v1, "
        "since CPT-4 reaches the CDM only through `procedure_occurrence`.",
        "",
        "| vocabulary | version |",
        "|---|---|",
    ]
    lines += [f"| `{k}` | {v} |" for k, v in vcfg["key_versions"].items()]
    lines += [
        "",
        "## Coverage by domain",
        "",
        # Implicit concatenation only — the rendered string must stay byte-identical
        # to what generated the committed docs/mapping-coverage.md.
        "| domain | source | vocabularies | rows mapped | row coverage "
        "| codes mapped | code coverage |",
        "|---|---|---|---:|---:|---:|---:|",
    ]
    for c in results:
        lines.append(
            f"| `{c.domain}` | `{c.source}` | {', '.join(c.vocabulary_ids)} | "
            f"{c.rows_mapped:,} / {c.rows_total:,} | **{c.row_rate:.2%}** | "
            f"{c.codes_mapped:,} / {c.codes_total:,} | **{c.code_rate:.2%}** |"
        )
    lines += [
        "",
        "**Canonicalisation destroys nothing, and this is checked rather than asserted.**",
        "**0** raw codes collapse onto a shared canonical form, across all codes used in",
        "both paths. That is what separates notation alignment from a similarity match:",
        "the failure a heuristic produces here is **information loss** — given `41401` it",
        "has no reason to keep `414.01` and `414.1` apart, and every row carrying either",
        "becomes indistinguishable from the other. The check is **verified capable of",
        "failing**: against a deliberately broken rule (ICD truncated to three characters)",
        "it reports **313**. This file is not written if it is non-zero.",
        "",
        "A second count, `canonical_codes_matching_more_than_one_source_concept`, is",
        "recorded in the manifest and is **not** evidence — it is",
        "`VACUOUS-BY-CONSTRUCTION`, since `(concept_code, vocabulary_id)` is unique within",
        "ICD9CM, ICD10CM and NDC. It guards a future vocabulary anomaly, nothing here.",
        "*Target*-side cardinality is a third quantity and is not a defect at all: 98 ICD",
        "codes and 1 NDC code carry more than one standard target, which is the vocabulary",
        "being specific, and those rows correctly fan out into two tables.",
        "",
        "**Row coverage and code coverage answer different questions.** Row coverage",
        "says how much of the data resolves; code coverage says how much of the",
        "vocabulary surface does. They diverge when a few very common codes fail, or",
        "when many rare ones do — and which is worse depends on the analysis.",
        "",
        "## Four v1 domains need no source vocabulary",
        "",
        "`person`, `observation_period`, `visit_occurrence` and `death` map to standard",
        "concepts directly or are derived, so there is no source-code coverage rate to",
        "report for them. Saying so beats an empty table row.",
        "",
        "## `measurement` is deliberately absent",
        "",
        "Deferred to `Next` on 2026-07-30. MIMIC-IV v2.2's `d_labitems` has four",
        "columns — `itemid, label, fluid, category` — and **no `loinc_code`**, so labs",
        "have no source code to join through `concept_relationship 'Maps to'`. Mapping",
        "them would require either a curated crosswalk (custom concepts, which this",
        "project declines — see `docs/reference-etl.md` §4) or string matching, which",
        "the mapping criterion forbids and `tests/test_mapping_discipline.py` enforces.",
        "",
        "## Unmapped codes, named individually",
        "",
        f"Worst {TOP_N} per domain, **ordered by row count with the counts withheld**.",
        "A residual you can name is evidence; a residual you summarise is not — so the",
        "codes are named. The frequencies are not published: the demo is ODbL, and while",
        "an ICD or NDC code is a public coding standard carrying nothing from the demo,",
        '"this code occurs N times in these 100 patients" is demo-derived. See',
        "`docs/licensing.md`; that document addresses *rows* and is silent on aggregates,",
        "and silence is not permission. The aggregate coverage rates above *are*",
        "published — they are the measurement itself, summary statistics over the whole",
        "table rather than an extract from it.",
    ]
    for c in results:
        lines += ["", f"### `{c.domain}`", "", "| code | vocabulary |", "|---|---|"]
        if not c.unmapped_top:
            lines.append("| _none_ | |")
        else:
            lines += [
                f"| `{u['source_code']}` | {u['source_vocabulary_id']} |" for u in c.unmapped_top
            ]
    (ROOT / "docs" / "mapping-coverage.md").write_text("\n".join(lines) + "\n")
    print("wrote docs/mapping-coverage.md and manifests/mapping-coverage.json")


if __name__ == "__main__":
    main()
