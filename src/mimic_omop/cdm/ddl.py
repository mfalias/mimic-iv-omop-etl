"""Apply the OMOP CDM 5.4 DDL from the pinned OHDSI release.

The CDM DDL is **not generated here and not hand-written**. OHDSI ships the
dialect-rendered SQL inside each tagged release of ``CommonDataModel``; those
files are downloaded byte-identical, checksummed, and committed. That is the
same reasoning that made the source schema spec generated rather than written:
a hand-typed CDM checks the typist, not conformance.

Downloading the tagged artefact is deliberately preferred over installing the R
package and re-running its generator. A stranger verifies this build by hashing
four files against an immutable tag, which is a stronger claim than "run the
same generator and hope your toolchain matches mine".

Exactly one transformation is applied to the upstream text: the
``@cdmDatabaseSchema`` placeholder is replaced with the configured schema. That
is asserted by test line-by-line, so any other edit — a stray added line, a
reordering, a helpful fix — fails the build rather than passing unnoticed.

Order is the design
-------------------
``ddl`` → ``primary_keys`` → ``indices`` → ``constraints``. Foreign keys go
last because they are the only step that constrains what may already be in the
tables, and because the populated build needs to interleave a load before them:

* **Empty model (Now #2):** all four steps. Constraints hold trivially on an
  empty schema, and that is the point — it proves the DDL, key and constraint
  sets are mutually consistent and apply cleanly.
* **Populated model (Now #3):** ``ddl,primary_keys`` → load vocabulary → load
  CDM → ``indices,constraints``. A large share of the foreign keys point at
  ``concept``; applying them before the vocabulary is loaded makes every
  subsequent insert fail. Hence ``--steps``, rather than one fused command.

The upstream files contain no ``IF NOT EXISTS`` and no ``DROP``, so they are
not idempotent. Application therefore drops and recreates the whole schema —
a full rebuild, consistent with incremental loads being explicitly Later work.
"""

from __future__ import annotations

import argparse
import json
import re
import urllib.request
from dataclasses import dataclass

import psycopg
from psycopg import sql
from psycopg.rows import TupleRow

from mimic_omop.config import REPO_ROOT, Config
from mimic_omop.config import load as load_config
from mimic_omop.fetch import sha256_file

#: Application order. Not configuration — the ordering *is* the logic, and the
#: reasoning for it is in this module's docstring.
STEPS: tuple[str, ...] = ("ddl", "primary_keys", "indices", "constraints")

#: The sole token substituted into the upstream text.
PLACEHOLDER = "@cdmDatabaseSchema"

#: A schema name safe to interpolate into SQL text. Substitution happens on raw
#: text rather than through a parameterised statement, so the value is checked
#: rather than trusted.
_SAFE_SCHEMA = re.compile(r"^[a-z_][a-z0-9_]*$")


class DdlError(Exception):
    """The pinned DDL could not be verified or applied."""


@dataclass(frozen=True)
class Applied:
    """What actually landed in the database, counted from the catalog."""

    tables: int
    primary_keys: int
    indices: int
    foreign_keys: int


def order_steps(requested: tuple[str, ...]) -> tuple[str, ...]:
    """Canonical order, whatever order the caller asked in.

    Filtering through :data:`STEPS` rather than trusting the request is what
    stops ``--steps constraints,ddl`` from trying to add foreign keys to tables
    that do not exist yet. The command line expresses *which* steps, never
    *when*.
    """
    return tuple(step for step in STEPS if step in requested)


def render(text: str, schema: str) -> str:
    """Substitute the schema placeholder, and nothing else."""
    if not _SAFE_SCHEMA.match(schema):
        raise DdlError(
            f"unsafe schema name {schema!r}: expected a lowercase identifier, "
            "since it is substituted into SQL text rather than parameterised"
        )
    return text.replace(PLACEHOLDER, schema)


def download(cfg: Config) -> dict[str, str]:
    """Fetch every step's SQL at the pinned tag; return name -> sha256.

    Files are written exactly as served. No header is prepended, because a
    header would destroy the byte-identity that the checksum manifest exists to
    prove — provenance lives in the sidecar PROVENANCE.md instead.
    """
    cfg.cdm.ddl_dir.mkdir(parents=True, exist_ok=True)
    checksums: dict[str, str] = {}

    for step in STEPS:
        name = cfg.cdm.ddl_filename(step)
        target = cfg.cdm.ddl_dir / name
        with urllib.request.urlopen(cfg.cdm.ddl_url(step)) as response:
            payload = response.read()
        target.write_bytes(payload)
        checksums[name] = sha256_file(target)
        print(f"  {name:<44} {len(payload):>7,} B  {checksums[name][:12]}…")

    return checksums


def verify(cfg: Config) -> list[str]:
    """Re-hash the vendored files against the committed manifest.

    This is what makes the pin an assertion rather than a note in a README. A
    vendored file that drifts from the tag it claims to come from is exactly
    the failure the whole "generated, never hand-written" discipline exists to
    prevent, and it is invisible to code review.
    """
    path = cfg.cdm.ddl_checksums_path
    if not path.exists():
        raise DdlError(
            f"no checksum manifest at {path.relative_to(REPO_ROOT)} — "
            "run with --download to vendor the pinned DDL first"
        )

    committed = json.loads(path.read_text())
    expected = committed["files"]
    drift: list[str] = []

    for step in STEPS:
        name = cfg.cdm.ddl_filename(step)
        target = cfg.cdm.ddl_dir / name
        if name not in expected:
            drift.append(f"UNPINNED   {name} is required but absent from the manifest")
            continue
        if not target.exists():
            drift.append(f"MISSING    {name} is in the manifest but not vendored")
            continue
        actual = sha256_file(target)
        if actual != expected[name]:
            drift.append(
                f"CHECKSUM   {name} differs from the pinned tag "
                f"{cfg.cdm.ddl_source_tag} (expected {expected[name][:12]}…, "
                f"found {actual[:12]}…)"
            )

    for name in sorted(set(expected) - {cfg.cdm.ddl_filename(s) for s in STEPS}):
        drift.append(f"UNEXPECTED {name} is in the manifest but no step requires it")

    return drift


def connect(cfg: Config) -> psycopg.Connection[TupleRow]:
    return psycopg.connect(
        host=cfg.database.host,
        port=cfg.database.port,
        dbname=cfg.database.name,
        user=cfg.database.user,
        password=cfg.database.password,
    )


def count_applied(conn: psycopg.Connection[TupleRow], schema: str) -> Applied:
    """Count from the catalog, not from the scripts.

    Counting ``CREATE TABLE`` lines in the file would only prove the file was
    read. These numbers come from what Postgres actually holds.
    """
    statements = {
        "tables": (
            "SELECT count(*) FROM information_schema.tables "
            "WHERE table_schema = %s AND table_type = 'BASE TABLE'"
        ),
        "primary_keys": (
            "SELECT count(*) FROM pg_constraint c "
            "JOIN pg_namespace n ON n.oid = c.connamespace "
            "WHERE n.nspname = %s AND c.contype = 'p'"
        ),
        "foreign_keys": (
            "SELECT count(*) FROM pg_constraint c "
            "JOIN pg_namespace n ON n.oid = c.connamespace "
            "WHERE n.nspname = %s AND c.contype = 'f'"
        ),
        # Index-backed constraints are excluded so this counts the indices the
        # indices step created, not the primary keys already counted above.
        "indices": (
            "SELECT count(*) FROM pg_index i "
            "JOIN pg_class c ON c.oid = i.indexrelid "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = %s AND NOT i.indisprimary "
            "AND NOT EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conindid = i.indexrelid)"
        ),
    }
    counted: dict[str, int] = {}
    with conn.cursor() as cur:
        for key, statement in statements.items():
            row = cur.execute(statement, (schema,)).fetchone()
            assert row is not None
            counted[key] = int(row[0])
    return Applied(**counted)


def apply(cfg: Config, steps: tuple[str, ...], recreate: bool) -> Applied:
    """Apply the requested steps in canonical order.

    ``steps`` is filtered through :data:`STEPS` rather than used as given, so a
    caller cannot accidentally apply constraints before the tables exist by
    listing them in the wrong order on the command line.
    """
    ordered = order_steps(steps)
    schema = cfg.cdm.schema

    with connect(cfg) as conn:
        if recreate:
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            conn.commit()
            print(f"  recreated schema {schema}")

        for step in ordered:
            name = cfg.cdm.ddl_filename(step)
            text = (cfg.cdm.ddl_dir / name).read_text()
            try:
                conn.execute(render(text, schema))
            except psycopg.Error as exc:
                conn.rollback()
                raise DdlError(f"{step} failed: {exc}") from exc
            conn.commit()
            print(f"  applied {step}")

        return count_applied(conn, schema)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply the pinned OMOP CDM DDL.")
    parser.add_argument(
        "--download",
        action="store_true",
        help="re-vendor the pinned DDL from the tag and rewrite the checksum "
        "manifest. Use when changing cdm.ddl_source_tag, never to paper over "
        "a checksum failure.",
    )
    parser.add_argument(
        "--steps",
        default=",".join(STEPS),
        help=f"comma-separated subset of {','.join(STEPS)} (applied in that "
        "order regardless of how they are listed)",
    )
    parser.add_argument(
        "--no-recreate",
        action="store_true",
        help="apply onto the existing schema instead of dropping it first. "
        "Used by the populated build to add constraints after loading.",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="check the vendored DDL against the manifest and stop, touching no database",
    )
    args = parser.parse_args(argv)

    cfg = load_config()

    if args.download:
        print(f"vendoring OMOP CDM {cfg.cdm.version} DDL at {cfg.cdm.ddl_source_tag}")
        checksums = download(cfg)
        manifest = {
            "cdm_version": cfg.cdm.version,
            "source": "OHDSI/CommonDataModel",
            "tag": cfg.cdm.ddl_source_tag,
            "dialect": cfg.cdm.ddl_dialect,
            "note": (
                "Upstream files, byte-identical, never hand-edited. The only "
                "transformation applied at run time is @cdmDatabaseSchema "
                "substitution, asserted line-by-line by test."
            ),
            "files": checksums,
        }
        cfg.cdm.ddl_checksums_path.write_text(json.dumps(manifest, indent=2) + "\n")
        print(f"wrote {cfg.cdm.ddl_checksums_path.relative_to(REPO_ROOT)}")

    try:
        drift = verify(cfg)
    except DdlError as exc:
        print(f"REFUSING TO APPLY: {exc}")
        return 2

    if drift:
        print(f"PINNED DDL FAILED VERIFICATION — {len(drift)} problem(s)")
        for item in drift:
            print(f"  {item}")
        print("\nNothing was applied. The database is untouched.")
        return 1

    print(f"pinned DDL verified: {len(STEPS)} files at {cfg.cdm.ddl_source_tag}")
    if args.verify_only:
        return 0

    requested = tuple(s.strip() for s in args.steps.split(",") if s.strip())
    unknown = sorted(set(requested) - set(STEPS))
    if unknown:
        print(f"unknown step(s): {', '.join(unknown)}; expected {', '.join(STEPS)}")
        return 2

    try:
        applied = apply(cfg, requested, recreate=not args.no_recreate)
    except DdlError as exc:
        print(f"DDL FAILED: {exc}")
        return 1

    print(
        f"\nschema {cfg.cdm.schema}: {applied.tables} tables, "
        f"{applied.primary_keys} primary keys, {applied.indices} indices, "
        f"{applied.foreign_keys} foreign keys"
    )

    # Committed so the conformance claim is an artefact rather than something
    # that scrolled past in a terminal once.
    manifest = {
        "cdm_version": cfg.cdm.version,
        "ddl_source_tag": cfg.cdm.ddl_source_tag,
        "schema": cfg.cdm.schema,
        "steps_applied": list(order_steps(requested)),
        "scale_evidence": "none",
        "note": (
            "Counted from the Postgres catalog after applying the pinned OHDSI "
            "DDL, not from the scripts. Structure only: this manifest says the "
            "model was built as specified and nothing about any data in it."
        ),
        "counts": {
            "tables": applied.tables,
            "primary_keys": applied.primary_keys,
            "indices": applied.indices,
            "foreign_keys": applied.foreign_keys,
        },
    }
    out = REPO_ROOT / "manifests" / "cdm-ddl-applied.json"
    out.write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"wrote {out.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
