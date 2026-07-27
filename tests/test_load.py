"""Tests for the loader's independent row count.

The manifest's whole value rests on this count being arrived at differently
from the one Postgres reports. The embedded-newline case is why it parses CSV
rather than counting lines: several MIMIC free-text columns carry newlines, so
a line count would be wrong on exactly the tables where a silent miscount
matters most.
"""

from __future__ import annotations

import pytest

from mimic_omop.ingest.load import compare_manifest, count_source_rows
from tests import synthetic


def _manifest(tables):
    return {"tables": tables}


BASE = _manifest(
    {
        "hosp.admissions": {"rows": 3, "sha256": "aa"},
        "icu.icustays": {"rows": 2, "sha256": "bb"},
    }
)


def test_counts_data_rows_not_the_header(tmp_path):
    root = synthetic.write_dataset(tmp_path / "data")
    assert count_source_rows(root / "hosp" / "admissions.csv.gz") == 3
    assert count_source_rows(root / "icu" / "icustays.csv.gz") == 2


def test_a_newline_inside_a_quoted_field_is_one_row(tmp_path):
    """A line count would report 3 here. The parse must report 2."""
    path = tmp_path / "notes.csv.gz"
    synthetic.write_table(
        path,
        ["subject_id", "text"],
        [["1", "SYNTHETIC line one\nSYNTHETIC line two"], ["2", "SYNTHETIC"]],
    )

    assert count_source_rows(path) == 2


def test_empty_table_counts_zero(tmp_path):
    path = tmp_path / "empty.csv.gz"
    synthetic.write_table(path, ["subject_id"], [])
    assert count_source_rows(path) == 0


def test_reload_of_the_same_data_shows_no_drift():
    """The control: the assertion must be silent when nothing changed."""
    assert compare_manifest(BASE, BASE) == []


def test_a_dropped_row_is_named_with_both_counts():
    current = _manifest(
        {
            "hosp.admissions": {"rows": 2, "sha256": "aa"},
            "icu.icustays": {"rows": 2, "sha256": "bb"},
        }
    )

    drift = compare_manifest(BASE, current)

    assert len(drift) == 1
    assert drift[0].startswith("ROW COUNT")
    assert "hosp.admissions" in drift[0]
    assert "manifest 3" in drift[0] and "loaded 2" in drift[0]


def test_an_edited_source_file_is_caught_even_at_the_same_row_count():
    """Why checksums are compared too — a row count alone would pass this."""
    current = _manifest(
        {
            "hosp.admissions": {"rows": 3, "sha256": "CHANGED"},
            "icu.icustays": {"rows": 2, "sha256": "bb"},
        }
    )

    drift = compare_manifest(BASE, current)

    assert len(drift) == 1
    assert drift[0].startswith("CHECKSUM")
    assert "hosp.admissions" in drift[0]


@pytest.mark.parametrize(
    ("current_tables", "label", "named"),
    [
        ({"hosp.admissions": {"rows": 3, "sha256": "aa"}}, "TABLE GONE", "icu.icustays"),
        (
            {**BASE["tables"], "hosp.surprise": {"rows": 1, "sha256": "cc"}},
            "TABLE NEW",
            "hosp.surprise",
        ),
    ],
)
def test_table_set_changes_are_named(current_tables, label, named):
    drift = compare_manifest(BASE, _manifest(current_tables))

    assert len(drift) == 1
    assert drift[0].startswith(label)
    assert named in drift[0]
