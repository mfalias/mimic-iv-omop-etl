"""Synthetic dataset and spec builders for the ingest tests.

**Every value here is invented.** No row, identifier, timestamp or free-text
value is copied or derived from the MIMIC-IV demo — the ODbL's share-alike
provision binds derivative databases, and a test fixture built from real rows
is one. Reasoning in ``docs/licensing.md``.

Being synthetic is also what makes these tests honest about their limits: they
prove the gate does what it is written to do, never that the real dataset has
any particular shape. Only a generated spec can evidence that.
"""

from __future__ import annotations

import csv
import gzip
from pathlib import Path

import yaml

# Deliberately small and obviously fake. Subject ids are 1,2,3; the free-text
# column says SYNTHETIC; the timestamps are round numbers no real record has.
DATASET: dict[str, dict[str, tuple[list[str], list[list[str]]]]] = {
    "hosp": {
        "admissions": (
            ["subject_id", "hadm_id", "admittime", "deathtime", "race"],
            [
                ["1", "1001", "2100-01-01 00:00:00", "", "SYNTHETIC"],
                ["2", "1002", "2100-01-02 00:00:00", "", "SYNTHETIC"],
                ["3", "1003", "2100-01-03 00:00:00", "2100-01-04 00:00:00", "SYNTHETIC"],
            ],
        ),
        "patients": (
            ["subject_id", "anchor_age"],
            [["1", "40"], ["2", "50"], ["3", "60"]],
        ),
    },
    "icu": {
        "icustays": (
            ["subject_id", "stay_id", "los"],
            [["1", "2001", "1.5"], ["2", "2002", "2.5"]],
        ),
    },
}

# What the generator would have inferred for DATASET, written out by hand here
# because these tests check the gate, not the inference. The inference has its
# own tests and its real output is the committed spec.
TYPES: dict[str, tuple[str, bool]] = {
    "subject_id": ("BIGINT", False),
    "hadm_id": ("BIGINT", False),
    "admittime": ("TIMESTAMP", False),
    "deathtime": ("TIMESTAMP", True),
    "race": ("TEXT", False),
    "anchor_age": ("BIGINT", False),
    "stay_id": ("BIGINT", False),
    "los": ("DOUBLE PRECISION", False),
}

VERSION = "0.0-synthetic"


Dataset = dict[str, dict[str, tuple[list[str], list[list[str]]]]]


def write_dataset(root: Path, dataset: Dataset | None = None) -> Path:
    """Write DATASET as ``.csv.gz`` files under ``root``, mirroring the real layout."""
    data = DATASET if dataset is None else dataset
    for module, tables in data.items():
        module_dir = root / module
        module_dir.mkdir(parents=True, exist_ok=True)
        for name, (header, rows) in tables.items():
            with gzip.open(module_dir / f"{name}.csv.gz", "wt", newline="") as fh:
                writer = csv.writer(fh)
                writer.writerow(header)
                writer.writerows(rows)
    return root


def write_spec(path: Path, dataset: Dataset | None = None) -> Path:
    """Write the spec that DATASET conforms to."""
    data = DATASET if dataset is None else dataset
    modules = {
        module: {
            name: {
                "columns": {
                    column: {"type": TYPES[column][0], "nullable": TYPES[column][1]}
                    for column in header
                }
            }
            for name, (header, _rows) in tables.items()
        }
        for module, tables in data.items()
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump({"version": VERSION, "populated": True, "modules": modules}, sort_keys=False)
    )
    return path


def read_table(path: Path) -> tuple[list[str], list[list[str]]]:
    with gzip.open(path, "rt", newline="") as fh:
        rows = list(csv.reader(fh))
    return rows[0], rows[1:]


def write_table(path: Path, header: list[str], rows: list[list[str]]) -> None:
    with gzip.open(path, "wt", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(rows)


def drop_column(path: Path, column: str) -> None:
    """Remove a column from a ``.csv.gz`` in place — header and every row."""
    header, rows = read_table(path)
    index = header.index(column)
    write_table(
        path,
        [c for i, c in enumerate(header) if i != index],
        [[v for i, v in enumerate(row) if i != index] for row in rows],
    )
