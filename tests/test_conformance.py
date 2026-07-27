"""Tests for the conformance gate.

The load-bearing test in this module is
``test_gate_names_the_column_dropped_from_a_mutated_copy``. A gate is only
worth having if it fires, and "it fires" is not the criterion — **it names what
broke** is, because the message is the entire interface for whoever hits it.
So the test mutates a copy in one specific way and asserts on the exact
column named, with the pristine original checked in the same test as the
control. Without that control a gate that failed for any reason at all would
look like it was working.

Every fixture is synthetic; see ``tests/synthetic.py``.
"""

from __future__ import annotations

import shutil

import pytest
import yaml

from mimic_omop.ingest.conformance import (
    ConformanceError,
    SpecNotGenerated,
    check,
    gate,
    load_spec,
    read_header,
)
from tests import synthetic


@pytest.fixture
def dataset(tmp_path):
    """A conforming synthetic dataset and the spec it satisfies."""
    root = synthetic.write_dataset(tmp_path / "data")
    spec = load_spec(synthetic.write_spec(tmp_path / "spec.yaml"))
    return spec, root


def test_conforming_dataset_produces_no_failures(dataset):
    spec, root = dataset
    assert check(spec, root) == []


def test_gate_names_the_column_dropped_from_a_mutated_copy(dataset, tmp_path):
    """Drop one column from a copy; the gate must name that column and no other.

    This is the proof that the gate is load-bearing rather than decorative.
    """
    spec, pristine = dataset
    mutated = tmp_path / "mutated"
    shutil.copytree(pristine, mutated)
    synthetic.drop_column(mutated / "hosp" / "admissions.csv.gz", "race")

    # Control: the unmutated original still passes, so any failure below is
    # attributable to the mutation and nothing else.
    assert check(spec, pristine) == []

    failures = check(spec, mutated)

    assert len(failures) == 1, failures
    assert failures[0].split() == ["MISSING", "COLUMN", "hosp.admissions.race"]
    assert "race" not in read_header(mutated / "hosp" / "admissions.csv.gz")


def test_gate_raises_naming_the_dropped_column(dataset, tmp_path):
    """The exception carries the same detail as the report — callers see it too."""
    spec, pristine = dataset
    mutated = tmp_path / "mutated"
    shutil.copytree(pristine, mutated)
    synthetic.drop_column(mutated / "hosp" / "admissions.csv.gz", "race")

    with pytest.raises(ConformanceError, match=r"MISSING COLUMN\s+hosp\.admissions\.race"):
        gate(spec, mutated)

    gate(spec, pristine)  # control: does not raise


def test_gate_names_an_extra_column(dataset):
    spec, root = dataset
    path = root / "hosp" / "patients.csv.gz"
    header, rows = synthetic.read_table(path)
    synthetic.write_table(path, [*header, "gender"], [[*row, "SYNTHETIC"] for row in rows])

    failures = check(spec, root)

    assert [f.split() for f in failures] == [["EXTRA", "COLUMN", "hosp.patients.gender"]]


def test_gate_names_a_missing_table(dataset):
    spec, root = dataset
    (root / "icu" / "icustays.csv.gz").unlink()

    failures = check(spec, root)

    assert [f.split() for f in failures] == [["MISSING", "TABLE", "icu.icustays"]]


def test_gate_names_a_table_the_spec_never_heard_of(dataset):
    """Discovery walks the directory, so an unexpected table is found too."""
    spec, root = dataset
    synthetic.write_table(root / "hosp" / "surprise.csv.gz", ["subject_id"], [["1"]])

    failures = check(spec, root)

    assert [f.split() for f in failures] == [["EXTRA", "TABLE", "hosp.surprise"]]


def test_gate_reports_reordered_columns_once_sets_agree(dataset):
    """A reorder is a real schema change; it must not pass as equivalent."""
    spec, root = dataset
    path = root / "hosp" / "patients.csv.gz"
    header, rows = synthetic.read_table(path)
    synthetic.write_table(path, header[::-1], [row[::-1] for row in rows])

    failures = check(spec, root)

    assert len(failures) == 1
    assert failures[0].startswith("COLUMN ORDER")
    assert "hosp.patients" in failures[0]


def test_missing_data_root_is_a_failure_not_a_crash(dataset, tmp_path):
    spec, _ = dataset
    failures = check(spec, tmp_path / "nowhere")
    assert len(failures) == 1
    assert failures[0].startswith("MISSING ROOT")


def _write_yaml(path, document):
    path.write_text(yaml.safe_dump(document, sort_keys=False))
    return path


def test_stub_spec_is_refused(tmp_path):
    """The v3.1 case: table set documented as unchanged, columns not verified."""
    path = _write_yaml(
        tmp_path / "mimic-stub.yaml",
        {"version": "9.9", "populated": False, "modules": {"hosp": None}},
    )

    with pytest.raises(SpecNotGenerated, match="stub"):
        load_spec(path)


def test_spec_with_null_columns_is_refused(tmp_path):
    """Marked populated but never filled in — still checks nothing."""
    path = _write_yaml(
        tmp_path / "mimic-empty.yaml",
        {
            "version": "9.9",
            "populated": True,
            "modules": {"hosp": {"admissions": {"columns": None}}},
        },
    )

    with pytest.raises(SpecNotGenerated, match="no columns"):
        load_spec(path)


def test_committed_stub_for_the_unexercised_version_is_refused():
    """The real committed stub, not a synthetic one — the loader must refuse it."""
    from mimic_omop.config import REPO_ROOT

    stub = REPO_ROOT / "config" / "schema" / "mimic-3.1.yaml"
    with pytest.raises(SpecNotGenerated):
        load_spec(stub)
