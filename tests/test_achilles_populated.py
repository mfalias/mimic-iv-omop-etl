"""Structural guards on `manifests/achilles-populated.json`.

The run itself is the evidence; these pin the properties that make its output
readable and keep it on the right side of the licensing boundary.

Two failures are being guarded against, and neither breaks a query:

1. **A per-concept value leaks into the committed manifest.** Achilles' results
   are frequency counts over real demo records, which the 2026-07-30 decision
   withholds. The manifest must carry counts OF analyses, never a value FROM
   one, and that distinction is one careless field away from being lost.
2. **The classification degrades to a label nobody reads.** If the three classes
   or the date-shift warning quietly disappear, the manifest still parses and
   still says `outcome: completed` — while a 91-year synthetic calendar trend
   becomes quotable.
"""

from __future__ import annotations

import json

import pytest

from mimic_omop.config import REPO_ROOT

POPULATED = REPO_ROOT / "manifests" / "achilles-populated.json"
SMOKE = REPO_ROOT / "manifests" / "achilles-smoke.json"

CLASSES = {"interpretable", "date-shifted-uninterpretable", "out-of-v1-scope"}


@pytest.fixture(scope="module")
def manifest() -> dict:
    return json.loads(POPULATED.read_text())


def test_both_runs_are_kept_and_describe_different_cdm_states():
    """The empty run is dated evidence closing a Now #2 criterion. A populated
    run must never overwrite it — the manifest target follows the CDM state for
    exactly this reason."""
    assert POPULATED.exists() and SMOKE.exists()
    assert json.loads(SMOKE.read_text())["cdm_state"] == "empty"
    assert json.loads(POPULATED.read_text())["cdm_state"] == "populated"


def test_achilles_completed_over_populated_data(manifest):
    """The substantive criterion. The empty run stopped at analysis 2004 on a
    division by a zero patient count; with 100 persons it is defined."""
    assert manifest["outcome"] == "completed"
    assert manifest["schema_errors"] == 0
    assert manifest["cdm_structure_accepted"] is True
    assert manifest["analyses_completed"] == manifest["analyses_started"]
    assert manifest["achilles_evidence"] == "populated"


def test_the_manifest_carries_no_per_concept_value(manifest):
    """The licensing boundary, asserted rather than trusted.

    Every integer in this file must be a count of analyses, tables or rows —
    never a frequency drawn from `achilles_results`. Checked structurally: the
    only numeric leaves live under keys that name what they count.
    """
    allowed_numeric = {
        "analyses_started",
        "analyses_completed",
        "schema_errors",
        "failed_analysis_id",
        "in_catalogue",
        "executed",
        "not_executed_non_default",
        "analyses_producing_rows",
        "achilles",
        "loader",
    }

    def walk(node, key=None):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, k)
        elif isinstance(node, list):
            for v in node:
                walk(v, key)
        elif isinstance(node, bool) or node is None:
            return
        elif isinstance(node, (int, float)):
            assert key in allowed_numeric, (
                f"numeric value under unexpected key {key!r} — the manifest carries counts "
                "OF analyses, never a value FROM one (2026-07-30 licensing decision)"
            )

    walk(manifest)
    assert manifest["results_committed"] is False
    assert "never committed" in manifest["why_results_are_not_committed"].lower() or (
        "uncommitted" in manifest["why_results_are_not_committed"].lower()
    )


def test_every_analysis_is_classified_into_one_of_three_classes(manifest):
    assert set(manifest["analysis_classification"]) == CLASSES
    for name, counts in manifest["analysis_classification"].items():
        assert counts["in_catalogue"] > 0, name
        assert counts["analyses_producing_rows"] <= counts["in_catalogue"], name
        assert counts["executed"] + counts["not_executed_non_default"] == counts["in_catalogue"], (
            f"{name}: executed + never-run must account for the whole catalogue slice"
        )


def test_the_two_denominators_reconcile(manifest):
    """294 is the catalogue; 194 is what executed. They must add up.

    The first version of this manifest reported a classification totalling 294
    beside an execution count of 194 and said nothing about the gap — two
    denominators presented as if they were one. Achilles runs its DEFAULT set
    when no analysis-id filter is passed, and `is_default` splits the catalogue
    194/100.

    Asserted arithmetically rather than documented, so the two cannot drift
    apart again: the per-class executed counts must sum to the run's own
    completed count.
    """
    classes = manifest["analysis_classification"].values()
    assert sum(c["executed"] for c in classes) == manifest["analyses_completed"]
    assert sum(c["executed"] for c in classes) == manifest["analyses_started"]
    # And the gap is fully accounted for as never-run, not as failure.
    assert sum(c["not_executed_non_default"] for c in classes) > 0
    assert manifest["schema_errors"] == 0
    assert manifest["outcome"] == "completed"


def test_the_denominator_difference_is_explained_in_the_manifest(manifest):
    """A reader must be able to reconcile 294 and 194 from the artifact alone."""
    note = manifest["what_the_counts_count"]
    assert "TWO DENOMINATORS" in note
    assert "is_default" in note
    assert "achilles_results_dist" in note


def test_the_date_shift_warning_survives(manifest):
    """The one class that could actively mislead. An empty result is obviously
    empty; a date-shifted trend looks like a finding, so the manifest has to say
    why it is not."""
    note = manifest["what_the_classes_mean"]
    assert "NOT quotable" in note
    assert "de-identification" in note
    assert manifest["analysis_classification"]["date-shifted-uninterpretable"]["executed"] > 0


def test_scope_is_not_a_hardcoded_roster(manifest):
    """Derived from actual row counts, so it follows v1 rather than rotting.
    v1 has already widened twice; a fixed list would have been wrong both times."""
    assert "derived" in manifest["what_the_classes_mean"].lower()


def test_the_cross_check_against_the_loader_agrees(manifest):
    """Three independent code paths over one model — the loader, the SQL suites
    and Achilles. Agreement is the evidence; two paths disagreeing by one row is
    what surfaced the accounting defect on 2026-08-06."""
    checks = manifest["cross_check_vs_load_manifest"]
    assert checks, "no cross-check recorded"
    disagreements = [c for c in checks if not c["agrees"]]
    assert not disagreements, f"Achilles disagrees with the loader: {disagreements}"


def test_no_scale_claim_is_made(manifest):
    assert manifest["scale_evidence"] == "none"
