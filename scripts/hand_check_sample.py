#!/usr/bin/env python3
"""Draw the 50-code hand-check sample, plus a separate adversarial set.

Now #3's fourth criterion:

    50 mapped rows hand-checked against their source records, zero mismatches,
    the check committed.

**What this check can and cannot falsify.** The mapping path is a join through
``concept_relationship 'Maps to'`` and nothing else, so it cannot invent a
target — whatever the vocabulary says, it returns. What it *can* get wrong is
everything upstream of the join: the notation alignment that produces the code
being looked up (``41401`` -> ``414.01``, ``74379902`` -> ``00074379902``), the
per-row vocabulary assignment (``icd_version`` 9 vs 10), and whether the target
it lands on is the right concept rather than merely a valid one. Those are the
failure modes a human eye catches and a test does not, which is why this
criterion is a hand-check rather than an assertion.

It does **not** verify ETL row-level correctness — that a given source row
became the right target row with the right person and dates. Nothing is loaded
yet; that is a separate criterion in ``Next``, and reading this check as having
validated the whole ETL would be a mistake.

**Sampling design, fixed before the draw** (decisions MF, 2026-08-03):

* **Row-weighted, without replacement.** Each mapped code's draw probability is
  proportional to how often it appears in the source, so the sample is unbiased
  for *how much of the data maps correctly* — the quantity the 98.80% / 97.39%
  row-coverage figures report. Drawn with Efraimidis-Spirakis (key ``U**(1/w)``,
  take the largest k), which is a weighted sample without replacement that is
  fully determined by the seed.
* **25 / 25 across the two mapping paths**, not proportional to row count. A
  proportional split would give roughly 11 conditions to 39 drugs and leave the
  ICD dot rule — the highest-risk transformation in the project, worth 4.8% ->
  100% of condition row resolution — thinly checked.
* **Every target is checked for a multi-target code.** The sample is 50 *codes*;
  99 of the mapped codes carry more than one standard target, so the artifact
  runs slightly over 50 lines. Fan-out is where the load will emit several CDM
  rows from one source row, and it has already produced one defect here (the
  denominator inflated to 4,764 against a 4,506-row table on 2026-07-30), so
  excluding it would drop the cases most likely to be wrong.
* **The adversarial set is diagnostic only and is NOT counted toward the 50.**
  Four categories chosen because each exercises a branch the row-weighted draw
  systematically under-samples: rare codes are exactly where the canonicalisation
  rules are most likely to misfire. Keeping it separate is the point — mixing a
  targeted bug-hunt into the criterion's evidence would turn an unbiased estimate
  into a selection statistic.

**The seed is fixed to the session date, declared here before the draw**, on the
same pre-registration discipline the rest of this project uses. A seed chosen
after seeing the sample is a seed chosen for its results.

**Two artifacts, deliberately, because they are governed by different licences.**

* ``manifests/hand-check-sample.json`` — committed. Carries ``source_code``,
  ``source_vocabulary_id``, ``target_concept_id`` and ``target_domain_id``, and
  nothing else. No patient or admission identifier, no row frequency.
* ``review/hand-check-review.md`` — **gitignored, never committed.** Carries
  ``target_concept_name``, which is what makes a mapping readable to a human and
  therefore what makes the hand-check possible at all. Concept names are Athena
  vocabulary content, and this repo's standing rule is that vocabulary files are
  gitignored and never tracked under their redistribution terms. That is a
  *different* licence from the ODbL question the row frequencies raise, and it
  binds independently. Excluding names from the commit was already implied by
  "concept id only"; recording why means it does not get added back later as a
  readability improvement.

Row frequencies are used to weight the draw and are written to neither artifact,
per the 2026-07-30 licensing decision: an ICD or NDC code is a public coding
standard, but "this code occurs N times in these 100 patients" is demo-derived.
"""

from __future__ import annotations

import json
import random
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import yaml  # noqa: E402

from mimic_omop.cdm import mapping  # noqa: E402

# Fixed before the draw. See the module docstring.
SEED = 20260803
SAMPLE_PER_PATH = 25
ADVERSARIAL_PER_CATEGORY = 8

# psql field separator. Not '|': concept names are free text from the vocabulary
# and a pipe inside one would silently shift every later column. \x1f is ASCII
# unit separator, which cannot occur in a concept name.
SEP = "\x1f"


def q(db: str, sql: str) -> list[list[str]]:
    r = subprocess.run(
        ["psql", "-d", db, "-A", "-F", SEP, "-t", "-c", sql],
        capture_output=True,
        text=True,
        check=True,
    )
    # NOT .strip(): Python counts \x1f as whitespace, so a bare strip() eats the
    # separator of a leading or trailing NULL/empty column and silently shortens
    # the first and last rows. Split on newlines only.
    return [ln.split(SEP) for ln in r.stdout.split("\n") if ln]


def mapped_codes(db: str, schema: str, cte: str) -> dict[tuple[str, str], dict[str, Any]]:
    """Every mapped code on a path, with all of its standard targets.

    Runs the production mapping expression — ``mapping.maps_to_sql`` over the
    production source CTE — rather than a re-implementation. A hand-check that
    exercises different SQL from the pipeline checks the wrong thing.
    """
    base = cte + mapping.maps_to_sql(cdm_schema=schema)
    rows = q(
        db,
        f"""
        WITH m AS ({base})
        SELECT  source_code,
                source_vocabulary_id,
                n_rows,
                target_concept_id,
                target_concept_name,
                target_domain_id
        FROM    m
        WHERE   target_concept_id IS NOT NULL
        ORDER BY source_code, source_vocabulary_id, target_concept_id;
    """,
    )
    codes: dict[tuple[str, str], dict[str, Any]] = {}
    for code, voc, n_rows, cid, cname, domain in rows:
        key = (code, voc)
        entry = codes.setdefault(
            key,
            {
                "source_code": code,
                "source_vocabulary_id": voc,
                "n_rows": int(n_rows),
                "targets": [],
            },
        )
        entry["targets"].append(
            {
                "target_concept_id": int(cid),
                "target_concept_name": cname,
                "target_domain_id": domain,
            }
        )
    return codes


def weighted_sample(
    codes: list[dict[str, Any]], k: int, rng: random.Random
) -> list[dict[str, Any]]:
    """Efraimidis-Spirakis weighted sample without replacement.

    key = U**(1/w); the k largest keys are a sample drawn without replacement
    with probability proportional to w. Deterministic given the seed, so a
    stranger regenerates this exact sample.
    """
    keyed = [(rng.random() ** (1.0 / c["n_rows"]), c) for c in codes]
    keyed.sort(key=lambda t: t[0], reverse=True)
    return [c for _key, c in keyed[:k]]


def adversarial(db: str, schema: str, rng: random.Random) -> list[dict[str, Any]]:
    """Four categories the row-weighted draw under-samples by construction.

    Each names a branch that can produce a *valid but wrong* code, which is the
    failure a coverage rate cannot see: a mis-canonicalised code that happens to
    exist resolves cleanly and counts as mapped.

    The raw pre-canonicalisation code is needed to identify the ICD categories,
    and ``mapping.condition_source_cte`` aggregates it away — so the CTE below
    keeps it. It reuses ``mapping.ICD_DOTTED_SQL`` verbatim rather than restating
    the dot rule, so the two cannot drift apart.
    """
    cases = " ".join(
        f"WHEN icd_version::text = '{v}' THEN '{voc}'"
        for v, voc in mapping.ICD_VERSION_TO_VOCABULARY.items()
    )
    cond_raw = f"""
        WITH raw AS (
            SELECT  icd_code AS code, CASE {cases} END AS voc, COUNT(*) AS n_rows
            FROM    mimiciv.diagnoses_icd
            WHERE   icd_code IS NOT NULL AND icd_code <> ''
            GROUP BY 1, 2
        ),
        src AS (
            SELECT  {mapping.ICD_DOTTED_SQL.strip()} AS source_code,
                    voc AS source_vocabulary_id, n_rows, code AS raw_code
            FROM    raw
        )
    """
    cond = q(
        db,
        f"""
        {cond_raw}
        , m AS (
            SELECT src.raw_code, src.source_code, src.source_vocabulary_id,
                   tgt.concept_id AS target_concept_id,
                   tgt.concept_name AS target_concept_name,
                   tgt.domain_id AS target_domain_id
            FROM src
            LEFT JOIN {schema}.concept c
                   ON c.concept_code = src.source_code
                  AND c.vocabulary_id = src.source_vocabulary_id
            LEFT JOIN {schema}.concept_relationship cr
                   ON cr.concept_id_1 = c.concept_id
                  AND cr.relationship_id = '{mapping.MAPS_TO}'
                  AND cr.invalid_reason IS NULL
            LEFT JOIN {schema}.concept tgt
                   ON tgt.concept_id = cr.concept_id_2
                  AND tgt.standard_concept = 'S'
            WHERE tgt.concept_id IS NOT NULL
        ),
        -- COUNT(DISTINCT ...) is not allowed as a window function in Postgres,
        -- so the fan-out count is a grouped CTE joined back on.
        counts AS (
            SELECT source_code, source_vocabulary_id,
                   COUNT(DISTINCT target_concept_id) AS n_targets
            FROM m GROUP BY 1, 2
        ),
        tagged AS (
            SELECT m.*, counts.n_targets
            FROM m JOIN counts USING (source_code, source_vocabulary_id)
        )
        SELECT raw_code, source_code, source_vocabulary_id, target_concept_id,
               target_concept_name, target_domain_id,
               CASE
                 WHEN source_vocabulary_id = 'ICD9CM'
                      AND left(raw_code,1) = 'E' AND length(raw_code) > 4 THEN 'icd9_e_code'
                 WHEN source_vocabulary_id = 'ICD10CM'
                      AND length(raw_code) = 7 THEN 'icd10_7char'
                 WHEN n_targets > 1 THEN 'multi_target'
                 WHEN target_domain_id <> 'Condition' THEN 'cross_domain'
               END AS category
        FROM tagged
        ORDER BY 1, 4;
    """,
    )
    drug = q(
        db,
        f"""
        WITH m AS ({mapping.drug_source_cte() + mapping.maps_to_sql(cdm_schema=schema)}),
        mapped AS (SELECT * FROM m WHERE target_concept_id IS NOT NULL),
        counts AS (
            SELECT source_code, COUNT(DISTINCT target_concept_id) AS n_targets
            FROM mapped GROUP BY 1
        ),
        tagged AS (
            SELECT mapped.*, counts.n_targets
            FROM mapped JOIN counts USING (source_code)
        )
        -- Empty raw column: the NDC categories below do not turn on the
        -- pre-canonicalisation form, and echoing the padded code as "raw" would
        -- misrepresent what MIMIC stores. Rendered as a dash in the review sheet.
        SELECT '', source_code, source_vocabulary_id, target_concept_id,
               target_concept_name, target_domain_id,
               CASE
                 WHEN n_targets > 1 THEN 'multi_target'
                 WHEN target_domain_id <> 'Drug' THEN 'cross_domain'
               END AS category
        FROM tagged
        ORDER BY 1, 4;
    """,
    )

    by_cat: dict[str, dict[tuple[str, str], list[dict[str, Any]]]] = {}
    for raw_code, code, voc, cid, cname, domain, category in cond + drug:
        if not category:
            continue
        entry = by_cat.setdefault(category, {}).setdefault((code, voc), [])
        entry.append(
            {
                "raw_source_code": raw_code,
                "source_code": code,
                "source_vocabulary_id": voc,
                "target_concept_id": int(cid),
                "target_concept_name": cname,
                "target_domain_id": domain,
            }
        )

    out: list[dict[str, Any]] = []
    for category in ("icd9_e_code", "icd10_7char", "multi_target", "cross_domain"):
        keys = sorted(by_cat.get(category, {}))
        picked = (
            keys
            if len(keys) <= ADVERSARIAL_PER_CATEGORY
            else rng.sample(keys, ADVERSARIAL_PER_CATEGORY)
        )
        for key in sorted(picked):
            for row in by_cat[category][key]:
                out.append({"category": category, **row})
    return out


def main() -> None:
    cfg = yaml.safe_load((ROOT / "config" / "config.yaml").read_text())
    db, schema = cfg["database"]["name"], cfg["cdm"]["schema"]

    rng = random.Random(SEED)

    paths = [
        ("condition_occurrence", mapping.condition_source_cte(), "mimiciv.diagnoses_icd.icd_code"),
        ("drug_exposure", mapping.drug_source_cte(), "mimiciv.prescriptions.ndc"),
    ]

    sample: list[dict[str, Any]] = []
    frame_sizes: dict[str, int] = {}
    for domain, cte, source in paths:
        codes = mapped_codes(db, schema, cte)
        frame_sizes[domain] = len(codes)
        drawn = weighted_sample(
            sorted(codes.values(), key=lambda c: (c["source_code"], c["source_vocabulary_id"])),
            SAMPLE_PER_PATH,
            rng,
        )
        for c in sorted(drawn, key=lambda c: (c["source_vocabulary_id"], c["source_code"])):
            for t in c["targets"]:
                sample.append(
                    {
                        "path": domain,
                        "source": source,
                        "source_code": c["source_code"],
                        "source_vocabulary_id": c["source_vocabulary_id"],
                        **t,
                    }
                )

    adv = adversarial(db, schema, rng)

    # A recorded verdict survives a re-run. The sample is reproducible from the
    # seed, but the verdict is a human judgement that cannot be regenerated — and
    # the criterion is "hand-checked, zero mismatches", so the verdict *is* the
    # evidence and the sample is only what it was passed over. Losing it to an
    # idempotent re-run would delete the finding and keep the artifact.
    manifest_path = ROOT / "manifests" / "hand-check-sample.json"
    previous_verdict = None
    if manifest_path.exists():
        previous_verdict = json.loads(manifest_path.read_text()).get("verdict")

    # --- committed artifact: codes and concept ids only -----------------------
    payload = {
        "criterion": "50 mapped rows hand-checked against their source records, zero mismatches",
        # CORRECTED 2026-08-08. This read "NOT ETL row-level correctness: nothing is
        # loaded, and no source row has been checked against a target row." The scope
        # boundary is permanent and is kept; the justification for it was a statement
        # about 2026-08-03 and became false on 2026-08-06, when the load ran and
        # sql/checks/etl_row_level.sql began checking exactly that. Same defect as the
        # coverage manifest's "nothing downstream of the mapping has run", found in
        # the same sweep: a caveat written in the present tense about a temporary
        # state, in an artifact that outlived the state.
        "what_this_verifies": (
            "mapping correctness — that a source code resolves to the right standard "
            "concept. NOT ETL row-level correctness, which asks whether a source row "
            "became the right target row: that is a separate criterion, checked since "
            "2026-08-06 by sql/checks/etl_row_level.sql. This verdict says nothing "
            "about it, in either direction."
        ),
        **({"verdict": previous_verdict} if previous_verdict else {}),
        "sampling": {
            "design": "row-weighted without replacement (Efraimidis-Spirakis), 25 per path",
            "seed": SEED,
            "seed_fixed_before_draw": True,
            "sample_unit": "distinct mapped source code",
            "sample_size_codes": SAMPLE_PER_PATH * len(paths),
            "multi_target_handling": "every standard target of a sampled code is checked",
            "frame_size_mapped_codes": frame_sizes,
        },
        "adversarial_set": {
            "counted_toward_the_50": False,
            "purpose": (
                "diagnostic only — four branches the row-weighted draw under-samples "
                "by construction, since canonicalisation misfires concentrate in rare codes"
            ),
            "categories": ["icd9_e_code", "icd10_7char", "multi_target", "cross_domain"],
            "per_category_cap": ADVERSARIAL_PER_CATEGORY,
        },
        "fields_withheld": {
            "target_concept_name": (
                "Athena vocabulary content — redistribution terms, never committed"
            ),
            "row_frequency": "demo-derived aggregate — ODbL, decision 2026-07-30",
        },
        "sample": [
            {
                "path": r["path"],
                "source_code": r["source_code"],
                "source_vocabulary_id": r["source_vocabulary_id"],
                "target_concept_id": r["target_concept_id"],
                "target_domain_id": r["target_domain_id"],
            }
            for r in sample
        ],
        "adversarial": [
            {
                "category": r["category"],
                "source_code": r["source_code"],
                "source_vocabulary_id": r["source_vocabulary_id"],
                "target_concept_id": r["target_concept_id"],
                "target_domain_id": r["target_domain_id"],
            }
            for r in adv
        ],
    }
    (ROOT / "manifests" / "hand-check-sample.json").write_text(json.dumps(payload, indent=2) + "\n")

    # --- local review sheet: carries concept names, gitignored ----------------
    review = ROOT / "review"
    review.mkdir(exist_ok=True)

    def table(rows: list[dict[str, Any]], extra: str = "") -> list[str]:
        head = (
            "| # | source code | vocab |"
            + extra
            + " target concept id | target concept name | domain | correct? |"
        )
        rule = "|---|---|---|" + ("---|" if extra else "") + "---|---|---|---|"
        out = [head, rule]
        for i, r in enumerate(rows, 1):
            raw = r.get("raw_source_code") or ""
            pre = (f" `{raw}` |" if raw else " — |") if extra else ""
            out.append(
                f"| {i} | `{r['source_code']}` | {r['source_vocabulary_id']} |{pre} "
                f"{r['target_concept_id']} | {r['target_concept_name']} | "
                f"{r['target_domain_id']} |  |"
            )
        return out

    n_codes = SAMPLE_PER_PATH * len(paths)
    lines = [
        "# 50-code hand-check — review sheet",
        "",
        "> **GITIGNORED. Never commit this file.** It carries `target_concept_name`,",
        "> which is Athena vocabulary content and falls under the redistribution terms",
        "> that keep `vocab/` untracked. The committed artifact is",
        "> `manifests/hand-check-sample.json`, which carries concept *ids* only.",
        "",
        f"Seed **{SEED}**, fixed before the draw. Row-weighted sample without replacement,",
        f"**{SAMPLE_PER_PATH} codes per path**, every target of a multi-target code checked —",
        f"so **{n_codes} codes** produce the {len(sample)} lines below.",
        "",
        "**What you are checking:** does the source code on the left genuinely mean the",
        "concept on the right? The failure modes this can catch are a mis-canonicalised",
        "code (the dot rule or the NDC zero-pad producing a valid but *different* code),",
        "a wrong vocabulary assignment (ICD-9 read as ICD-10), and a target that is",
        "standard but wrong. Mark the last column ✗ for any you dispute.",
        "",
        "**What it cannot catch:** whether a source row became the right target row.",
        "Nothing is loaded. That is a separate criterion.",
        "",
        "⚠️ **`domain` is carried for information, not for you to adjudicate here.**",
        "Where it is not `Condition` (diagnoses) or `Drug` (prescriptions), the target",
        "belongs in a different CDM table than the source path suggests. That routing",
        "question is a load-design decision and is deliberately *not* part of this check.",
        "",
        "## The 50 — criterion evidence",
        "",
    ]
    for domain, _cte, source in paths:
        rows = [r for r in sample if r["path"] == domain]
        lines += [f"### `{domain}` — from `{source}`", ""]
        lines += table(rows)
        lines += [""]

    lines += [
        "## Adversarial set — diagnostic only, NOT counted toward the 50",
        "",
        "Four branches the row-weighted draw under-samples by construction. Canonicalisation",
        "misfires concentrate in rare codes, and a mis-canonicalised code that happens to",
        "exist resolves cleanly and counts as mapped — so a coverage rate cannot see it.",
        "Kept separate because mixing a targeted bug-hunt into the criterion's evidence",
        "would turn an unbiased estimate into a selection statistic.",
        "",
        "`raw` is the code as MIMIC stores it, before canonicalisation.",
        "",
    ]
    labels = {
        "icd9_e_code": "ICD-9-CM E-codes — the four-character-root branch of the dot rule",
        "icd10_7char": "ICD-10-CM seven-character codes — the longest form the dot rule sees",
        "multi_target": "Codes with more than one standard target — the fan-out case",
        "cross_domain": "Targets outside the path's expected domain",
    }
    for category in ("icd9_e_code", "icd10_7char", "multi_target", "cross_domain"):
        rows = [r for r in adv if r["category"] == category]
        lines += [f"### `{category}` — {labels[category]}", ""]
        if not rows:
            lines += ["_none present in the demo._", ""]
            continue
        lines += table(rows, extra=" raw |")
        lines += [""]

    (review / "hand-check-review.md").write_text("\n".join(lines) + "\n")

    print(
        f"sample: {n_codes} codes -> {len(sample)} lines "
        f"(frame {frame_sizes})\nadversarial: {len(adv)} lines"
    )
    print("wrote manifests/hand-check-sample.json and review/hand-check-review.md")


if __name__ == "__main__":
    main()
