#!/usr/bin/env python3
"""Measure concept-mapping coverage for the v1 domains and write the report.

Now #3's measurement step. Coverage is a rate with a stated denominator, and the
denominator is **codes used in the source data** — never dictionary size. Both a
row-weighted and a distinct-code rate are reported, because they answer different
questions and routinely diverge: a handful of very common codes failing to map
hurts the row rate far more than the code rate.

Unmapped codes are listed individually, worst-first by row count, with their
source vocabulary named. A residual you can name is evidence; a residual you
summarise is not.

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
    r = subprocess.run(
        ["psql", "-d", db, "-Atc", sql], capture_output=True, text=True, check=True
    )
    return [ln.split("|") for ln in r.stdout.strip().splitlines() if ln]


def measure(db: str, schema: str, domain: str, cte: str, vocabs: tuple[str, ...],
            source: str) -> tuple[mapping.Coverage, list[dict]]:
    base = cte + mapping.maps_to_sql(cdm_schema=schema)
    # Collapse the join fan-out BEFORE aggregating. A source code may legitimately
    # have more than one "Maps to" target (a combination drug maps to each of its
    # ingredients), so SUM(n_rows) over the joined rowset counts those rows once
    # per target and inflates the denominator as well as the numerator. Caught
    # 2026-07-30: condition_occurrence reported 4,764 rows against a table holding
    # 4,506. Same family as the dictionary-vs-codes-used denominator error the plan
    # already warns about — a rate whose denominator is not the thing it claims.
    agg = q(db, f"""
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
    """)[0]
    unmapped = q(db, f"""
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
    """)
    rows = [
        {"source_code": c, "source_vocabulary_id": v, "n_rows": int(n)}
        for c, v, n in unmapped
    ]
    cov = mapping.Coverage(
        domain=domain, source=source, vocabulary_ids=vocabs,
        rows_total=int(agg[0]), rows_mapped=int(agg[1]),
        codes_total=int(agg[2]), codes_mapped=int(agg[3]),
        unmapped_top=tuple(rows),
    )
    return cov, rows


def main() -> None:
    cfg = yaml.safe_load((ROOT / "config" / "config.yaml").read_text())
    db, schema = cfg["database"]["name"], cfg["cdm"]["schema"]
    vcfg = cfg["vocabulary"]

    results = []
    for domain, cte, vocabs, source in [
        ("condition_occurrence", mapping.condition_source_cte(),
         ("ICD9CM", "ICD10CM"), "mimiciv.diagnoses_icd.icd_code"),
        ("drug_exposure", mapping.drug_source_cte(),
         ("NDC",), "mimiciv.prescriptions.ndc"),
    ]:
        cov, _ = measure(db, schema, domain, cte, vocabs, source)
        results.append(cov)
        print(f"{domain:24s} rows {cov.rows_mapped:>7,}/{cov.rows_total:<7,} "
              f"= {cov.row_rate:.4f}   codes {cov.codes_mapped:>5,}/{cov.codes_total:<5,} "
              f"= {cov.code_rate:.4f}")

    payload = {
        "athena_downloaded": vcfg["athena_downloaded"],
        "vocabulary_versions": vcfg["key_versions"],
        "cpt4_reconstituted": vcfg["cpt4_reconstituted"],
        "denominator": "codes used in the source data, never dictionary size",
        "v1_domains_mapped_from_a_source_code": [c.domain for c in results],
        "v1_domains_needing_no_source_vocabulary": [
            "person", "observation_period", "visit_occurrence", "death",
        ],
        "measurement": (
            "deferred to Next 2026-07-30 — MIMIC-IV v2.2 d_labitems carries no "
            "lab code, only free text, so there is nothing to join through "
            "concept_relationship 'Maps to'"
        ),
        "coverage": [c.to_dict() for c in results],
    }
    (ROOT / "manifests" / "mapping-coverage.json").write_text(
        json.dumps(payload, indent=2) + "\n"
    )

    lines = [
        "# Concept-mapping coverage",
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
        "| domain | source | vocabularies | rows mapped | row coverage | codes mapped | code coverage |",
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
        f"Worst {TOP_N} per domain by row count. A residual you can name is evidence; a",
        "residual you summarise is not.",
    ]
    for c in results:
        lines += ["", f"### `{c.domain}`", "", "| code | vocabulary | rows |", "|---|---|---:|"]
        if not c.unmapped_top:
            lines.append("| _none_ | | |")
        else:
            lines += [
                f"| `{u['source_code']}` | {u['source_vocabulary_id']} | {u['n_rows']:,} |"
                for u in c.unmapped_top
            ]
    (ROOT / "docs" / "mapping-coverage.md").write_text("\n".join(lines) + "\n")
    print("wrote docs/mapping-coverage.md and manifests/mapping-coverage.json")


if __name__ == "__main__":
    main()
