"""Tests for typed DDL rendering.

What matters here is that the spec's types and nullability survive into the
DDL unweakened. A renderer that quietly emitted TEXT, or dropped NOT NULL,
would make every load succeed — which is precisely the failure mode the typed
staging schema exists to prevent.
"""

from __future__ import annotations

from mimic_omop.ingest import ddl
from mimic_omop.ingest.conformance import Column, Spec, Table, load_spec
from tests import synthetic


def _render(tmp_path) -> str:
    spec = load_spec(synthetic.write_spec(tmp_path / "spec.yaml"))
    return ddl.render(spec, schema="mimiciv", command="make load")


def _column_lines(script: str) -> set[str]:
    """Column definitions with alignment padding collapsed."""
    return {
        " ".join(line.split()).rstrip(",")
        for line in script.splitlines()
        if line.startswith("    ")
    }


def test_inferred_types_reach_the_ddl(tmp_path):
    lines = _column_lines(_render(tmp_path))
    assert '"subject_id" BIGINT NOT NULL' in lines
    assert '"los" DOUBLE PRECISION NOT NULL' in lines
    assert '"admittime" TIMESTAMP NOT NULL' in lines
    assert '"race" TEXT NOT NULL' in lines


def test_non_nullable_columns_get_not_null(tmp_path):
    script = _render(tmp_path)
    admittime = next(ln for ln in script.splitlines() if '"admittime"' in ln)
    deathtime = next(ln for ln in script.splitlines() if '"deathtime"' in ln)

    assert admittime.endswith("TIMESTAMP NOT NULL,")
    # Nullable in the fixture, so no constraint — the demo saw empty values.
    assert deathtime.rstrip(",").endswith("TIMESTAMP")
    assert "NOT NULL" not in deathtime


def test_every_table_is_created_in_the_configured_schema(tmp_path):
    script = _render(tmp_path)
    for qualified in ("admissions", "patients", "icustays"):
        assert f'CREATE TABLE "mimiciv"."{qualified}"' in script
    assert 'CREATE SCHEMA IF NOT EXISTS "mimiciv"' in script


def test_script_is_idempotent(tmp_path):
    """Re-running a load must not need a hand-dropped schema first."""
    script = _render(tmp_path)
    assert script.count("DROP TABLE IF EXISTS") == 3


def test_identifiers_are_quoted_against_injection():
    """Column names come from a file header, so they are not trusted input."""
    table = Table(
        module="hosp",
        name="t",
        columns=(Column(name='evil"; DROP SCHEMA cdm; --', type="TEXT", nullable=True),),
    )
    spec = Spec(version="0.0-synthetic", tables=(table,))

    script = ddl.render(spec, schema="mimiciv", command="make load")

    assert '"evil""; DROP SCHEMA cdm; --"' in script
    assert "DROP SCHEMA cdm;\n" not in script


def test_header_records_how_to_regenerate(tmp_path):
    script = _render(tmp_path)
    assert "GENERATED, do not hand-edit" in script
    assert "make load" in script
