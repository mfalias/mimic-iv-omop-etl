"""The conformance gate: the mounted dataset must match its committed spec.

This runs before a single row is loaded. A dataset that is the wrong release,
a partial download, or a hand-assembled directory that merely looks right must
fail here — loudly, naming the offending table and column — rather than loading
quietly and producing a CDM that is silently missing a field.

Two things are checked here and one is deliberately not:

* **Shape** — table set, column set, column order — is checked by reading the
  header row of every ``.csv.gz``. Cheap, so it runs on every load.
* **Types and nullability** are *not* re-inferred here. Re-scanning every value
  on every load would cost a full read of the dataset to re-derive what the
  spec already records. Instead the DDL is generated typed from the spec and
  Postgres enforces it during ``COPY``: a column the demo showed as ``BIGINT``
  that carries decimals at full scale aborts the load naming the column. The
  enforcement is real, it just lives in the database rather than in Python.

A spec committed as a stub is refused outright. Populating one from memory —
or from the assumption that two releases match — would turn the gate into a
check of the author's expectations, which is worse than no gate at all
because it reads as green.
"""

from __future__ import annotations

import csv
import gzip
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import yaml

# Field width that keeps failure labels aligned in terminal output.
_LABEL: Final = 15


class SpecNotGenerated(Exception):
    """The spec for this version is a stub, not a generated specification."""


class ConformanceError(Exception):
    """The mounted dataset does not match its spec."""


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    nullable: bool


@dataclass(frozen=True)
class Table:
    module: str
    name: str
    columns: tuple[Column, ...]

    @property
    def qualified(self) -> str:
        return f"{self.module}.{self.name}"

    def path_in(self, data_root: Path) -> Path:
        return data_root / self.module / f"{self.name}.csv.gz"


@dataclass(frozen=True)
class Spec:
    version: str
    tables: tuple[Table, ...]

    def table(self, qualified: str) -> Table:
        for t in self.tables:
            if t.qualified == qualified:
                return t
        raise KeyError(qualified)


def load_spec(path: Path) -> Spec:
    """Parse a generated schema spec, refusing one that was never generated."""
    with path.open() as fh:
        raw = yaml.safe_load(fh)

    if not raw.get("populated"):
        raise SpecNotGenerated(
            f"{path.name} is a stub, not a generated spec. The table set may be "
            "documented as unchanged between releases, but column-level equality "
            "is not — assuming it would defeat the gate. Generate it from a real "
            "download: make schema-spec MIMIC_VERSION=" + str(raw.get("version", "?"))
        )

    tables: list[Table] = []
    for module, module_tables in (raw.get("modules") or {}).items():
        for name, body in (module_tables or {}).items():
            columns = (body or {}).get("columns")
            if not columns:
                raise SpecNotGenerated(
                    f"{path.name} declares {module}.{name} with no columns. A spec "
                    "with null columns checks nothing; regenerate from a real download."
                )
            tables.append(
                Table(
                    module=module,
                    name=name,
                    columns=tuple(
                        Column(name=c, type=b["type"], nullable=bool(b["nullable"]))
                        for c, b in columns.items()
                    ),
                )
            )

    return Spec(
        version=str(raw["version"]),
        tables=tuple(sorted(tables, key=lambda t: t.qualified)),
    )


def read_header(path: Path) -> tuple[str, ...]:
    """The header row of a gzipped CSV, without reading the body."""
    with gzip.open(path, mode="rt", newline="") as fh:
        return tuple(next(csv.reader(fh)))


def _found_tables(data_root: Path) -> dict[str, Path]:
    """Every ``.csv.gz`` under the mounted root, keyed ``module.table``.

    Discovered by walking the directory rather than by looking up what the spec
    expects, so a table the spec has never heard of is still found and reported.
    """
    found: dict[str, Path] = {}
    for module_dir in sorted(p for p in data_root.iterdir() if p.is_dir()):
        for path in sorted(module_dir.glob("*.csv.gz")):
            found[f"{module_dir.name}.{path.name.removesuffix('.csv.gz')}"] = path
    return found


def check(spec: Spec, data_root: Path) -> list[str]:
    """Return every way the mounted dataset departs from the spec.

    Each failure names the table, and column failures name the column — the
    point of the gate is that a stranger can act on the message without
    reading this code.
    """
    if not data_root.is_dir():
        return [f"{'MISSING ROOT':<{_LABEL}}{data_root}"]

    failures: list[str] = []
    found = _found_tables(data_root)
    expected = {t.qualified: t for t in spec.tables}

    for qualified in sorted(set(expected) - set(found)):
        failures.append(f"{'MISSING TABLE':<{_LABEL}}{qualified}")
    for qualified in sorted(set(found) - set(expected)):
        failures.append(f"{'EXTRA TABLE':<{_LABEL}}{qualified}")

    for qualified in sorted(set(expected) & set(found)):
        table = expected[qualified]
        spec_columns = [c.name for c in table.columns]
        file_columns = list(read_header(found[qualified]))

        for column in sorted(set(spec_columns) - set(file_columns)):
            failures.append(f"{'MISSING COLUMN':<{_LABEL}}{qualified}.{column}")
        for column in sorted(set(file_columns) - set(spec_columns)):
            failures.append(f"{'EXTRA COLUMN':<{_LABEL}}{qualified}.{column}")

        # Only meaningful once the sets agree; otherwise it restates the above.
        if set(spec_columns) == set(file_columns) and spec_columns != file_columns:
            failures.append(
                f"{'COLUMN ORDER':<{_LABEL}}{qualified}: spec {spec_columns} "
                f"but file {file_columns}"
            )

    return failures


def gate(spec: Spec, data_root: Path) -> None:
    """Raise :class:`ConformanceError` listing every failure, or return."""
    failures = check(spec, data_root)
    if failures:
        raise ConformanceError(
            f"{len(failures)} conformance failure(s) against spec v{spec.version}:\n"
            + "\n".join(f"  {f}" for f in failures)
        )


def main(argv: list[str] | None = None) -> int:
    """Run the gate alone, without loading. Non-zero on any mismatch."""
    import argparse

    from mimic_omop.config import load

    parser = argparse.ArgumentParser(description="Check the mounted dataset against its spec.")
    parser.parse_args(argv)

    cfg = load()
    spec = load_spec(cfg.mimic.schema_spec_path)
    failures = check(spec, cfg.mimic.data_root)

    if failures:
        print(f"GATE FAILED — {len(failures)} conformance failure(s) against spec v{spec.version}")
        for failure in failures:
            print(f"  {failure}")
        return 1

    columns = sum(len(t.columns) for t in spec.tables)
    print(
        f"gate passed: {len(spec.tables)} tables, {columns} columns conform to spec v{spec.version}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
