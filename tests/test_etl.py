"""The load's own guards: routing completeness, crosswalk discipline, accounting.

These are structural checks over generated SQL and loaded configuration. They
need no database, deliberately — a test that only fails when Postgres is up is
a test that stops running. The figures the load actually produced are asserted
against `manifests/cdm-load.json`, which is the artifact a stranger reads.

Three things earned a test here rather than a comment, each after being got
wrong or nearly got wrong on 2026-08-06:

1. A target domain with no receiving table would be dropped by every INSERT's
   domain filter and by none of them visibly.
2. Accounting keyed on a natural key merged two `prescriptions` rows that share
   every column that looked like one, and reported 15,455 source rows where the
   committed coverage figures say 15,456.
3. Target-row count and source-row-by-domain count are different quantities
   that were briefly the same number's two names.
"""

from __future__ import annotations

import json

import pytest
import yaml

from mimic_omop.cdm import etl
from mimic_omop.config import REPO_ROOT

MANIFEST = REPO_ROOT / "manifests" / "cdm-load.json"
CROSSWALK = REPO_ROOT / "config" / "source-to-concept.yaml"


@pytest.fixture(scope="module")
def manifest() -> dict:
    return json.loads(MANIFEST.read_text())


@pytest.fixture(scope="module")
def crosswalk() -> etl.Crosswalk:
    return etl.load_crosswalk()


# --- routing completeness ---------------------------------------------------


def test_every_routed_domain_has_exactly_one_receiving_table():
    """Two tables claiming one domain would double-write; none would drop."""
    domains = [t.domain for t in etl.ROUTED_TARGETS]
    assert len(domains) == len(set(domains))
    assert set(domains) == set(etl.DIAGNOSIS_DOMAINS) | set(etl.PRESCRIPTION_DOMAINS)


def test_v1_is_ten_tables_and_load_order_is_parents_first():
    """Ten, not eight. `observation` was omitted from the count until 2026-08-06
    while being named in the routing sentence beside it, and `device_exposure`
    was settled the same day. Pinned so the count cannot drift back."""
    assert len(etl.LOAD_ORDER) == 10
    assert set(t.table for t in etl.ROUTED_TARGETS) <= set(etl.LOAD_ORDER)
    for parent in ("person", "observation_period", "visit_occurrence"):
        assert parent in etl.LOAD_ORDER
    # Every clinical table carries person_id and visit_occurrence_id, so person
    # must be first and no clinical table may precede it.
    assert etl.LOAD_ORDER[0] == "person"
    first_clinical = min(etl.LOAD_ORDER.index(t.table) for t in etl.ROUTED_TARGETS)
    assert first_clinical > etl.LOAD_ORDER.index("visit_occurrence")


def test_observation_is_in_v1_and_is_not_observation_period():
    """The two are different tables. Conflating them is how the count went wrong:
    scanning the v1 list for 'observation' hits `observation_period`."""
    assert "observation" in etl.LOAD_ORDER
    assert "observation_period" in etl.LOAD_ORDER
    assert any(t.table == "observation" for t in etl.ROUTED_TARGETS)
    assert not any(t.table == "observation_period" for t in etl.ROUTED_TARGETS)


# --- crosswalk discipline ---------------------------------------------------


def test_every_crosswalk_entry_carries_a_reason(crosswalk):
    """Condition 2 of the decision that permits this file: every entry is
    examinable one at a time. An entry with no `why` is not."""
    raw = yaml.safe_load(CROSSWALK.read_text())
    for field in ("race", "ethnicity", "visit"):
        for row in raw[field]["map"]:
            assert str(row.get("why", "")).strip(), f"{field}/{row['source_value']} has no reason"


def test_crosswalk_mints_no_concept(crosswalk):
    """Condition 1: every target is an existing concept. Ids are checked against
    the live vocabulary at load time by `assert_crosswalk_targets_exist`; here we
    pin the weaker structural half — nothing in the custom-concept range."""
    for _field, _value, concept_id in crosswalk.entries:
        # OMOP reserves 2_000_000_000+ for local/custom concepts. The lab
        # crosswalk this project rejected minted ids from 2000051001.
        assert concept_id < 2_000_000_000, f"{concept_id} is in the custom-concept range"


def test_gender_is_absent_from_the_crosswalk(crosswalk):
    """M/F resolve through the Gender vocabulary as a genuine code lookup, so a
    crosswalk entry would be substituting a curated map where a join exists —
    the exact thing the file's scope limit forbids."""
    assert not any(f == "gender" for f, _v, _c in crosswalk.entries)
    assert "vocabulary_id    = 'Gender'" in etl.person_sql(cdm_schema="cdm", source_schema="m")


def test_hispanic_values_assert_ethnicity_and_not_race(crosswalk):
    """The call this file turns on: Hispanic is an OMOP ethnicity, not a race."""
    for value in ("HISPANIC OR LATINO", "HISPANIC/LATINO - CUBAN"):
        assert crosswalk.concept_for("race", value) == 0
        assert crosswalk.concept_for("ethnicity", value) == 38003563


def test_non_hispanic_values_map_to_zero_not_to_not_hispanic(crosswalk):
    """'WHITE' asserts a race and is silent on ethnicity. Writing 38003564 would
    manufacture a negative assertion the source never made, on most of the rows."""
    for value in ("WHITE", "BLACK/AFRICAN AMERICAN", "UNKNOWN", "PORTUGUESE"):
        assert crosswalk.concept_for("ethnicity", value) == 0


def test_ed_arrival_is_a_union_that_can_only_promote(crosswalk):
    """`admission_type` is not MIMIC's only record that a patient came via the ED.

    The two signals disagree on 59 of 275 demo admissions, in both directions:
    53 typed plain Inpatient carry an ED registration before admission, and 6
    `EW EMER.` rows assert an emergency-ward admission with no ED timestamps at
    all. The rule is a union because each field is evidence OF ED involvement
    and neither absence is evidence against it — reading missing timestamps as
    "no ED" would treat absence as a negative finding, which this project has
    already rejected for lab codes and for `source_concept_id = 0`.

    Pinned as promote-only: the generated SQL must fall back to the
    `admission_type` map rather than overriding it, or those 6 rows silently
    demote to plain Inpatient.
    """
    assert crosswalk.ed_arrival_concept_id == 262
    sql = etl.visit_occurrence_sql(
        cdm_schema="cdm", source_schema="mimiciv", type_concept_id=0, ed_arrival_concept_id=262
    )
    assert "edregtime" in sql
    assert "COALESCE(v.concept_id, 0)" in sql, "the admission_type map must remain the fallback"
    assert "a.edregtime < a.admittime" in sql


def test_the_loader_refuses_a_crosswalk_with_no_ed_arrival_rule(tmp_path):
    """Dropping half a union is not a smaller rule, it is a different one —
    it would silently demote 53 demo visits from 262 to 9201."""
    bad = tmp_path / "x.yaml"
    bad.write_text(
        yaml.safe_dump(
            {
                "race": {"map": []},
                "ethnicity": {"map": []},
                "visit": {"map": []},
                "type_concepts": {},
            }
        )
    )
    with pytest.raises(etl.EtlError, match="ed_arrival is missing"):
        etl.load_crosswalk(bad)


def test_no_visit_is_typed_intensive_care(crosswalk):
    """ICU stays are visit_detail in CDM 5.4, which v1 does not load. Typing a
    visit as Intensive Care would claim a model this build does not have."""
    assert all(c != 32037 for f, _v, c in crosswalk.entries if f == "visit")
    assert "icustays" not in etl.visit_occurrence_sql(
        cdm_schema="cdm", source_schema="mimiciv", type_concept_id=0
    )


# --- generated SQL ----------------------------------------------------------


@pytest.mark.parametrize("target", etl.ROUTED_TARGETS, ids=lambda t: t.table)
def test_every_routed_insert_preserves_the_source_value_and_concept(target):
    """`*_source_value` and `*_source_concept_id` on every clinical row are what
    make the mapping falsifiable by someone who did not run the ETL."""
    sql = etl.routed_insert_sql(
        cdm_schema="cdm", source_schema="mimiciv", target=target, type_concept_id=32821
    )
    assert target.source_value_column in sql
    assert target.source_concept_column in sql
    assert f"target_domain_id = '{target.domain}'" in sql
    # Unmapped rows must not be written as concept 0 clinical rows.
    assert "target_concept_id IS NOT NULL" in sql


@pytest.mark.parametrize("target", etl.ROUTED_TARGETS, ids=lambda t: t.table)
def test_end_date_present_exactly_where_the_cdm_requires_it(target):
    """`drug_exposure` and `device_exposure` make it NOT NULL; the others do not,
    and a billing diagnosis has no known end date. Asserting one would be a
    clinical claim this project does not make."""
    needs_end = target.table in ("drug_exposure", "device_exposure")
    assert (target.end_date_column is not None) is needs_end


def test_accounting_groups_on_a_unique_row_id():
    """`prescriptions` has no unique natural key. Grouping on the columns that
    looked like one merged a pair and lost a row from the accounting."""
    for which in ("diagnosis", "prescription"):
        sql = etl.accounting_sql(cdm_schema="cdm", source_schema="mimiciv", which=which)
        assert "GROUP BY source_row_id" in sql
    assert "source_row_id" in etl.prescription_source_cte(source_schema="mimiciv")
    assert "source_row_id" in etl.diagnosis_source_cte(source_schema="mimiciv")


def test_the_diagnosis_join_to_admissions_is_left_not_inner():
    """An inner join would look identical today (0 orphans) and drop rows
    silently on a release where that stops being true. The NOT NULL on the
    target date column turns the same event into a loud failure instead."""
    sql = etl.diagnosis_source_cte(source_schema="mimiciv").lower()
    assert "left join" in sql
    assert "inner join" not in sql


# --- the figures the load actually produced ---------------------------------


def test_manifest_accounts_for_every_source_row(manifest):
    """The cardinality criterion. Not source == target — the fan-out makes that
    false for a correct load — but every source row in exactly one of three
    states, summing to the total."""
    for source, acc in manifest["accounting"].items():
        assert acc["accounts_for_every_row"] is True, source
        total = acc["mapped"] + acc["unmapped_and_named"] + acc["excluded_no_code"]
        assert total == acc["source_rows"], source


def test_manifest_records_no_silent_drops(manifest):
    """A source row carrying a mappable code that produced no CDM row is the
    inner-join-where-a-left-join-belonged failure. Never acceptable."""
    for source, acc in manifest["accounting"].items():
        assert acc["silent_drops"] == 0, source


def test_mapped_counts_reconcile_to_the_committed_coverage_figures(manifest):
    """The load and the coverage measurement must agree about how many source
    rows resolve. They are separate code paths over the same join, so agreement
    is evidence; the first run disagreed by one and the load was right to fail
    on it."""
    coverage = json.loads((REPO_ROOT / "manifests" / "mapping-coverage.json").read_text())
    by_domain = {c["domain"]: c for c in coverage["coverage"]}
    assert (
        manifest["accounting"]["diagnoses_icd"]["mapped"]
        == (by_domain["condition_occurrence"]["rows_mapped"])
    )
    assert (
        manifest["accounting"]["prescriptions"]["mapped"]
        == (by_domain["drug_exposure"]["rows_mapped"])
    )


def test_target_rows_and_domain_pairs_are_kept_apart(manifest):
    """Two different quantities that were briefly one number's two names. Target
    rows count (source row x target CONCEPT); domain pairs count (source row x
    target DOMAIN). The routing decision's 4,485 is the latter."""
    for acc in manifest["accounting"].values():
        pairs = acc["source_row_by_target_domain_pairs"]
        assert pairs == acc["mapped"] + acc["fan_out_across_domains"]
        assert (
            acc["target_rows_written"]
            == acc["source_row_by_target_domain_pairs"] + acc["fan_out_within_domain"]
        )
        assert acc["target_rows_written"] >= acc["mapped"]


def test_routed_table_counts_sum_to_the_target_rows(manifest):
    """Every target row landed in exactly one table."""
    tables = manifest["tables"]
    dx = sum(tables[t.table] for t in etl.ROUTED_TARGETS if t.domain in etl.DIAGNOSIS_DOMAINS)
    rx = sum(tables[t.table] for t in etl.ROUTED_TARGETS if t.domain in etl.PRESCRIPTION_DOMAINS)
    assert dx == manifest["accounting"]["diagnoses_icd"]["target_rows_written"]
    assert rx == manifest["accounting"]["prescriptions"]["target_rows_written"]


def test_negative_duration_rows_are_pinned_not_merely_described(manifest):
    """163 drug rows end before they start, and that count must not drift.

    Classified an accepted divergence rather than a defect: MIMIC's stoptime
    precedes its starttime for 753 prescriptions and the ETL carries them
    faithfully. Clamping to GREATEST(start, stop) would fabricate a specific
    zero-duration claim with no evidentiary basis — worse than a visibly wrong
    real value, and the same reasoning that left death dates unclamped.

    Pinned because this differs from the death-date case in one way that
    matters: a negative duration is **structurally invalid** downstream, not
    merely surprising. A consumer computing `end - start` gets a negative
    number. So prose alone is not enough — an exact count, asserted, is what
    stops it drifting the way unpinned counts did earlier the same day.

    The number reconciles to source exactly, which is why it can be pinned at
    all: 753 = 81 no-NDC + 507 intra-day + 2 unmapped + 163 loaded.
    """
    assert manifest["known_negative_duration_rows"] == 163
    why = manifest["why_negative_durations_are_not_clamped"]
    assert "not clamp" in why.lower() or "does NOT clamp" in why
    assert "753" in why and "163" in why, "the reconciliation must travel with the count"


def test_manifest_carries_the_scale_guard(manifest):
    """100 patients cannot evidence scale. This guard is live and unchanged."""
    assert manifest["scale_evidence"] == "none"


def test_the_retired_hosp_only_guard_states_a_reason_and_a_reopen_condition(manifest):
    """A retirement with no reason is a silent deletion.

    Mirrors tests/test_dqd_results.py::test_retirable_classes_state_a_retirement
    _condition, which guards the inverse case — *"a temporary excuse with no
    expiry is a permanent one wearing a disguise"*. The same argument runs
    backwards here: a guard removed without a recorded reason and a recorded way
    back is indistinguishable from one that was quietly dropped because it was
    inconvenient.

    Retired 2026-08-06. `visit_occurrence` and `observation_period` derive from
    `admissions` alone and never read `icustays`, so the untested branch the
    guard promised to defend does not exist in v1 — writing the fixture would
    have produced a test that passes without exercising anything.
    """
    assert manifest["hosp_only_admissions"] == "retired-v1"

    reason = manifest["hosp_only_admissions_retirement"]
    assert "icustays" in reason, "the retirement must name what would reopen it"
    assert "Reopen if" in reason, "a retirement with no way back is a deletion"
    assert "2026-08-06" in reason, "the retirement must carry its date"


def test_measurement_being_populated_is_labelled_as_not_lab_coverage(manifest):
    """The single most over-readable fact in this build."""
    assert manifest["tables"]["measurement"] > 0
    note = manifest["measurement_is_not_lab_coverage"].lower()
    assert "labevents" in note and "no lab code" in note


# --- the self-tests: prove the structural guards bite -----------------------


def test_crosswalk_loader_rejects_an_entry_with_no_reason(tmp_path):
    bad = tmp_path / "x.yaml"
    bad.write_text(
        yaml.safe_dump(
            {
                "race": {"map": [{"source_value": "WHITE", "concept_id": 8527, "why": ""}]},
                "ethnicity": {"map": []},
                "visit": {"map": []},
                "type_concepts": {},
            }
        )
    )
    with pytest.raises(etl.EtlError, match="carries no 'why'"):
        etl.load_crosswalk(bad)


def test_crosswalk_loader_rejects_a_duplicate_source_value(tmp_path):
    bad = tmp_path / "x.yaml"
    bad.write_text(
        yaml.safe_dump(
            {
                "race": {
                    "map": [
                        {"source_value": "WHITE", "concept_id": 8527, "why": "a"},
                        {"source_value": "WHITE", "concept_id": 0, "why": "b"},
                    ]
                },
                "ethnicity": {"map": []},
                "visit": {"map": []},
                "type_concepts": {},
            }
        )
    )
    with pytest.raises(etl.EtlError, match="duplicate source_value"):
        etl.load_crosswalk(bad)
