"""Load the mounted MIMIC release into the Postgres staging schema.

Order matters and is the whole design: **gate, then DDL, then COPY, then
count**. Nothing is created in the database until the mounted dataset has been
proved to match its committed spec, so a wrong release cannot leave a
half-populated schema behind that a later step mistakes for a good load.

The row-count manifest is not a log. It is the load's own verification: the
number Postgres reports is compared against an independent count taken by
parsing the source ``.csv.gz`` in Python, and a disagreement fails the load
naming the table. Two counts from one code path would agree even when both are
wrong; these two share no code.

The manifest carries ``scale_evidence: none`` because it always will here —
100 patients cannot evidence throughput, and a row count is not a benchmark.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import TupleRow

from mimic_omop.config import REPO_ROOT, Config
from mimic_omop.config import load as load_config
from mimic_omop.fetch import sha256_file
from mimic_omop.ingest import ddl
from mimic_omop.ingest.conformance import Spec, SpecNotGenerated, Table, check, load_spec

_COPY_CHUNK = 1 << 20
# Field width keeping drift labels aligned, as the gate does for its failures.
_DRIFT = 12


class LoadError(Exception):
    """A table loaded a different number of rows than its source file holds."""


def count_source_rows(path: Path) -> int:
    """Data rows in a gzipped CSV, parsed rather than line-counted.

    A quoted field may contain a newline — several MIMIC free-text columns do —
    so counting lines would overcount exactly the tables where being wrong
    matters most. This is the independent half of the manifest's check, so it
    deliberately shares no code with the COPY path.
    """
    with gzip.open(path, mode="rt", newline="") as fh:
        reader = csv.reader(fh)
        next(reader, None)
        return sum(1 for _ in reader)


def copy_table(conn: psycopg.Connection[TupleRow], table: Table, path: Path, schema: str) -> None:
    """Stream one ``.csv.gz`` into its staging table.

    Columns are named explicitly rather than relying on positional order. The
    gate has already established that order matches, so this is belt-and-braces
    — but it makes a future reordering a gate failure only, never a silent
    column-swapped load.
    """
    statement = sql.SQL("COPY {}.{} ({}) FROM STDIN WITH (FORMAT csv, HEADER true)").format(
        sql.Identifier(schema),
        sql.Identifier(table.name),
        sql.SQL(", ").join(sql.Identifier(c.name) for c in table.columns),
    )
    with conn.cursor() as cur, gzip.open(path, "rb") as fh, cur.copy(statement) as copy:
        while chunk := fh.read(_COPY_CHUNK):
            copy.write(chunk)


def count_loaded_rows(conn: psycopg.Connection[TupleRow], table: Table, schema: str) -> int:
    statement = sql.SQL("SELECT count(*) FROM {}.{}").format(
        sql.Identifier(schema), sql.Identifier(table.name)
    )
    with conn.cursor() as cur:
        row = cur.execute(statement).fetchone()
    assert row is not None
    return int(row[0])


def manifest_path(version: str) -> Path:
    return REPO_ROOT / "manifests" / f"rowcounts-mimic-{version}.json"


def compare_manifest(committed: dict[str, object], current: dict[str, object]) -> list[str]:
    """Drift between the committed manifest and the load that just ran.

    This is what makes the manifest an assertion rather than a record. A
    committed row count nobody checks is a number that decays quietly; checked
    on every reload, it catches a source file that changed underneath the repo,
    a partial re-download, and a load that silently dropped rows.

    Checksums are compared alongside counts because they fail earlier and more
    precisely: a file can be edited without its row count moving at all.
    """
    was = committed.get("tables")
    now = current.get("tables")
    assert isinstance(was, dict) and isinstance(now, dict)

    drift: list[str] = []
    for qualified in sorted(set(was) - set(now)):
        drift.append(f"{'TABLE GONE':<{_DRIFT}}{qualified} is in the manifest but was not loaded")
    for qualified in sorted(set(now) - set(was)):
        drift.append(f"{'TABLE NEW':<{_DRIFT}}{qualified} was loaded but is not in the manifest")

    for qualified in sorted(set(was) & set(now)):
        before, after = was[qualified], now[qualified]
        if before["rows"] != after["rows"]:
            drift.append(
                f"{'ROW COUNT':<{_DRIFT}}{qualified}: manifest {before['rows']:,} "
                f"but loaded {after['rows']:,}"
            )
        if before["sha256"] != after["sha256"]:
            drift.append(
                f"{'CHECKSUM':<{_DRIFT}}{qualified}: source file differs from the one "
                "the manifest was written from"
            )
    return drift


def ddl_path(version: str) -> Path:
    return REPO_ROOT / "sql" / "ddl" / f"mimiciv-{version}.sql"


def _connect(cfg: Config) -> psycopg.Connection[TupleRow]:
    return psycopg.connect(
        host=cfg.database.host,
        port=cfg.database.port,
        dbname=cfg.database.name,
        user=cfg.database.user,
        password=cfg.database.password,
    )


def run(cfg: Config, spec: Spec) -> dict[str, object]:
    """Create the staging schema, load every table, and return the manifest."""
    script = ddl.render(spec, cfg.cdm.source_schema, command="make load")
    out = ddl_path(spec.version)
    out.write_text(script)
    print(f"rendered {out.relative_to(REPO_ROOT)}")

    tables: dict[str, object] = {}
    total = 0

    with _connect(cfg) as conn:
        conn.execute(script)
        conn.commit()

        for table in spec.tables:
            path = table.path_in(cfg.mimic.data_root)
            copy_table(conn, table, path, cfg.cdm.source_schema)
            conn.commit()

            loaded = count_loaded_rows(conn, table, cfg.cdm.source_schema)
            source = count_source_rows(path)
            if loaded != source:
                raise LoadError(
                    f"{table.qualified}: {source} rows in {path.name} but {loaded} "
                    "in the database after COPY"
                )

            tables[table.qualified] = {"rows": loaded, "sha256": sha256_file(path)}
            total += loaded
            print(f"  {table.qualified:<28} {loaded:>9,} rows")

    return {
        "mimic_version": spec.version,
        "source_schema": cfg.cdm.source_schema,
        "scale_evidence": "none",
        "note": (
            "Row counts for the 100-patient demo. Counts, not a benchmark: this "
            "manifest evidences that every source row landed, and nothing about "
            "volume, throughput or ingest time."
        ),
        "verification": (
            "Each count agreed between Postgres count(*) and an independent "
            "CSV parse of the source .csv.gz; a disagreement fails the load."
        ),
        "totals": {"tables": len(spec.tables), "rows": total},
        "tables": tables,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load the configured MIMIC release.")
    parser.add_argument(
        "--gate-only",
        action="store_true",
        help="run the conformance gate and stop, touching no database",
    )
    parser.add_argument(
        "--update-manifest",
        action="store_true",
        help="accept this load's counts as the new committed manifest, instead "
        "of asserting against it. Use when the dataset legitimately changed.",
    )
    args = parser.parse_args(argv)

    cfg = load_config()
    try:
        spec = load_spec(cfg.mimic.schema_spec_path)
    except SpecNotGenerated as exc:
        print(f"REFUSING TO LOAD: {exc}")
        return 2

    failures = check(spec, cfg.mimic.data_root)
    if failures:
        print(f"GATE FAILED — {len(failures)} conformance failure(s) against spec v{spec.version}")
        for failure in failures:
            print(f"  {failure}")
        print("\nNothing was loaded. The database is untouched.")
        return 1

    columns = sum(len(t.columns) for t in spec.tables)
    print(
        f"gate passed: {len(spec.tables)} tables, {columns} columns conform to spec v{spec.version}"
    )
    if args.gate_only:
        return 0

    try:
        manifest = run(cfg, spec)
    except LoadError as exc:
        print(f"LOAD FAILED: {exc}")
        return 1

    out = manifest_path(spec.version)
    if out.exists() and not args.update_manifest:
        drift = compare_manifest(json.loads(out.read_text()), manifest)
        if drift:
            print(f"\nMANIFEST DRIFT — {len(drift)} difference(s) from {out.name}")
            for item in drift:
                print(f"  {item}")
            print(
                "\nThe manifest was not rewritten. Re-run with --update-manifest "
                "only if the dataset legitimately changed."
            )
            return 1
        print(f"reload asserted against {out.relative_to(REPO_ROOT)}: no drift")

    out.write_text(json.dumps(manifest, indent=2, sort_keys=False) + "\n")
    totals = manifest["totals"]
    assert isinstance(totals, dict)
    print(
        f"\nwrote {out.relative_to(REPO_ROOT)}: {totals['tables']} tables, {totals['rows']:,} rows"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
