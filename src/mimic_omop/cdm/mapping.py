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

**Coverage is a rate with a stated denominator, and the denominator is codes
*used*.** ``d_icd_diagnoses`` ships complete at 109,775 rows against 1,472
distinct codes actually present in ``diagnoses_icd``; coverage over the
dictionary would be a different and far more flattering number about nothing.
Both a row-weighted and a distinct-code rate are reported, because they answer
different questions: row-weighted says how much of the data maps, distinct says
how much of the vocabulary surface is covered.

v1 maps six domains. ``measurement`` is deliberately absent — MIMIC-IV v2.2's
``d_labitems`` carries no lab code at all, only free text, so there is nothing
for this module to join on. See the criteria amendment in the project plan;
mapping labs would require exactly the string matching this file forbids.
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


def maps_to_sql(*, cdm_schema: str) -> str:
    """The only mapping expression in this project.

    A single left join through ``concept_relationship`` on ``"Maps to"``, with the
    target required to be a standard concept. Left, not inner: an inner join
    would silently drop unmapped codes and turn a coverage question into a
    survivorship one.
    """
    return f"""
        SELECT  src.source_code,
                src.source_vocabulary_id,
                src.n_rows,
                tgt.concept_id      AS target_concept_id,
                tgt.concept_name    AS target_concept_name,
                tgt.domain_id       AS target_domain_id
        FROM        src
        LEFT JOIN   {cdm_schema}.concept c
                        ON  c.concept_code   = src.source_code
                        AND c.vocabulary_id  = src.source_vocabulary_id
        LEFT JOIN   {cdm_schema}.concept_relationship cr
                        ON  cr.concept_id_1   = c.concept_id
                        AND cr.relationship_id = '{MAPS_TO}'
                        AND cr.invalid_reason IS NULL
        LEFT JOIN   {cdm_schema}.concept tgt
                        ON  tgt.concept_id       = cr.concept_id_2
                        AND tgt.standard_concept = 'S'
    """


def condition_source_cte() -> str:
    """Distinct ICD codes actually used, with their row weight and vocabulary.

    ``icd_version`` is mapped to a vocabulary id per row rather than per table:
    ``diagnoses_icd`` mixes ICD-9 and ICD-10 in one column, and treating it as a
    single vocabulary would mis-resolve roughly half the rows to codes that
    happen to exist in the wrong system.
    """
    cases = " ".join(
        f"WHEN icd_version::text = '{v}' THEN '{voc}'"
        for v, voc in ICD_VERSION_TO_VOCABULARY.items()
    )
    return f"""
        WITH src AS (
            SELECT  icd_code                      AS source_code,
                    CASE {cases} END              AS source_vocabulary_id,
                    COUNT(*)                      AS n_rows
            FROM    mimiciv.diagnoses_icd
            WHERE   icd_code IS NOT NULL AND icd_code <> ''
            GROUP BY 1, 2
        )
    """


def drug_source_cte() -> str:
    """Distinct NDC codes actually used, with their row weight.

    ``'0'`` and empty are excluded: MIMIC uses them as *absent*, not as a code,
    so counting them in the denominator would depress coverage with rows that
    were never mappable in principle. That exclusion is a denominator decision
    and is reported as one.
    """
    return """
        WITH src AS (
            SELECT  ndc          AS source_code,
                    'NDC'        AS source_vocabulary_id,
                    COUNT(*)     AS n_rows
            FROM    mimiciv.prescriptions
            WHERE   ndc IS NOT NULL AND ndc <> '' AND ndc <> '0'
            GROUP BY 1, 2
        )
    """
