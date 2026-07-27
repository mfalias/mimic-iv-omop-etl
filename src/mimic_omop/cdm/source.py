"""Populate ``cdm_source`` — the CDM's own metadata row.

WHY THIS EXISTS AT ALL
----------------------
The Data Quality Dashboard refuses to start against a CDM whose ``cdm_source``
table is empty::

    Error in DataQualityDashboard::executeDqChecks(...) :
      Please populate the cdm_source table before executing data quality checks.

So "run the tooling against an empty but valid CDM" is not quite achievable as
stated: a valid CDM is one that describes itself. This table holds metadata
about the dataset and the ETL — **no patient record appears in it**, so it
raises none of the licensing questions that real demo rows would.

THE ORDERING PROBLEM THIS CREATES, STATED PLAINLY
-------------------------------------------------
``cdm_source.cdm_version_concept_id`` is ``NOT NULL`` and carries a foreign key
into ``CONCEPT``. With the vocabulary not yet loaded, ``CONCEPT`` is empty, so
**no row can be inserted into cdm_source while the upstream constraints are
applied** — any value violates the key, including zero.

That is not a defect in the DDL or in DQD. It is the model correctly saying
that a CDM describing itself must be able to name its own version, and naming
it requires the vocabulary. The consequence is an ordering fact worth being
explicit about rather than working around:

    ddl, primary_keys, indices  ->  cdm_source  ->  [vocabulary]  ->  constraints

which is the same order the populated build in Now #3 already needs, for the
same reason. The alternative — inventing a ``CONCEPT`` row so the key can be
satisfied — would mean fabricating vocabulary content, and a fabricated
vocabulary row is exactly the kind of thing that later reads as real.

The two conformance facts are therefore established separately, and both are
recorded:

1. All four DDL steps, constraints included, apply cleanly to an empty schema.
2. The tooling runs against a structurally complete CDM that describes itself.

Neither subsumes the other, and reporting only the second would quietly drop
the constraint evidence.
"""

from __future__ import annotations

import argparse

import psycopg
from psycopg import sql
from psycopg.rows import TupleRow

from mimic_omop.cdm.ddl import connect
from mimic_omop.config import Config
from mimic_omop.config import load as load_config

#: Upstream column order for cdm_source in CDM 5.4. Named explicitly so a
#: missing config key fails here, naming the column, rather than producing a
#: positional insert that lands values in the wrong fields.
COLUMNS: tuple[str, ...] = (
    "cdm_source_name",
    "cdm_source_abbreviation",
    "cdm_holder",
    "source_description",
    "source_documentation_reference",
    "cdm_etl_reference",
    "source_release_date",
    "cdm_release_date",
    "cdm_version",
    "cdm_version_concept_id",
    "vocabulary_version",
)


class SourceMetadataError(Exception):
    """cdm_source could not be built from configuration."""


def build_row(cfg: Config, cdm_release_date: str) -> dict[str, object]:
    """Assemble the cdm_source row from config.

    ``cdm_release_date`` is when *this* CDM instance was built, so it is passed
    in rather than configured — a build date written down in a config file is a
    date that goes stale the first time someone rebuilds without editing it.
    """
    meta = dict(cfg.cdm.source_metadata)
    row: dict[str, object] = {
        "cdm_release_date": cdm_release_date,
        "cdm_version": cfg.cdm.version,
    }

    for column in COLUMNS:
        if column in row:
            continue
        if column not in meta:
            raise SourceMetadataError(
                f"config/config.yaml is missing cdm.source_metadata.{column}, "
                "which cdm_source requires"
            )
        row[column] = meta[column]

    return row


def populate(conn: psycopg.Connection[TupleRow], cfg: Config, row: dict[str, object]) -> None:
    """Replace cdm_source with a single row describing this build.

    Deleting first keeps a rebuild from accumulating one metadata row per run —
    ``cdm_source`` has no primary key upstream, so nothing else would stop it.
    """
    schema = sql.Identifier(cfg.cdm.schema)
    table = sql.Identifier("cdm_source")

    conn.execute(sql.SQL("DELETE FROM {}.{}").format(schema, table))
    conn.execute(
        sql.SQL("INSERT INTO {}.{} ({}) VALUES ({})").format(
            schema,
            table,
            sql.SQL(", ").join(sql.Identifier(c) for c in COLUMNS),
            sql.SQL(", ").join(sql.Placeholder() for _ in COLUMNS),
        ),
        [row[c] for c in COLUMNS],
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Populate the CDM's cdm_source row.")
    parser.add_argument(
        "--cdm-release-date",
        required=True,
        help="ISO date this CDM instance was built (YYYY-MM-DD)",
    )
    args = parser.parse_args(argv)

    cfg = load_config()
    try:
        row = build_row(cfg, args.cdm_release_date)
    except SourceMetadataError as exc:
        print(f"REFUSING TO POPULATE: {exc}")
        return 2

    with connect(cfg) as conn:
        populate(conn, cfg, row)
        conn.commit()

    print(f"cdm_source populated in schema {cfg.cdm.schema}")
    for column in COLUMNS:
        print(f"  {column:<32} {row[column]}")

    if row["cdm_version_concept_id"] == 0:
        print(
            "\nNOTE  cdm_version_concept_id is 0 (OMOP 'no matching concept') and "
            "\n      vocabulary_version is a placeholder. Both are unverifiable "
            "\n      until the Athena vocabulary is loaded — a Now #3 task, not a "
            "\n      detail to fill in quietly."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
