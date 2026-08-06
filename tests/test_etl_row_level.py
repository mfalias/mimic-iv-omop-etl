"""Structural guards on `sql/checks/etl_row_level.sql`.

The suite itself runs against a live database and is the real evidence. These
tests pin the properties that make its output *readable* — the ones that would
degrade silently, without any query failing, and turn a green run into a claim
it does not support.

The failure this file exists to prevent: someone removes the vacuity reporting,
or lets a pre-registered exception lose its exact count, and the suite goes on
exiting 0 while meaning much less than it did. No query breaks. Nothing looks
wrong. That is exactly the class the project has been bitten by three times
(the README that failed by absence, the orphan suite that could not fail, the
accounting keyed on a non-unique column).
"""

from __future__ import annotations

import re

from mimic_omop.config import REPO_ROOT

SUITE = REPO_ROOT / "sql" / "checks" / "etl_row_level.sql"
BODY = SUITE.read_text()

# The three verdicts the suite may assign. A fourth appearing without this list
# changing is a vocabulary drift the summary would render as an unexplained row.
VERDICTS = ("REAL", "VACUOUS-BY-CONSTRUCTION", "VACUOUS-BY-CONSTRAINT")


def test_the_suite_exists_and_is_runnable_standalone():
    """`psql -f` must be enough. The criterion's evidence is SQL a stranger runs
    against their own build, so a dependency on the Python package would put the
    check behind a venv the stranger has no reason to create."""
    assert SUITE.exists()
    assert "\\set ON_ERROR_STOP on" in BODY
    assert "current_setting('mimic_omop.cdm_schema'" in BODY


def test_every_verdict_used_is_one_of_the_three():
    used = set(re.findall(r"'(REAL|VACUOUS-[A-Z-]+)'", BODY))
    assert used <= set(VERDICTS), f"unknown verdict(s): {used - set(VERDICTS)}"
    for v in VERDICTS:
        assert v in BODY, f"verdict {v} is no longer assigned anywhere"


def test_vacuity_is_reported_not_merely_computed():
    """A vacuous check returning zero must not read as evidence.

    The summary has to surface the count, and the findings table has to carry the
    verdict — computing it and then not printing it would be worse than not
    computing it, because the file would look like it handled the problem.
    """
    assert "incapable of failing" in BODY
    assert "capable_of_failing" in BODY
    assert "vacuous" in BODY.lower()


def test_containment_vacuity_is_derived_from_the_data_not_hardcoded():
    """The point of deriving it: when a future release gives these tables a real
    date, the verdict flips on its own. A hardcoded list of 'the vacuous four'
    would still say four after the fact changed."""
    assert "visit_start_date" in BODY
    # the probe: rows whose clinical date is NOT simply the visit start
    assert re.search(r"count\(\*\)\s*FILTER\s*\(WHERE\s*x\.%I\s*<>\s*v\.visit_start_date\)", BODY)
    # and no table is named as permanently vacuous
    assert "condition_occurrence' AS vacuous" not in BODY


def test_every_pre_registered_exception_carries_a_count_and_a_reason():
    """An exception without an exact count is a waiver. An exception without a
    reason is an unexplained residual — the thing the criterion calls a defect."""
    rows = re.findall(r"\('(\w+)',\s*'([\w_]+)',\s*(\d+),\s*'([a-z-]+)',", BODY, flags=re.MULTILINE)
    assert len(rows) >= 4, f"expected the four pre-registered exceptions, found {len(rows)}"
    for check_name, subject, count, cls in rows:
        assert int(count) > 0, f"{check_name}/{subject} pre-registers a zero exception"
        assert cls == "source-data-property", (
            f"{check_name}/{subject} is classed {cls!r}; sample-artefact would predict "
            "the full-data run fixes it, which is false for these"
        )


def test_exceptions_fail_on_drift_in_either_direction():
    """`observed <> expected`, never `>`. A count that drops must fail too, or a
    pre-registration silently becomes a permanent allowance the day someone
    fixes the underlying problem."""
    assert "f.observed <> COALESCE(e.expected, 0)" in BODY
    assert "f.observed > COALESCE(e.expected, 0)" not in BODY


def test_the_suite_can_exit_non_zero():
    """The orphan suite shipped without this and spent its whole life unable to
    fail. Pinned so this one cannot repeat it."""
    assert "RAISE EXCEPTION" in BODY
    assert "ETL ROW-LEVEL FAILURES" in BODY


def test_untested_guards_are_labelled_rather_than_implied():
    """The file argues that an unexercised check is not evidence, so it owes the
    same account of its own guards. Two of the three have no reachable path and
    say so."""
    assert "DEFENSIVE, NEVER OBSERVED TO FIRE" in BODY
    assert "PROVEN" in BODY


def test_the_omitted_clauses_are_named_in_the_output_not_just_the_comments():
    """Cardinality and no-silent-drops are enforced by the loader, not here. A
    reader of the suite's OUTPUT has to learn that, or a green run reads as the
    whole criterion rather than four of its clauses."""
    assert "SCOPE: two clauses of this criterion are NOT checked here" in BODY
    assert "manifests/cdm-load.json" in BODY


def test_the_suite_reimplements_no_mapping_join():
    """Covered from the other side by tests/test_mapping_discipline.py; asserted
    here too because this is the file most likely to grow one.

    Uses that module's `executable_sql` rather than a local copy, so the two
    cannot drift on what counts as executable — the suite's own SCOPE notice
    says "Maps to" in prose, and a second, subtly different stripper would either
    flag that or miss a real join.
    """
    from tests.test_mapping_discipline import executable_sql

    executable = executable_sql(BODY)
    assert "concept_relationship" not in executable
    assert "maps to" not in executable
