"""Reconcile the committed DQD result JSON against docs/dqd-failures.md.

The acceptance criterion is that every DQD failure is **named individually**,
never rolled into a pass rate. That is the kind of claim which holds on the day
it is written and decays quietly afterwards: a later run adds a failure nobody
documents, or a failure is fixed and its entry lingers, describing something
that no longer happens.

So it is checked, and checked **in both directions**. A failure missing from the
doc is an undocumented residual. A doc entry with no corresponding failure is a
stale one, and stale documentation is worse than none because it reads as
current.

Note what this module never does: it does not read a pass rate, a percentage,
or a summary count as evidence of anything. The criterion cannot be satisfied by
summarising, because nothing here looks at a summary.
"""

from __future__ import annotations

import json
import re

import pytest
import yaml

from mimic_omop.config import REPO_ROOT
from mimic_omop.config import load as load_config

CFG = load_config()

RESULTS = REPO_ROOT / "manifests" / f"dqd-cdm-{CFG.cdm.ddl_source_tag}-empty.json"
ENVIRONMENT = REPO_ROOT / "manifests" / "dqd-environment-empty.json"
FAILURES_DOC = REPO_ROOT / "docs" / "dqd-failures.md"
EXPECTATIONS = REPO_ROOT / "config" / "dqd-expectations.yaml"

#: A failure must fall into exactly one of these. `vocabulary-not-loaded` is
#: deliberately distinct from `sample artefact`: it is caused by the vocabulary
#: being absent, not by the demo being a sample, and would fail identically on
#: full MIMIC-IV. See docs/dqd-failures.md for why the distinction is not
#: bookkeeping.
CLASSES = {
    "defect",
    "sample artefact",
    "vocabulary-not-loaded",
    # Added 2026-08-06, BEFORE the populated run, so it is a prediction rather
    # than a label found convenient after seeing the output. MIMIC shifts every
    # patient's dates into a synthetic future window, so DQD's absolute
    # "no later than tomorrow" ceiling fails on all 31 v1 date fields. Not a
    # sample artefact — more data makes it worse, not better — and not a defect,
    # since no ETL code is at fault.
    "de-identification artefact",
    "accepted divergence",
}

#: Classes that describe a temporary state must say what ends it. An entry with
#: no way to be retired accumulates forever and stops being read.
MUST_RETIRE = {"sample artefact", "vocabulary-not-loaded"}

#: Entry heading in the doc: `### \`<checkId>\``
_ENTRY = re.compile(r"^#{2,3}\s+\d*\.?\s*`([a-z0-9_]+)`\s*$", re.MULTILINE)
_CLASS = re.compile(r"^\*\*Class:\s*(.+?)\*\*\s*$", re.MULTILINE)


def _check_results() -> list[dict[str, object]]:
    if not RESULTS.exists():
        pytest.skip(f"no committed DQD result at {RESULTS.relative_to(REPO_ROOT)}")
    payload = json.loads(RESULTS.read_text())
    results = payload["CheckResults"]
    assert isinstance(results, list)
    return results


def _reported_failures() -> set[str]:
    """Check ids DQD reported as failed or errored.

    An errored check is not a passed check — DQD keeps ``isError`` separate from
    ``failed``, and both demand an explanation.
    """
    return {
        str(check["checkId"])
        for check in _check_results()
        if check.get("failed") == 1 or check.get("isError") == 1
    }


def _parse_entries(text: str) -> dict[str, str]:
    """Check id -> class, from failures-doc markdown."""
    entries: dict[str, str] = {}
    positions = [(m.group(1), m.start()) for m in _ENTRY.finditer(text)]
    for index, (check_id, start) in enumerate(positions):
        end = positions[index + 1][1] if index + 1 < len(positions) else len(text)
        found = _CLASS.search(text[start:end])
        entries[check_id] = found.group(1).strip() if found else ""
    return entries


def _documented() -> dict[str, str]:
    if not FAILURES_DOC.exists():
        pytest.skip("docs/dqd-failures.md not written yet")
    return _parse_entries(FAILURES_DOC.read_text())


def test_every_reported_failure_is_named_individually():
    """JSON -> doc. An undocumented residual is not evidence."""
    missing = sorted(_reported_failures() - set(_documented()))
    assert missing == [], (
        "DQD reported failures that docs/dqd-failures.md does not name:\n  "
        + "\n  ".join(missing)
        + "\n\nEvery failure is named individually, never rolled into a rate."
    )


def test_no_documented_failure_has_gone_stale():
    """doc -> JSON. The other direction, and the one that rots silently."""
    stale = sorted(set(_documented()) - _reported_failures())
    assert stale == [], (
        "docs/dqd-failures.md names failures that the committed result JSON "
        "does not report:\n  " + "\n  ".join(stale) + "\n\nIf these were fixed, "
        "remove the entries. A doc describing failures that no longer happen "
        "reads as current and is not."
    )


def test_every_entry_carries_a_recognised_class():
    unrecognised = {
        check_id: klass for check_id, klass in _documented().items() if klass not in CLASSES
    }
    assert unrecognised == {}, (
        f"entries must be classified as one of {sorted(CLASSES)}: {unrecognised}"
    )


def test_retirable_classes_state_a_retirement_condition():
    """A temporary excuse with no expiry is a permanent one wearing a disguise."""
    text = FAILURES_DOC.read_text()
    positions = [(m.group(1), m.start()) for m in _ENTRY.finditer(text)]

    for index, (check_id, start) in enumerate(positions):
        end = positions[index + 1][1] if index + 1 < len(positions) else len(text)
        body = text[start:end]
        if _documented()[check_id] in MUST_RETIRE:
            assert re.search(r"retire[ds]?\s+when|retirement condition", body, re.IGNORECASE), (
                f"{check_id} is classified as a temporary condition but states "
                "no retirement condition"
            )


def test_sample_artefacts_are_pre_registered():
    """Classifying after seeing the run is rationalisation, not classification.

    Only ``sample artefact`` requires pre-registration. ``vocabulary-not-loaded``
    deliberately does not appear in the expectations file — that file is the
    pre-registration of what the *100-patient sample* distorts, and a
    vocabulary failure has nothing to do with patient count.
    """
    expectations = yaml.safe_load(EXPECTATIONS.read_text())
    registered = {
        entry.get("check_id") or entry.get("check_name")
        for entry in (expectations.get("sample_artefacts") or [])
    }

    unregistered = sorted(
        check_id
        for check_id, klass in _documented().items()
        if klass == "sample artefact" and check_id not in registered
    )
    assert unregistered == [], (
        "classified as sample artefacts but never pre-registered in "
        f"config/dqd-expectations.yaml:\n  {unregistered}\n\n"
        "Adding an entry after seeing the run is permitted, but it must be a "
        "separate commit that says so."
    )


def test_environment_manifest_agrees_with_the_result_json():
    """The summary manifest must not drift from the artefact it summarises."""
    if not ENVIRONMENT.exists():
        pytest.skip("no environment manifest")

    env = json.loads(ENVIRONMENT.read_text())
    results = _check_results()
    counts = env["counts"]

    assert counts["checks_executed"] == len(results)
    assert counts["not_applicable"] == sum(1 for c in results if c.get("notApplicable") == 1)
    assert counts["failed"] == sum(1 for c in results if c.get("failed") == 1)
    assert counts["errored"] == sum(1 for c in results if c.get("isError") == 1)


def test_the_misleading_headline_is_recorded_as_such():
    """DQD's own percentPassed counts Not Applicable as passed.

    On an empty CDM that produces a figure near 100% which measures nothing. It
    is committed deliberately — so it is identifiable — and must travel with the
    warning attached to it, not merely with a caveat somewhere else.
    """
    if not ENVIRONMENT.exists():
        pytest.skip("no environment manifest")

    env = json.loads(ENVIRONMENT.read_text())
    assert "dqd_reported_percent_passed" in env
    assert "do_not_quote" in env, (
        "the reported pass rate must carry its own warning, so it cannot be "
        "lifted out of the manifest without it"
    )


def test_the_parser_finds_what_is_actually_in_the_doc():
    """A reconciliation that parses nothing passes vacuously in both directions."""
    documented = _documented()
    assert documented, "parsed no entries from docs/dqd-failures.md"
    assert set(documented) == _reported_failures()
    assert all(klass in CLASSES for klass in documented.values())


SYNTHETIC_DOC = """\
# heading

## 1. `field_isrequired_person_year_of_birth`

**Class: defect**

Body.

## 2. `field_isforeignkey_visit_occurrence_person_id`

**Class: vocabulary-not-loaded**

Retired when something happens.
"""


def test_the_parser_bites_on_a_known_document():
    """Prove the pattern matches real entries and reads their classes."""
    parsed = _parse_entries(SYNTHETIC_DOC)
    assert parsed == {
        "field_isrequired_person_year_of_birth": "defect",
        "field_isforeignkey_visit_occurrence_person_id": "vocabulary-not-loaded",
    }


def test_both_directions_of_the_reconciliation_would_fail():
    """A guard that cannot fail is not a guard — so fail it, deliberately.

    The real documents agree, which means the passing tests above cannot
    distinguish "reconciles" from "compares two empty sets". These assertions
    run the same set logic against a deliberate mismatch in each direction.
    """
    documented = set(_parse_entries(SYNTHETIC_DOC))
    reported = {"field_isrequired_person_year_of_birth", "field_cdmdatatype_death_death_date"}

    undocumented = sorted(reported - documented)
    assert undocumented == ["field_cdmdatatype_death_death_date"], (
        "JSON -> doc direction failed to notice an undocumented failure"
    )

    stale = sorted(documented - reported)
    assert stale == ["field_isforeignkey_visit_occurrence_person_id"], (
        "doc -> JSON direction failed to notice a stale entry"
    )
