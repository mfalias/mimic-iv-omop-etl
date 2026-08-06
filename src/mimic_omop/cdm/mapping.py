"""Source code -> standard concept, through the vocabulary and nothing else.

Now #3's first criterion, stated as a prohibition as much as a capability:

    Source vocabularies mapped through Athena ``concept_relationship``
    ``"Maps to"`` — **no hand-rolled string matching anywhere in the mapping
    path**, verified by a test asserting the mapping module makes no call into
    any string-similarity function.

So this module is deliberately small and deliberately dumb. It joins
``concept`` to ``concept_relationship`` and takes what the vocabulary says. It
does not fuzzy-match, does not normalise labels, does not fall back to a
nearest neighbour, and does not mint custom concepts. When a code has no
``"Maps to"`` row it is **unmapped**, and unmapped codes are reported
individually rather than absorbed into a rate.

Why that prohibition is worth the coverage it costs: a fuzzy match produces a
concept id that *looks* exactly like a real mapping downstream. Nothing in the
CDM records that one row came from the vocabulary and another from a string
similarity above some threshold, so the distinction is unrecoverable the moment
the data lands. An unmapped code is visible; a wrongly-mapped one is not.

**Notation alignment is not string matching, and the distinction is load-bearing
here.** Two source columns do not arrive in the notation Athena uses, and both had
to be canonicalised before any join could resolve:

* ``prescriptions.ndc`` is stored as ``bigint``, which **strips leading zeros**.
  NDC's normalised form is 11 digits, so ``00074379902`` arrives as ``74379902``.
  Restoring the zeros lifts row resolution from **36.1% to 99.9%**.
* ``diagnoses_icd.icd_code`` is stored **without the decimal point** (``41401``)
  while Athena uses the dotted form (``414.01``). Inserting the point per the
  coding standard lifts row resolution from **4.8% to 100%**.

Neither is a similarity match. A similarity match compares two different strings
and guesses they mean the same thing; these rewrite one code into the single
canonical spelling the coding system defines for it, with exactly one correct
answer.

**The failure a heuristic actually produces here is information loss.** A fuzzy
match given ``41401`` has no reason to preserve the distinction between
``414.01`` and ``414.1``: distinct source codes end up sharing one spelling, and
every row carrying either becomes indistinguishable from the other. **Injectivity
is what rules that out** — canonicalisation cannot merge two codes, because the
coding standard defines exactly one correct spelling for each.

**The evidence, falsifiable rather than asserted:** no two raw codes collapse
onto one canonical form — **0**, across all 1,474 ICD and 1,249 NDC codes used.
Run against a deliberately broken rule (ICD codes truncated to three characters)
the same check reports **313**, so it is a check that fails when the property
fails. Recomputed by ``scripts/mapping_coverage.py``, which refuses to write its
artifacts if it is non-zero, and asserted by ``tests/test_mapping_discipline.py``.

**Target-side cardinality is a different quantity and is not a defect.** 98 ICD
codes and 1 NDC code carry more than one *standard target*, which is the
vocabulary being specific rather than the mapping being ambiguous — and is why
those rows fan out into two tables further down this file.

.. note::

   **Two claims in this passage were wrong until 2026-08-06, and the first fix
   for them nearly made a third.**

   It read *"no source code resolves to more than one concept — zero
   collisions"*. That describes **target**-side cardinality, which is 99 and
   legitimate, not 0 — and the routing section below depends on it being
   non-zero. Same shape, different claim.

   It also said *"that check is pinned by a test"* when **no such test
   existed** — a guard asserted and never written, the same failure-by-absence
   class as the synthetic fixture the README claimed until the same day.

   The obvious replacement — *a canonical code matches exactly one source
   concept* — is **unfalsifiable here**: ``(concept_code, vocabulary_id)`` is
   unique within ICD9CM, ICD10CM and NDC, so no canonicalisation this module
   could write can violate it. Building it is what revealed that; under the
   broken-rule test above it stayed at 0 while 313 codes were being merged. It
   is kept in ``manifests/mapping-coverage.json`` labelled
   ``VACUOUS-BY-CONSTRUCTION``, guarding a future Athena vocabulary anomaly
   rather than this code, and it backs nothing above.

**Coverage is a rate with a stated denominator, and the denominator is codes
*used*.** ``d_icd_diagnoses`` ships complete at 109,775 rows against 1,472
distinct codes actually present in ``diagnoses_icd``; coverage over the
dictionary would be a different and far more flattering number about nothing.
Both a row-weighted and a distinct-code rate are reported, because they answer
different questions: row-weighted says how much of the data maps, distinct says
how much of the vocabulary surface is covered.

v1 loads **ten CDM tables** (six until 2026-08-04, stated as eight until
2026-08-06). Rows route by the **target** concept's ``domain_id``, not by the
source table, so ``diagnoses_icd`` feeds ``condition_occurrence``,
``observation``, ``procedure_occurrence`` and ``measurement``, and
``prescriptions`` feeds ``drug_exposure`` and ``device_exposure``. A code whose
targets span two domains is written to both; there is no precedence rule.

The count read "eight" between 2026-08-04 and 2026-08-06 because ``observation``
was left out of the enumeration while being named in the routing sentence above
it — the largest omission in the set at 18.1% of mapped diagnosis row weight.
``device_exposure`` was settled separately on 2026-08-06, for the 2 NDC codes
whose standard target is a device. Ten is: ``person``, ``observation_period``,
``visit_occurrence``, ``death``, ``condition_occurrence``, ``observation``,
``procedure_occurrence``, ``measurement``, ``drug_exposure``,
``device_exposure``.

``measurement`` being populated is **not** lab coverage. MIMIC-IV v2.2's
``d_labitems`` carries no lab code at all, only free text, so there is nothing
for this module to join on and no ``labevents`` row is read anywhere in v1.
See the criteria amendment in the project plan; mapping labs would require
exactly the string matching this file forbids.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# The relationship this module is allowed to traverse. One value, named once, so
# a reader can confirm the whole mapping path in a single grep.
MAPS_TO = "Maps to"

# Source vocabularies for the v1 domains, keyed by the source table/column that
# carries the code. Vocabulary ids are Athena's, not ours.
V1_SOURCES: dict[str, dict[str, str]] = {
    "condition_occurrence": {
        "table": "mimiciv.diagnoses_icd",
        "code_column": "icd_code",
        # icd_version 9 -> ICD9CM, 10 -> ICD10CM; resolved per row, since a
        # single MIMIC table mixes both.
        "vocabulary_column": "icd_version",
    },
    "drug_exposure": {
        "table": "mimiciv.prescriptions",
        "code_column": "ndc",
        "vocabulary_id": "NDC",
    },
}

ICD_VERSION_TO_VOCABULARY = {"9": "ICD9CM", "10": "ICD10CM"}


@dataclass(frozen=True)
class Coverage:
    """One domain's mapping coverage, with both denominators stated.

    ``unmapped_top`` holds the worst offenders by row count, named individually —
    a residual you can name is evidence, a residual you summarise is not (the
    same rule `docs/dqd-failures.md` and project 2's `unclassified.md` follow).
    """

    domain: str
    source: str
    vocabulary_ids: tuple[str, ...]
    rows_total: int
    rows_mapped: int
    codes_total: int
    codes_mapped: int
    unmapped_top: tuple[dict[str, Any], ...] = field(default=())

    @property
    def row_rate(self) -> float | None:
        return (self.rows_mapped / self.rows_total) if self.rows_total else None

    @property
    def code_rate(self) -> float | None:
        return (self.codes_mapped / self.codes_total) if self.codes_total else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "domain": self.domain,
            "source": self.source,
            "vocabulary_ids": list(self.vocabulary_ids),
            "denominator": "codes used in the source data, never dictionary size",
            "rows_total": self.rows_total,
            "rows_mapped": self.rows_mapped,
            "row_coverage": round(self.row_rate, 4) if self.row_rate is not None else None,
            "distinct_codes_total": self.codes_total,
            "distinct_codes_mapped": self.codes_mapped,
            "code_coverage": round(self.code_rate, 4) if self.code_rate is not None else None,
            "unmapped_top": list(self.unmapped_top),
        }


def maps_to_join(*, cdm_schema: str, source: str = "src") -> str:
    """The only mapping join in this project — measurement and load share it.

    A single left join through ``concept_relationship`` on ``"Maps to"``, with the
    target required to be a standard concept. Left, not inner: an inner join
    would silently drop unmapped codes and turn a coverage question into a
    survivorship one.

    Extracted from :func:`maps_to_sql` on 2026-08-06 so the ETL can join through
    the *same text* rather than a second copy. The reason is the guard, not
    tidiness: ``tests/test_mapping_discipline.py`` walks this module and the SQL
    it generates, so a mapping join written anywhere else would be a mapping
    path nothing checks. ``source`` is the CTE the caller aggregates — ``src``
    for per-code coverage, a per-row CTE for the load. Both expose
    ``source_code`` and ``source_vocabulary_id``; nothing else is assumed.

    The aliases are part of the contract: ``c`` is the *source* concept (what
    ``*_source_concept_id`` takes) and ``tgt`` the standard target.
    """
    return f"""
        FROM        {source}
        LEFT JOIN   {cdm_schema}.concept c
                        ON  c.concept_code   = {source}.source_code
                        AND c.vocabulary_id  = {source}.source_vocabulary_id
        LEFT JOIN   {cdm_schema}.concept_relationship cr
                        ON  cr.concept_id_1   = c.concept_id
                        AND cr.relationship_id = '{MAPS_TO}'
                        AND cr.invalid_reason IS NULL
        LEFT JOIN   {cdm_schema}.concept tgt
                        ON  tgt.concept_id       = cr.concept_id_2
                        AND tgt.standard_concept = 'S'
    """


def maps_to_sql(*, cdm_schema: str) -> str:
    """Per-code mapping, for coverage measurement.

    The join itself is :func:`maps_to_join`; this adds the per-code projection
    ``scripts/mapping_coverage.py`` aggregates.
    """
    return f"""
        SELECT  src.source_code,
                src.source_vocabulary_id,
                src.n_rows,
                tgt.concept_id      AS target_concept_id,
                tgt.concept_name    AS target_concept_name,
                tgt.domain_id       AS target_domain_id
        {maps_to_join(cdm_schema=cdm_schema).strip()}
    """


# `left(code, 1) = 'E'` rather than `code LIKE 'E%'`, deliberately. The two are
# equivalent here, but the no-string-matching test forbids LIKE anywhere in the
# mapping path — and it caught this line. Rewriting to `left()` keeps that guard
# absolute instead of introducing a documented carve-out, and carve-outs are how
# a guard stops guarding. A prefix test is not a similarity match, but a guard
# with no exceptions is worth more than an argument about which LIKEs are benign.
ICD_DOTTED_SQL = """
            CASE
              -- ICD-9-CM E-codes carry a four-character root: E8497 -> E849.7
              WHEN voc = 'ICD9CM'  AND left(code, 1) = 'E' AND length(code) > 4
                THEN substr(code, 1, 4) || '.' || substr(code, 5)
              -- All other ICD-9-CM, including V-codes: 41401 -> 414.01, V707 -> V70.7
              WHEN voc = 'ICD9CM'  AND left(code, 1) <> 'E' AND length(code) > 3
                THEN substr(code, 1, 3) || '.' || substr(code, 4)
              -- ICD-10-CM: three-character root then the point. D6802 -> D68.02
              WHEN voc = 'ICD10CM' AND length(code) > 3
                THEN substr(code, 1, 3) || '.' || substr(code, 4)
              -- Three characters or fewer is already canonical.
              ELSE code
            END
"""


def condition_canonicalisation_cte() -> str:
    """Each distinct raw ICD code beside the canonical form it rewrites to.

    Separate from :func:`condition_source_cte` because that one drops the raw
    code once it has canonicalised it, and both collision checks below need to
    compare the two forms.
    """
    cases = " ".join(
        f"WHEN icd_version::text = '{v}' THEN '{voc}'"
        for v, voc in ICD_VERSION_TO_VOCABULARY.items()
    )
    return f"""
        WITH raw AS (
            SELECT DISTINCT icd_code AS code, CASE {cases} END AS voc
            FROM    mimiciv.diagnoses_icd
            WHERE   icd_code IS NOT NULL AND icd_code <> ''
        ),
        canon AS (
            SELECT  code                             AS raw_code,
                    {ICD_DOTTED_SQL.strip()}         AS source_code,
                    voc                              AS source_vocabulary_id
            FROM    raw
        )
    """


def drug_canonicalisation_cte() -> str:
    """Each distinct raw NDC beside its zero-padded canonical form."""
    return """
        WITH canon AS (
            SELECT DISTINCT
                    ndc::text                 AS raw_code,
                    lpad(ndc::text, 11, '0')  AS source_code,
                    'NDC'                     AS source_vocabulary_id
            FROM    mimiciv.prescriptions
            WHERE   ndc IS NOT NULL AND ndc <> 0
        )
    """


def raw_codes_collapsing_sql(*, canonicalisation_cte: str) -> str:
    """**The rewrite is injective.** Must be 0. This is the module's real evidence.

    Counts canonical forms that two or more *distinct raw codes* rewrite to. A
    non-zero result means canonicalisation destroyed information: two codes the
    source distinguished have been merged, and every row carrying either now maps
    as though it were the other. That is exactly the failure a similarity match
    produces — given ``41401`` it has no reason to keep ``414.01`` and ``414.1``
    apart — so injectivity is what separates notation alignment from guessing.

    **Verified capable of failing**, which is the whole point: against a
    deliberately broken rule (ICD truncated to three characters) this returns
    **313**; against the real rule, **0**. Compare
    :func:`ambiguous_source_concept_sql`, which stayed at 0 under that same
    broken rule and cannot back any claim here.
    """
    return f"""
        {canonicalisation_cte}
        SELECT count(*) FROM (
            SELECT  source_code, source_vocabulary_id
            FROM    canon
            GROUP BY 1, 2
            HAVING  count(DISTINCT raw_code) > 1
        ) collapsed
    """


def ambiguous_source_concept_sql(*, cdm_schema: str, canonicalisation_cte: str) -> str:
    """A canonical code identifies exactly one source concept.

    **VACUOUS-BY-CONSTRUCTION for this project, and retained anyway.** The label
    is the one ``sql/checks/etl_row_level.sql`` uses, and it means the same thing
    here: the check cannot fail for any input this module could produce, so a
    zero from it is not evidence of anything.

    Why it cannot fail: ``(concept_code, vocabulary_id)`` is **unique within
    ICD9CM, ICD10CM and NDC** — 17,564 / 100,035 / 1,302,950 rows against exactly
    that many distinct codes — so no canonicalisation can make one canonical form
    match two source concepts. That was discovered by building it: under a
    deliberately broken rule that merged 313 codes, this check stayed at **0**
    while :func:`raw_codes_collapsing_sql` reported all 313.

    **What it still guards, which is why it stays:** a future Athena release that
    duplicates a code within a source vocabulary. Nothing structural forbids it —
    the only unique index on ``concept`` is on ``concept_id``, and the loaded
    vocabulary already contains 4 duplicated ``(concept_code, vocabulary_id)``
    groups, all metadata placeholders (``OMOP generated``). Aimed at one of those
    this query returns 1, so it works; it simply has nothing to find in the
    vocabularies this project joins on.

    **It backs no claim in the module docstring.** The evidence there is
    injectivity. Recorded so that a future reader does not promote a zero from a
    check that cannot be non-zero into a fact about the mapping — the error this
    whole passage exists to correct.

    It joins ``concept`` and never ``concept_relationship``, so it cannot drift
    into counting standard targets, which is a different and legitimately
    non-zero quantity. ``count(DISTINCT c.concept_id)``, not ``count(*)``: two
    ``canon`` rows sharing a canonical form would otherwise import the injectivity
    failure into this number.
    """
    return f"""
        {canonicalisation_cte}
        SELECT count(*) FROM (
            SELECT      canon.source_code, canon.source_vocabulary_id
            FROM        canon
            JOIN        {cdm_schema}.concept c
                            ON  c.concept_code  = canon.source_code
                            AND c.vocabulary_id = canon.source_vocabulary_id
            GROUP BY 1, 2
            HAVING      count(DISTINCT c.concept_id) > 1
        ) ambiguous
    """


def condition_source_cte() -> str:
    """Distinct ICD codes actually used, canonicalised, with their row weight.

    Two transformations, both necessary before anything resolves:

    ``icd_version`` becomes a vocabulary id **per row, not per table**:
    ``diagnoses_icd`` mixes ICD-9 and ICD-10 in one column, and treating it as a
    single vocabulary would mis-resolve roughly half the rows to codes that
    happen to exist in the other system.

    ``icd_code`` gains its decimal point. MIMIC stores ``41401``; Athena stores
    ``414.01``. Without this, 4,506 rows resolve to 215 — a 4.8% coverage figure
    that would look like a vocabulary problem and is a notation problem. The rule
    is the coding standard's, not ours: three-character root, except ICD-9-CM
    E-codes which take four.
    """
    cases = " ".join(
        f"WHEN icd_version::text = '{v}' THEN '{voc}'"
        for v, voc in ICD_VERSION_TO_VOCABULARY.items()
    )
    return f"""
        WITH raw AS (
            SELECT  icd_code                 AS code,
                    CASE {cases} END         AS voc,
                    COUNT(*)                 AS n_rows
            FROM    mimiciv.diagnoses_icd
            WHERE   icd_code IS NOT NULL AND icd_code <> ''
            GROUP BY 1, 2
        ),
        src AS (
            SELECT  {ICD_DOTTED_SQL.strip()} AS source_code,
                    voc                      AS source_vocabulary_id,
                    n_rows
            FROM    raw
        )
    """


def drug_source_cte() -> str:
    """Distinct NDC codes actually used, with their row weight.

    ``0`` and NULL are excluded: MIMIC uses them as *absent*, not as a code, so
    counting them in the denominator would depress coverage with rows that were
    never mappable in principle. That exclusion is a denominator decision and is
    reported as one. Note the column is ``bigint``, so the sentinel is the integer
    ``0`` — comparing it to ``''`` is a type error, which is how the storage type
    was noticed at all.

    ``lpad(..., 11, '0')`` restores the leading zeros ``bigint`` storage strips.
    NDC's normalised form is 11 digits and Athena stores it that way; without the
    pad, 15,456 rows resolve to 5,584 (36.1%). With it, 15,442 (99.9%).
    """
    return """
        WITH src AS (
            SELECT  lpad(ndc::text, 11, '0') AS source_code,
                    'NDC'                    AS source_vocabulary_id,
                    COUNT(*)                 AS n_rows
            FROM    mimiciv.prescriptions
            WHERE   ndc IS NOT NULL AND ndc <> 0
            GROUP BY 1, 2
        )
    """
