"""cdm_source is assembled from config, and its column list is not trusted.

The interesting test here is the first one: ``source.COLUMNS`` is a hand-written
tuple, and a hand-written column list against a generated DDL is exactly the
kind of transcription this repo does not accept elsewhere. So it is checked
against the vendored DDL — if the pinned tag ever changes cdm_source's shape,
this fails rather than producing an insert that silently drops a column.
"""

from __future__ import annotations

import re

import pytest

from mimic_omop.cdm import ddl, source
from mimic_omop.config import load as load_config

CFG = load_config()


def _cdm_source_columns_from_ddl() -> list[str]:
    """Parse cdm_source's columns straight out of the pinned DDL."""
    text = (CFG.cdm.ddl_dir / CFG.cdm.ddl_filename("ddl")).read_text()
    match = re.search(
        rf"CREATE TABLE {re.escape(ddl.PLACEHOLDER)}\.cdm_source\s*\((.*?)\);",
        text,
        re.DOTALL | re.IGNORECASE,
    )
    assert match, "cdm_source not found in the pinned DDL"

    columns = []
    for line in match.group(1).splitlines():
        line = line.strip()
        if line:
            columns.append(line.split()[0].lower())
    return columns


def test_column_list_matches_the_pinned_ddl():
    """A transcribed column list must agree with the model it transcribes."""
    assert list(source.COLUMNS) == _cdm_source_columns_from_ddl()


def test_every_column_is_supplied():
    row = source.build_row(CFG, cdm_release_date="2026-07-27")
    assert set(row) == set(source.COLUMNS)
    assert all(row[c] is not None for c in source.COLUMNS), (
        "every cdm_source column upstream is NOT NULL or deliberately valued"
    )


def test_build_date_comes_from_the_caller_not_config():
    """A build date in a config file goes stale on the first rebuild."""
    row = source.build_row(CFG, cdm_release_date="2030-01-01")
    assert row["cdm_release_date"] == "2030-01-01"
    assert "cdm_release_date" not in CFG.cdm.source_metadata


def test_cdm_version_comes_from_config_not_the_metadata_block():
    row = source.build_row(CFG, cdm_release_date="2026-07-27")
    assert row["cdm_version"] == CFG.cdm.version


def test_a_missing_metadata_key_is_named(monkeypatch):
    """A guard that cannot fail is not a guard."""
    from dataclasses import replace

    thinned = {k: v for k, v in CFG.cdm.source_metadata.items() if k != "cdm_holder"}
    cfg = replace(CFG, cdm=replace(CFG.cdm, source_metadata=thinned))

    with pytest.raises(source.SourceMetadataError, match="cdm_holder"):
        source.build_row(cfg, cdm_release_date="2026-07-27")


def test_unverifiable_vocabulary_values_are_still_flagged_as_such():
    """These are placeholders, and must stay visibly so until Athena lands.

    Zero is OMOP's own "no matching concept", so it is the honest stand-in for
    a value the CDM 5.4 field spec says must be looked up in the vocabulary —
    and it satisfies the foreign key into CONCEPT once the vocabulary is loaded
    without needing to change. If someone fills in a real concept id, this test
    fails and they are obliged to also retire the note that calls it unknown.
    """
    row = source.build_row(CFG, cdm_release_date="2026-07-27")
    assert row["cdm_version_concept_id"] == 0
    assert row["vocabulary_version"] == "not-loaded"
