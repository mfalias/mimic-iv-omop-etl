#!/usr/bin/env python3
"""Load the Athena vocabulary into the CDM's vocabulary tables.

Nine tab-delimited CSVs straight into ``cdm.*`` via ``COPY``. Deliberately loads
**all nine**, not only the two the ``Maps to`` path needs: this project's claim
is a structurally complete CDM that OHDSI's own tools run against, and Achilles
analyses over populated data are a Now #3 criterion. Loading a subset would make
the CDM cheaper to build and weaker to claim.

**The version is asserted, not assumed.** ``VOCABULARY.csv`` is read and checked
against ``config.vocabulary.key_versions`` before anything loads, so the version
recorded in the README cannot drift from the files on disk. A mismatch aborts —
the alternative is a coverage figure silently attributed to the wrong release.

Athena's CSVs are tab-delimited with **no quoting at all**, and concept names
legitimately contain double quotes (e.g. drug strengths, gene names). Postgres
would treat those as field quotes and corrupt the parse, so ``QUOTE`` is set to a
backspace — a byte that cannot occur in the data. Getting this wrong does not
error; it silently mangles rows, which is why it is spelled out here.

Idempotent: each table is truncated before its load, so a re-run replaces rather
than duplicates.
"""

from __future__ import annotations

import csv
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent

# Load order is FK-safe if constraints are ever applied: metadata first, then
# concept, then everything referencing it.
ORDER = [
    ("domain", "DOMAIN.csv"),
    ("concept_class", "CONCEPT_CLASS.csv"),
    ("relationship", "RELATIONSHIP.csv"),
    ("vocabulary", "VOCABULARY.csv"),
    ("concept", "CONCEPT.csv"),
    ("concept_relationship", "CONCEPT_RELATIONSHIP.csv"),
    ("concept_synonym", "CONCEPT_SYNONYM.csv"),
    ("concept_ancestor", "CONCEPT_ANCESTOR.csv"),
    ("drug_strength", "DRUG_STRENGTH.csv"),
]


def _count(db: str, schema: str, table: str) -> int:
    out = subprocess.run(
        ["psql", "-d", db, "-Atc", f"select count(*) from {schema}.{table};"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return int(out)


def main() -> None:
    cfg = yaml.safe_load((ROOT / "config" / "config.yaml").read_text())
    vcfg = cfg["vocabulary"]
    db = cfg["database"]["name"]
    schema = cfg["cdm"]["schema"]
    vocab_root = ROOT / vcfg["root"]

    # --- version gate, before a single row is loaded ---
    with (vocab_root / "VOCABULARY.csv").open(newline="") as fh:
        got = {
            r["vocabulary_id"]: (r["vocabulary_version"] or "")
            for r in csv.DictReader(fh, delimiter="\t")
        }
    mismatched = {
        k: (v, got.get(k)) for k, v in vcfg["key_versions"].items() if got.get(k) != v
    }
    if mismatched:
        for k, (want, have) in mismatched.items():
            print(f"  {k}: config {want!r} != files {have!r}", file=sys.stderr)
        sys.exit(
            "ABORT: vocabulary version mismatch. Either the download changed or the "
            "config is stale. Fix the config deliberately rather than loading a "
            "release the README does not name."
        )
    print(f"version gate passed: {len(vcfg['key_versions'])} key vocabularies match config")

    manifest = {}
    for table, fname in ORDER:
        path = vocab_root / fname
        if not path.exists():
            print(f"  SKIP {table:22s} ({fname} absent from this download)")
            continue
        mb = path.stat().st_size / 1e6
        t0 = time.monotonic()
        with tempfile.NamedTemporaryFile("w", suffix=".sql", delete=False) as fh:
            fh.write(f"TRUNCATE {schema}.{table};\n")
            fh.write(
                f"\\copy {schema}.{table} FROM '{path}' "
                f"WITH (FORMAT csv, DELIMITER E'\\t', HEADER true, QUOTE E'\\b')\n"
            )
            sql_path = fh.name
        r = subprocess.run(
            ["psql", "-d", db, "-v", "ON_ERROR_STOP=1", "-q", "-f", sql_path],
            capture_output=True,
            text=True,
        )
        Path(sql_path).unlink(missing_ok=True)
        if r.returncode != 0:
            sys.exit(f"FAILED {table}: {r.stderr.strip()[:500]}")
        n = _count(db, schema, table)
        manifest[table] = n
        print(f"  {table:22s} {n:>12,} rows  ({mb:,.0f} MB, {time.monotonic() - t0:,.0f}s)")

    print("done:", ", ".join(f"{k}={v:,}" for k, v in manifest.items()))


if __name__ == "__main__":
    main()
