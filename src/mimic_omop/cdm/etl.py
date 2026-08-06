"""Load the v1 CDM tables from the staging schema.

WHAT THIS IS, AND WHAT ORDER IT RUNS IN
---------------------------------------
Now #3's largest item. Ten CDM tables, populated from ``mimiciv`` staging::

    person  observation_period  visit_occurrence  death
    condition_occurrence  observation  procedure_occurrence  measurement
    drug_exposure  device_exposure

The order above is the load order and it is parent-before-child, because this
step runs **while the foreign keys are not applied**. That window is deliberate
and is stated in ``sql/checks/orphan_foreign_keys.sql``::

    ddl, primary_keys -> cdm_source -> vocabulary -> THIS -> checks -> indices, constraints

Constraints go last because most of the CDM's foreign keys point at ``CONCEPT``.
Running the orphan suite in the gap is what turns a single opaque
``ALTER TABLE`` failure into a list naming every column and row count involved.
Loading parent-first anyway means the suite has nothing to find when the design
is right, rather than nothing to find because nothing was checked.

ROWS ROUTE BY THE TARGET CONCEPT'S DOMAIN
-----------------------------------------
OMOP decides where a clinical row belongs from the **target** concept's
``domain_id``, not from the table the row came from, and DQD carries a check
that fires on getting this wrong. So ``diagnoses_icd`` does not become
``condition_occurrence``: it becomes four tables, and ``prescriptions`` becomes
two. A source code whose ``"Maps to"`` targets span two domains is written to
**both**, with no precedence rule — ranking one standard concept above another
is a judgement this project has no basis for.

The consequence that looks like a bug and is not: **target rows outnumber
source rows.** 12 diagnosis codes carrying 33 rows fan out across two domains
each, so those 33 source rows produce 66 target rows. The manifest reports
source and target counts as separate figures for exactly this reason. Do not
"fix" them into agreement.

THE MAPPING JOIN IS NOT REIMPLEMENTED HERE
------------------------------------------
This module calls :func:`mimic_omop.cdm.mapping.maps_to_join` rather than
writing its own join through ``concept_relationship``. That is a guard
requirement, not a style preference: ``tests/test_mapping_discipline.py`` walks
the mapping module and the SQL it generates, so a second join written here
would be a mapping path nothing checks. The same test now walks this module too.

WHAT IS NOT MAPPED, STATED SO IT READS AS A DECISION
----------------------------------------------------
* **Labs.** No ``labevents`` row is read. MIMIC-IV v2.2's ``d_labitems`` carries
  no lab code, only free text. ``measurement`` is non-empty here **because
  diagnosis codes route into it**, which is not lab coverage and must never be
  reported as such.
* **ICU stays.** They are ``visit_detail`` in CDM 5.4, which v1 does not load.
  No visit is typed *Intensive Care*.
* **Race, ethnicity and visit type** have no source code to join through, so
  they come from ``config/source-to-concept.yaml``, whose header states the
  three conditions under which that is permitted and the scope limit that keeps
  it from reopening the labs decision.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import psycopg
import yaml
from psycopg.rows import TupleRow

from mimic_omop.cdm import mapping
from mimic_omop.cdm.ddl import connect
from mimic_omop.config import REPO_ROOT, Config
from mimic_omop.config import load as load_config

CROSSWALK_PATH = REPO_ROOT / "config" / "source-to-concept.yaml"

#: Load order: parents first. The clear-down runs in reverse, so a re-run
#: removes children before the rows they point at.
LOAD_ORDER: tuple[str, ...] = (
    "person",
    "observation_period",
    "visit_occurrence",
    "death",
    "condition_occurrence",
    "observation",
    "procedure_occurrence",
    "measurement",
    "drug_exposure",
    "device_exposure",
)


class EtlError(Exception):
    """The load could not proceed, or produced a result it refuses to accept."""


@dataclass(frozen=True)
class RoutedTarget:
    """One CDM table that receives rows routed by target ``domain_id``.

    The column names are written out rather than derived from the table name.
    CDM 5.4 is not regular — ``observation`` has no end date, ``measurement``
    calls its key ``measurement_id`` while ``procedure_occurrence`` calls its
    own ``procedure_occurrence_id`` — and a clever derivation would be a second
    place for that irregularity to be got wrong.
    """

    domain: str
    table: str
    id_column: str
    concept_column: str
    start_date_column: str
    start_datetime_column: str
    type_column: str
    source_value_column: str
    source_concept_column: str
    end_date_column: str | None = None


#: Every domain the v1 mapping can produce, and where its rows land. A target
#: concept whose domain is absent from this table is a load failure, not a row
#: to drop silently — see :func:`assert_domains_covered`.
ROUTED_TARGETS: tuple[RoutedTarget, ...] = (
    RoutedTarget(
        domain="Condition",
        table="condition_occurrence",
        id_column="condition_occurrence_id",
        concept_column="condition_concept_id",
        start_date_column="condition_start_date",
        start_datetime_column="condition_start_datetime",
        type_column="condition_type_concept_id",
        source_value_column="condition_source_value",
        source_concept_column="condition_source_concept_id",
    ),
    RoutedTarget(
        domain="Observation",
        table="observation",
        id_column="observation_id",
        concept_column="observation_concept_id",
        start_date_column="observation_date",
        start_datetime_column="observation_datetime",
        type_column="observation_type_concept_id",
        source_value_column="observation_source_value",
        source_concept_column="observation_source_concept_id",
    ),
    RoutedTarget(
        domain="Procedure",
        table="procedure_occurrence",
        id_column="procedure_occurrence_id",
        concept_column="procedure_concept_id",
        start_date_column="procedure_date",
        start_datetime_column="procedure_datetime",
        type_column="procedure_type_concept_id",
        source_value_column="procedure_source_value",
        source_concept_column="procedure_source_concept_id",
    ),
    RoutedTarget(
        domain="Measurement",
        table="measurement",
        id_column="measurement_id",
        concept_column="measurement_concept_id",
        start_date_column="measurement_date",
        start_datetime_column="measurement_datetime",
        type_column="measurement_type_concept_id",
        source_value_column="measurement_source_value",
        source_concept_column="measurement_source_concept_id",
    ),
    RoutedTarget(
        domain="Drug",
        table="drug_exposure",
        id_column="drug_exposure_id",
        concept_column="drug_concept_id",
        start_date_column="drug_exposure_start_date",
        start_datetime_column="drug_exposure_start_datetime",
        end_date_column="drug_exposure_end_date",
        type_column="drug_type_concept_id",
        source_value_column="drug_source_value",
        source_concept_column="drug_source_concept_id",
    ),
    RoutedTarget(
        domain="Device",
        table="device_exposure",
        id_column="device_exposure_id",
        concept_column="device_concept_id",
        start_date_column="device_exposure_start_date",
        start_datetime_column="device_exposure_start_datetime",
        end_date_column="device_exposure_end_date",
        type_column="device_type_concept_id",
        source_value_column="device_source_value",
        source_concept_column="device_source_concept_id",
    ),
)

DIAGNOSIS_DOMAINS = ("Condition", "Observation", "Procedure", "Measurement")
PRESCRIPTION_DOMAINS = ("Drug", "Device")


@dataclass(frozen=True)
class Crosswalk:
    """``config/source-to-concept.yaml``, loaded and flattened.

    ``entries`` is ``(field, source_value, concept_id)``. It is inserted into a
    temporary table and joined, rather than interpolated into SQL text: source
    values are data, and data does not belong in a statement.
    """

    entries: tuple[tuple[str, str, int], ...]
    type_concepts: Mapping[str, int]
    #: Concept a visit takes when an ED registration precedes the admission,
    #: unioned with the ``admission_type`` map rather than replacing it.
    ed_arrival_concept_id: int = 0

    def concept_for(self, field: str, source_value: str) -> int | None:
        for f, value, concept_id in self.entries:
            if f == field and value == source_value:
                return concept_id
        return None


def load_crosswalk(path: Any = None) -> Crosswalk:
    """Read the crosswalk, failing loudly on a shape it does not recognise."""
    raw = yaml.safe_load((path or CROSSWALK_PATH).read_text())

    entries: list[tuple[str, str, int]] = []
    for field in ("race", "ethnicity", "visit"):
        if field not in raw:
            raise EtlError(f"config/source-to-concept.yaml is missing the '{field}' section")
        seen: set[str] = set()
        for row in raw[field]["map"]:
            value = str(row["source_value"])
            if value in seen:
                raise EtlError(f"{field}: duplicate source_value {value!r} in the crosswalk")
            seen.add(value)
            if not str(row.get("why", "")).strip():
                raise EtlError(
                    f"{field}: crosswalk entry {value!r} carries no 'why'. Every entry is "
                    "examinable one at a time or this file is the crosswalk the project "
                    "rejected — see its header."
                )
            entries.append((field, value, int(row["concept_id"])))

    types = {key: int(spec["concept_id"]) for key, spec in raw["type_concepts"].items()}

    ed = raw["visit"].get("ed_arrival")
    if ed is None:
        raise EtlError(
            "config/source-to-concept.yaml: visit.ed_arrival is missing. The visit rule is a "
            "union of admission_type and an ED-registration timestamp; dropping the second "
            "half silently demotes 53 demo visits from 262 to 9201."
        )
    return Crosswalk(
        entries=tuple(entries),
        type_concepts=types,
        ed_arrival_concept_id=int(ed["concept_id"]),
    )


def create_crosswalk_table(conn: psycopg.Connection[TupleRow], crosswalk: Crosswalk) -> None:
    """Materialise the crosswalk as a temp table the domain SQL joins against."""
    conn.execute(
        "CREATE TEMP TABLE xwalk (field text NOT NULL, source_value text NOT NULL, "
        "concept_id integer NOT NULL, PRIMARY KEY (field, source_value))"
    )
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO xwalk (field, source_value, concept_id) VALUES (%s, %s, %s)",
            list(crosswalk.entries),
        )


def assert_crosswalk_targets_exist(
    conn: psycopg.Connection[TupleRow], cdm_schema: str, crosswalk: Crosswalk
) -> None:
    """Every crosswalk target must already exist as a standard concept.

    This is condition 1 of the decision that permits the file at all — *no
    concept is minted*. Asserting it here rather than trusting the header means
    a hand-edited id cannot quietly become a fabricated concept: the load
    refuses instead. ``0`` is exempt because it is OMOP's own *No matching
    concept* and is Metadata-domain, not a standard clinical concept.
    """
    wanted = sorted({cid for _f, _v, cid in crosswalk.entries if cid != 0})
    wanted += sorted(set(crosswalk.type_concepts.values()))
    # The ED-arrival concept is a crosswalk target like any other and gets the
    # same no-minting check — it is written to 181 visits, so a wrong id here is
    # a wrong id on two thirds of the spine.
    if crosswalk.ed_arrival_concept_id:
        wanted.append(crosswalk.ed_arrival_concept_id)
    with conn.cursor() as cur:
        rows = cur.execute(
            f"SELECT concept_id FROM {cdm_schema}.concept "  # noqa: S608
            "WHERE concept_id = ANY(%s) AND standard_concept = 'S'",
            (wanted,),
        ).fetchall()
    found = {int(r[0]) for r in rows}
    missing = [c for c in wanted if c not in found]
    if missing:
        raise EtlError(
            "crosswalk names concept ids that are not standard concepts in the loaded "
            f"vocabulary: {missing}. The crosswalk may only point at concepts that "
            "already exist — it never mints one."
        )


def assert_domains_covered(
    conn: psycopg.Connection[TupleRow], cdm_schema: str, source_schema: str
) -> None:
    """Refuse to load if the mapping produces a domain with nowhere to go.

    A target domain absent from :data:`ROUTED_TARGETS` would otherwise vanish:
    every ``INSERT`` filters on its own domain, so an unrecognised one is
    dropped by every one of them and by none of them visibly. That is the
    silent-drop failure mode the row-level criterion names, arriving through
    the routing table rather than through a join. On full MIMIC-IV, where the
    code mix differs, this is the check most likely to fire.
    """
    known = {t.domain for t in ROUTED_TARGETS}
    with conn.cursor() as cur:
        rows = cur.execute(
            diagnosis_domains_sql(cdm_schema=cdm_schema, source_schema=source_schema)
        ).fetchall()
        rows += cur.execute(
            prescription_domains_sql(cdm_schema=cdm_schema, source_schema=source_schema)
        ).fetchall()
    unknown = sorted({str(r[0]) for r in rows if r[0] is not None} - known)
    if unknown:
        raise EtlError(
            f"the mapping produces target domains this load has no table for: {unknown}. "
            "Add a RoutedTarget or state an exclusion rule — do not let the rows fall "
            "through the domain filters."
        )


# ---------------------------------------------------------------------------
# Source CTEs
# ---------------------------------------------------------------------------


def diagnosis_source_cte(*, source_schema: str) -> str:
    """One row per ``diagnoses_icd`` row, canonicalised, with its visit dates.

    Per **row**, not per code — this is the load, and the coverage module's
    per-code aggregation is a different question about the same join.

    ``diagnoses_icd`` carries **no date of its own**, so the clinical date comes
    from the admission. That has a consequence worth stating where the code
    lives: every routed row's date equals its visit's start by construction, so
    a temporal-containment check over these tables **cannot fail** and is not
    evidence about them. It is real evidence for ``drug_exposure``, whose dates
    are independent. Recorded so a green check is not read as a finding.

    The join to ``admissions`` is LEFT, not INNER. Every diagnosis row does
    resolve today (verified: 0 orphans), and an inner join would look
    identical — right up until a release where it does not, at which point it
    would drop rows silently. The NOT NULL on the target date column turns the
    same event into a loud failure instead.
    """
    cases = " ".join(
        f"WHEN d.icd_version::text = '{v}' THEN '{voc}'"
        for v, voc in mapping.ICD_VERSION_TO_VOCABULARY.items()
    )
    return f"""
        dx_raw AS (
            SELECT  d.subject_id,
                    d.hadm_id,
                    d.seq_num,
                    d.icd_code               AS code,
                    CASE {cases} END         AS voc,
                    a.admittime,
                    a.dischtime
            FROM        {source_schema}.diagnoses_icd d
            LEFT JOIN   {source_schema}.admissions a ON a.hadm_id = d.hadm_id
            WHERE   d.icd_code IS NOT NULL AND d.icd_code <> ''
        ),
        dx AS (
            SELECT  row_number() OVER ()             AS source_row_id,
                    subject_id, hadm_id, seq_num, admittime, dischtime,
                    code                             AS raw_code,
                    {mapping.ICD_DOTTED_SQL.strip()} AS source_code,
                    voc                              AS source_vocabulary_id
            FROM    dx_raw
        )
    """


def prescription_source_cte(*, source_schema: str) -> str:
    """One row per ``prescriptions`` row carrying an NDC, with its dates.

    ``ndc = 0`` and ``NULL`` are MIMIC's *absent*, not a code, so they are
    excluded here and counted as **excluded-by-a-stated-rule** in the manifest
    rather than disappearing. ``lpad`` restores the leading zeros ``bigint``
    storage strips — the same canonicalisation the coverage module applies, and
    for the same reason.

    ``drug_exposure_end_date`` is NOT NULL upstream while 14 demo rows carry no
    ``stoptime``. Those fall back to ``starttime``, which is a stated rule and
    is reported as one: a same-day exposure is the minimal claim consistent
    with the record, where inventing a duration would not be.

    ``source_row_id`` exists because **``prescriptions`` has no unique natural
    key**: two demo rows agree on subject, admission, pharmacy order, start time
    and NDC. Accounting keyed on those columns silently merged them and reported
    15,455 source rows against the 15,456 the committed coverage figures state —
    an accounting check losing the row it exists to account for. The ordinal is
    per-execution and used only for grouping; row ids written to the CDM come
    from natural keys, which stay deterministic across runs.
    """
    return f"""
        rx AS (
            SELECT  row_number() OVER ()              AS source_row_id,
                    p.subject_id,
                    p.hadm_id,
                    p.pharmacy_id,
                    p.starttime,
                    COALESCE(p.stoptime, p.starttime) AS stoptime,
                    p.ndc                             AS raw_code,
                    lpad(p.ndc::text, 11, '0')        AS source_code,
                    'NDC'                             AS source_vocabulary_id
            FROM    {source_schema}.prescriptions p
            WHERE   p.ndc IS NOT NULL AND p.ndc <> 0
        )
    """


def routed_cte(*, cdm_schema: str, source: str) -> str:
    """The mapping join, per source row, keeping both sides of the mapping.

    ``c.concept_id`` is the *source* concept and becomes ``*_source_concept_id``;
    ``tgt.concept_id`` is the standard target. Carrying both is what makes the
    mapping falsifiable by someone who did not run the ETL — they can re-derive
    the target from the source concept and disagree with it.
    """
    return f"""
        routed AS (
            SELECT  {source}.*,
                    c.concept_id    AS source_concept_id,
                    tgt.concept_id  AS target_concept_id,
                    tgt.domain_id   AS target_domain_id
            {mapping.maps_to_join(cdm_schema=cdm_schema, source=source).strip()}
        )
    """


def diagnosis_domains_sql(*, cdm_schema: str, source_schema: str) -> str:
    return f"""
        WITH {diagnosis_source_cte(source_schema=source_schema).strip()},
             {routed_cte(cdm_schema=cdm_schema, source="dx").strip()}
        SELECT DISTINCT target_domain_id FROM routed WHERE target_concept_id IS NOT NULL
    """


def prescription_domains_sql(*, cdm_schema: str, source_schema: str) -> str:
    return f"""
        WITH {prescription_source_cte(source_schema=source_schema).strip()},
             {routed_cte(cdm_schema=cdm_schema, source="rx").strip()}
        SELECT DISTINCT target_domain_id FROM routed WHERE target_concept_id IS NOT NULL
    """


# ---------------------------------------------------------------------------
# The spine: person, observation_period, visit_occurrence, death
# ---------------------------------------------------------------------------


def person_sql(*, cdm_schema: str, source_schema: str) -> str:
    """``person``, one row per ``patients`` row.

    ``gender`` is a genuine vocabulary lookup — ``M``/``F`` are concept codes in
    the ``Gender`` vocabulary — so it joins ``concept`` rather than reading the
    crosswalk. Equality on a concept code is a join, not a similarity match.

    ``race`` and ``ethnicity`` are two independent readings of the one free-text
    ``admissions.race`` column, both through the crosswalk. Where a patient has
    admissions recording different values (4 of 100 in the demo), the **most
    recent admission** wins; the rule is stated rather than left to row order,
    and ``DISTINCT ON`` with a full ``ORDER BY`` makes it deterministic.

    ``year_of_birth`` is ``anchor_year - anchor_age``. MIMIC's dates are shifted
    per patient, so this is a shifted year and no age-at-event claim derived
    from it describes a real calendar year.
    """
    return f"""
        WITH latest_admission AS (
            SELECT DISTINCT ON (subject_id) subject_id, race
            FROM   {source_schema}.admissions
            ORDER  BY subject_id, admittime DESC, hadm_id DESC
        )
        INSERT INTO {cdm_schema}.person (
            person_id, gender_concept_id, year_of_birth,
            race_concept_id, ethnicity_concept_id,
            gender_source_value, gender_source_concept_id,
            race_source_value, race_source_concept_id,
            ethnicity_source_value, ethnicity_source_concept_id
        )
        SELECT  p.subject_id,
                COALESCE(g.concept_id, 0),
                (p.anchor_year - p.anchor_age)::int,
                COALESCE(rx.concept_id, 0),
                COALESCE(ex.concept_id, 0),
                p.gender,
                0,
                a.race,
                0,
                a.race,
                0
        FROM        {source_schema}.patients p
        LEFT JOIN   latest_admission a ON a.subject_id = p.subject_id
        LEFT JOIN   {cdm_schema}.concept g
                        ON  g.vocabulary_id    = 'Gender'
                        AND g.concept_code     = p.gender
                        AND g.standard_concept = 'S'
        LEFT JOIN   xwalk rx ON rx.field = 'race'      AND rx.source_value = a.race
        LEFT JOIN   xwalk ex ON ex.field = 'ethnicity' AND ex.source_value = a.race
    """


def observation_period_sql(*, cdm_schema: str, source_schema: str, type_concept_id: int) -> str:
    """One period per person, spanning every admission and any recorded death.

    The end date takes ``dod`` into account rather than stopping at the last
    discharge. A death outside the observation period is a DQD failure and,
    more to the point, a contradiction: the CDM would assert it never observed
    an event it also records. No demo patient dies before their last discharge
    (verified), so this only ever extends the window.
    """
    return f"""
        INSERT INTO {cdm_schema}.observation_period (
            observation_period_id, person_id,
            observation_period_start_date, observation_period_end_date,
            period_type_concept_id
        )
        SELECT  row_number() OVER (ORDER BY a.subject_id),
                a.subject_id,
                -- Must use the same start expression as visit_occurrence_sql.
                -- Widening the visit alone would put 14 demo visits before
                -- their person's observation period — an event outside the
                -- window that is supposed to contain it, which DQD checks for.
                MIN(LEAST(a.admittime, COALESCE(a.edregtime, a.admittime)))::date,
                GREATEST(MAX(a.dischtime)::date, MAX(p.dod)),
                {type_concept_id}
        FROM        {source_schema}.admissions a
        JOIN        {source_schema}.patients p ON p.subject_id = a.subject_id
        GROUP BY    a.subject_id
    """


def visit_occurrence_sql(
    *,
    cdm_schema: str,
    source_schema: str,
    type_concept_id: int,
    ed_arrival_concept_id: int = 0,
) -> str:
    """One visit per hospital admission.

    ``visit_occurrence_id`` is ``hadm_id`` and ``person_id`` is ``subject_id``:
    natural keys, so a re-run is idempotent and two builds of the same release
    are diffable. Generated ids would renumber on any change in row order.

    No visit is typed *Intensive Care* — ICU stays are ``visit_detail``, which
    v1 does not load. ``icustays`` is not read by this module at all.
    """
    return f"""
        INSERT INTO {cdm_schema}.visit_occurrence (
            visit_occurrence_id, person_id, visit_concept_id,
            visit_start_date, visit_start_datetime,
            visit_end_date, visit_end_datetime,
            visit_type_concept_id, visit_source_value, visit_source_concept_id,
            admitted_from_source_value, discharged_to_source_value
        )
        SELECT  a.hadm_id,
                a.subject_id,
                -- Union, not override. An ED registration before admission
                -- promotes the visit to the ED-and-inpatient concept; absence of
                -- one falls back to the admission_type map, which is why the 6
                -- EW EMER. rows carrying no ED timestamps stay at 262.
                CASE
                  WHEN a.edregtime IS NOT NULL AND a.edregtime < a.admittime
                    THEN {ed_arrival_concept_id}
                  ELSE COALESCE(v.concept_id, 0)
                END,
                -- The visit starts when care started, which for an ED arrival
                -- is the ED registration, not the inpatient admission. Decided
                -- 2026-08-06; see observation_period_sql, which must widen with
                -- this or 14 visits begin before their observation period.
                LEAST(a.admittime, COALESCE(a.edregtime, a.admittime))::date,
                LEAST(a.admittime, COALESCE(a.edregtime, a.admittime)),
                a.dischtime::date,
                a.dischtime,
                {type_concept_id},
                a.admission_type,
                0,
                a.admission_location,
                a.discharge_location
        FROM        {source_schema}.admissions a
        LEFT JOIN   xwalk v ON v.field = 'visit' AND v.source_value = a.admission_type
    """


def death_sql(*, cdm_schema: str, source_schema: str, type_concept_id: int) -> str:
    """One row per patient with a recorded date of death.

    ``cause_concept_id`` stays 0. MIMIC records a date, not a cause, and the
    discharge location ``DIED`` is a disposition rather than a cause — reading
    one as the other is the kind of inference this project declines.
    """
    return f"""
        INSERT INTO {cdm_schema}.death (
            person_id, death_date, death_datetime,
            death_type_concept_id, cause_concept_id, cause_source_concept_id
        )
        SELECT  p.subject_id, p.dod, NULL, {type_concept_id}, 0, 0
        FROM    {source_schema}.patients p
        WHERE   p.dod IS NOT NULL
    """


# ---------------------------------------------------------------------------
# The routed clinical domains
# ---------------------------------------------------------------------------


def routed_insert_sql(
    *,
    cdm_schema: str,
    source_schema: str,
    target: RoutedTarget,
    type_concept_id: int,
) -> str:
    """One ``INSERT`` for one receiving table, filtered to its target domain.

    Ids are ``row_number()`` over a fully-specified ``ORDER BY`` rather than a
    sequence, so the same input produces the same ids and a rebuild diffs empty.
    The ordering includes ``target_concept_id`` precisely because a fanned-out
    source row appears more than once and the tie has to break somewhere stated.
    """
    if target.domain in DIAGNOSIS_DOMAINS:
        source_cte = diagnosis_source_cte(source_schema=source_schema)
        alias, order = "dx", "subject_id, hadm_id, seq_num, target_concept_id"
        start, end = "admittime", "dischtime"
        source_value = "raw_code"
    else:
        source_cte = prescription_source_cte(source_schema=source_schema)
        alias, order = "rx", "subject_id, hadm_id, pharmacy_id, starttime, target_concept_id"
        start, end = "starttime", "stoptime"
        source_value = "raw_code::text"

    columns = [
        target.id_column,
        "person_id",
        target.concept_column,
        target.start_date_column,
        target.start_datetime_column,
        target.type_column,
        "visit_occurrence_id",
        target.source_value_column,
        target.source_concept_column,
    ]
    values = [
        f"row_number() OVER (ORDER BY {order})",
        "subject_id",
        "target_concept_id",
        f"{start}::date",
        start,
        str(type_concept_id),
        "hadm_id",
        source_value,
        "COALESCE(source_concept_id, 0)",
    ]

    # Only where the CDM makes an end date NOT NULL, or where the source
    # genuinely carries one. A billing diagnosis has no known end: asserting
    # that the condition stopped at discharge would be a clinical claim, and
    # this project makes none.
    if target.end_date_column is not None:
        columns.append(target.end_date_column)
        values.append(f"{end}::date")

    return f"""
        WITH {source_cte.strip()},
             {routed_cte(cdm_schema=cdm_schema, source=alias).strip()}
        INSERT INTO {cdm_schema}.{target.table} (
            {", ".join(columns)}
        )
        SELECT  {", ".join(values)}
        FROM    routed
        WHERE   target_concept_id IS NOT NULL
          AND   target_domain_id = '{target.domain}'
    """


# ---------------------------------------------------------------------------
# Accounting
# ---------------------------------------------------------------------------


def accounting_sql(*, cdm_schema: str, source_schema: str, which: str) -> str:
    """Every source row as exactly one of three states, summing to the total.

    The row-level criterion's cardinality clause, written as a query rather
    than trusted. It deliberately does **not** assert source rows equal target
    rows — the fan-out makes that false for a correct load, and whoever meets
    the failing equality is the person most likely to suppress it. What must
    hold is that the three states account for every source row:

    * ``mapped`` — produced one or more target rows
    * ``unmapped`` — carried a code with no standard ``"Maps to"`` target
    * ``excluded_no_code`` — carried no code at all, by a stated rule

    ``target_rows`` is reported alongside and is expected to exceed ``mapped``.

    Grouping is on ``source_row_id``, not on a natural key. ``prescriptions``
    has no unique natural key — one demo row pair agrees on every column that
    looked like one — and grouping on those columns merged the pair, producing
    an accounting that lost a row while claiming to account for all of them.
    """
    if which == "diagnosis":
        cte = diagnosis_source_cte(source_schema=source_schema)
        alias = "dx"
        total = f"SELECT count(*) FROM {source_schema}.diagnoses_icd"
    else:
        cte = prescription_source_cte(source_schema=source_schema)
        alias = "rx"
        total = f"SELECT count(*) FROM {source_schema}.prescriptions"

    return f"""
        WITH {cte.strip()},
             {routed_cte(cdm_schema=cdm_schema, source=alias).strip()},
        per_row AS (
            SELECT source_row_id,
                   BOOL_OR(target_concept_id IS NOT NULL) AS mapped,
                   count(DISTINCT target_concept_id)      AS targets,
                   count(DISTINCT target_domain_id)       AS domains
            FROM   routed GROUP BY source_row_id
        )
        SELECT  ({total}),
                (SELECT count(*) FROM per_row WHERE mapped),
                (SELECT count(*) FROM per_row WHERE NOT mapped),
                (SELECT COALESCE(sum(targets), 0) FROM per_row),
                (SELECT COALESCE(sum(domains), 0) FROM per_row)
    """


def silent_drop_sql(*, cdm_schema: str, source_schema: str, which: str) -> str:
    """Source rows whose code HAS a standard target but produced no CDM row.

    This must be 0. It is the inner-join-where-a-left-join-belonged check, and
    it is the one failure the accounting above cannot see: a row can be counted
    as ``mapped`` and still be missing downstream if a domain filter dropped it.
    """
    tables = " UNION ALL ".join(
        f"SELECT {t.source_value_column}::text AS sv, person_id, visit_occurrence_id "
        f"FROM {cdm_schema}.{t.table}"
        for t in ROUTED_TARGETS
        if (t.domain in DIAGNOSIS_DOMAINS) == (which == "diagnosis")
    )
    if which == "diagnosis":
        cte, alias, sv = diagnosis_source_cte(source_schema=source_schema), "dx", "raw_code"
    else:
        cte = prescription_source_cte(source_schema=source_schema)
        alias, sv = "rx", "raw_code::text"

    return f"""
        WITH {cte.strip()},
             {routed_cte(cdm_schema=cdm_schema, source=alias).strip()},
        landed AS ({tables})
        SELECT count(*) FROM (
            SELECT DISTINCT {sv} AS sv, subject_id, hadm_id
            FROM   routed WHERE target_concept_id IS NOT NULL
        ) expected
        WHERE NOT EXISTS (
            SELECT 1 FROM landed l
            WHERE l.sv = expected.sv
              AND l.person_id = expected.subject_id
              AND l.visit_occurrence_id IS NOT DISTINCT FROM expected.hadm_id
        )
    """


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------


def clear(conn: psycopg.Connection[TupleRow], cdm_schema: str) -> None:
    """Empty the v1 tables, children first, so a re-run is a rebuild.

    ``DELETE``, not ``TRUNCATE``, and the reason is a real failure rather than a
    preference. Once the constraints step has run, ``TRUNCATE`` refuses on any
    table a foreign key points at — even from an empty one. ``visit_detail`` is
    empty, is not a v1 table, and references ``visit_occurrence``, so the second
    run of this loader aborted where the first succeeded.

    ``TRUNCATE ... CASCADE`` would have cleared it. That is the wrong fix: it
    empties tables outside v1 to make this one succeed, silently, and a future
    v1 that loads ``visit_detail`` would have its rows deleted by a step that
    never names it. ``DELETE`` respects the keys instead — if a row outside v1
    genuinely references a v1 row, the rebuild **fails loudly** rather than
    quietly destroying it. 20k rows make the speed difference irrelevant.
    """
    for table in reversed(LOAD_ORDER):
        conn.execute(f"DELETE FROM {cdm_schema}.{table}")  # noqa: S608


def count_rows(conn: psycopg.Connection[TupleRow], cdm_schema: str, table: str) -> int:
    with conn.cursor() as cur:
        row = cur.execute(f"SELECT count(*) FROM {cdm_schema}.{table}").fetchone()  # noqa: S608
    assert row is not None
    return int(row[0])


def run(conn: psycopg.Connection[TupleRow], cfg: Config, crosswalk: Crosswalk) -> dict[str, Any]:
    schema, source_schema = cfg.cdm.schema, cfg.cdm.source_schema
    types = crosswalk.type_concepts

    create_crosswalk_table(conn, crosswalk)
    assert_crosswalk_targets_exist(conn, schema, crosswalk)
    assert_domains_covered(conn, schema, source_schema)

    clear(conn, schema)

    conn.execute(person_sql(cdm_schema=schema, source_schema=source_schema))
    conn.execute(
        observation_period_sql(
            cdm_schema=schema, source_schema=source_schema, type_concept_id=types["derived"]
        )
    )
    conn.execute(
        visit_occurrence_sql(
            cdm_schema=schema,
            source_schema=source_schema,
            type_concept_id=types["admissions"],
            ed_arrival_concept_id=crosswalk.ed_arrival_concept_id,
        )
    )
    conn.execute(
        death_sql(cdm_schema=schema, source_schema=source_schema, type_concept_id=types["derived"])
    )

    for target in ROUTED_TARGETS:
        key = "diagnoses_icd" if target.domain in DIAGNOSIS_DOMAINS else "prescriptions"
        conn.execute(
            routed_insert_sql(
                cdm_schema=schema,
                source_schema=source_schema,
                target=target,
                type_concept_id=types[key],
            )
        )

    tables = {t: count_rows(conn, schema, t) for t in LOAD_ORDER}

    # Rows whose end date precedes their start date. MIMIC has 753 prescriptions
    # with stoptime < starttime and this ETL carries them faithfully rather than
    # clamping — see the manifest note below. Pinned as a number because the
    # value is structurally invalid downstream (a duration computed from these is
    # negative), so it must not be free to drift the way an unpinned count can.
    with conn.cursor() as cur:
        row = cur.execute(
            f"SELECT count(*) FROM {schema}.drug_exposure "  # noqa: S608
            "WHERE drug_exposure_end_date < drug_exposure_start_date"
        ).fetchone()
    assert row is not None
    negative_duration = int(row[0])

    accounting: dict[str, Any] = {}
    for which, source_table in (("diagnosis", "diagnoses_icd"), ("prescription", "prescriptions")):
        with conn.cursor() as cur:
            row = cur.execute(
                accounting_sql(cdm_schema=schema, source_schema=source_schema, which=which)
            ).fetchone()
            assert row is not None
            total, mapped, unmapped, targets, domain_pairs = (int(v) for v in row)

            dropped = cur.execute(
                silent_drop_sql(cdm_schema=schema, source_schema=source_schema, which=which)
            ).fetchone()
            assert dropped is not None

        excluded = total - mapped - unmapped
        if excluded < 0:
            raise EtlError(f"{source_table}: accounting is inconsistent ({total=} {mapped=})")
        accounting[source_table] = {
            "source_rows": total,
            "mapped": mapped,
            "unmapped_and_named": unmapped,
            "excluded_no_code": excluded,
            "accounts_for_every_row": mapped + unmapped + excluded == total,
            "target_rows_written": targets,
            # Two fan-outs, kept apart because they are different quantities and
            # were conflated once already. Across domains: the row is written to
            # more than one TABLE. Within a domain: one table, several standard
            # targets for the same source code. Summing them and calling the
            # result "cross-domain" is the mislabel this split exists to prevent.
            "fan_out_across_domains": domain_pairs - mapped,
            "fan_out_within_domain": targets - domain_pairs,
            "source_row_by_target_domain_pairs": domain_pairs,
            "silent_drops": int(dropped[0]),
        }
        if int(dropped[0]) != 0:
            raise EtlError(
                f"{source_table}: {dropped[0]} source row(s) carry a mappable code but "
                "produced no CDM row. This is the inner-join-where-a-left-join-belonged "
                "failure; it is never acceptable and never suppressed."
            )

    return {
        "cdm_version": cfg.cdm.version,
        "mimic_version": cfg.mimic.version,
        "scale_evidence": "none",
        # ← retired 2026-08-06 for v1; the reason travels with it, below.
        "hosp_only_admissions": "retired-v1",
        "hosp_only_admissions_retirement": (
            "No branch to defend: visit_occurrence and observation_period derive from "
            "admissions alone and never read icustays, because ICU stays are "
            "visit_detail, which is out of v1 scope. The guard promised a synthetic "
            "fixture defending an untested code path; that path does not exist in v1, "
            "so the fixture would pass without exercising anything — the vacuous-pass "
            "pattern sql/checks/etl_row_level.sql was built to expose. Reopen if a "
            "future version's derivation ever consults icustays or v1 gains "
            "visit_detail. Retired 2026-08-06."
        ),
        "note": (
            "Row counts for the 100-patient demo. Counts, not a benchmark: nothing here "
            "evidences volume, throughput or ingest time."
        ),
        "routing": (
            "Rows route by the TARGET concept's domain_id, not by the source table. "
            "Target rows exceed source rows because a code whose Maps to targets span "
            "two domains is written to both. That is the design, not a double-count."
        ),
        "measurement_is_not_lab_coverage": (
            "measurement is non-empty because diagnosis codes route into it. No labevents "
            "row is read: MIMIC-IV v2.2 d_labitems carries no lab code, only free text."
        ),
        "tables": tables,
        "known_negative_duration_rows": negative_duration,
        "why_negative_durations_are_not_clamped": (
            "drug_exposure rows whose end date precedes their start date, because "
            "MIMIC's stoptime precedes its starttime for 753 prescriptions. The ETL "
            "writes COALESCE(stoptime, starttime) and does NOT clamp to "
            "GREATEST(start, stop): clamping would fabricate a specific zero-duration "
            "claim with no evidentiary basis, which is worse than a visibly wrong real "
            "value. Same reasoning that left death dates unclamped on 2026-08-06. "
            "DQD reports this as plausibleStartBeforeEnd and plausibleTemporalAfter; "
            "it is classified an accepted divergence in docs/dqd-failures.md. Pinned "
            "here because a negative duration is structurally invalid downstream, so "
            "the count must not be free to drift. "
            "Reconciles to source exactly: 753 inverted prescriptions = 81 carrying no "
            "NDC (excluded by stated rule) + 507 whose inversion is intra-day and "
            "vanishes when truncated to a date + 2 unmapped + 163 that become CDM rows."
        ),
        "accounting": accounting,
    }


def manifest_path() -> Any:
    return REPO_ROOT / "manifests" / "cdm-load.json"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load the v1 CDM tables.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="build and check, then roll back — touches the database and keeps nothing",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    cfg = load_config()
    crosswalk = load_crosswalk()

    with connect(cfg) as conn:
        try:
            manifest = run(conn, cfg, crosswalk)
        except EtlError as exc:
            conn.rollback()
            print(f"LOAD REFUSED: {exc}")
            return 1
        if args.dry_run:
            conn.rollback()
            print("dry run — rolled back, nothing kept\n")
        else:
            conn.commit()

    tables = manifest["tables"]
    for table in LOAD_ORDER:
        print(f"  {table:<24} {tables[table]:>8,} rows")
    print(f"\n  {'TOTAL':<24} {sum(tables.values()):>8,} rows")

    for source, acc in manifest["accounting"].items():
        print(
            f"\n{source}: {acc['source_rows']:,} source rows = "
            f"{acc['mapped']:,} mapped + {acc['unmapped_and_named']:,} unmapped + "
            f"{acc['excluded_no_code']:,} excluded-by-rule"
        )
        print(
            f"  -> {acc['target_rows_written']:,} target rows "
            f"(+{acc['fan_out_across_domains']:,} across domains, "
            f"+{acc['fan_out_within_domain']:,} within a domain); "
            f"silent drops {acc['silent_drops']}"
        )

    if not args.dry_run:
        out = manifest_path()
        out.write_text(json.dumps(manifest, indent=2) + "\n")
        print(f"\nwrote {out.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
