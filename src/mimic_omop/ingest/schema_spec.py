"""Generate a per-version schema specification from a real MIMIC download.

Specs are **generated, never hand-written**. The conformance gate is only
worth having if the spec it reads is ground truth; a spec typed from memory,
or copied from another version on the assumption they match, checks the
author's expectations rather than the data.

Types are inferred by scanning every value in every column. That is affordable
here (the demo's largest table is ~669k rows) and it means the committed DDL
describes data that actually exists. The inference is recorded in the spec as
having come from a specific release, because **types inferred from 100 patients
may not hold at full scale** — a column that is integer-only in the demo can
carry decimals in full MIMIC-IV. That is exactly what the gate exists to catch
on the next load, rather than something to paper over now.
"""

from __future__ import annotations

import argparse
import csv
import gzip
from datetime import date, datetime
from pathlib import Path
from typing import Final

import yaml

from mimic_omop.config import REPO_ROOT, load

MODULES: Final = ("hosp", "icu")

# {module: {table: {"columns": {column: {"type": ..., "nullable": ...}}}}}
ColumnSpec = dict[str, object]
TableSpec = dict[str, dict[str, ColumnSpec]]
ModuleSpec = dict[str, TableSpec]
Modules = dict[str, ModuleSpec]

# Widest first: a column is given the narrowest type every value satisfies.
TYPE_TEXT: Final = "TEXT"
TYPE_BIGINT: Final = "BIGINT"
TYPE_DOUBLE: Final = "DOUBLE PRECISION"
TYPE_TIMESTAMP: Final = "TIMESTAMP"
TYPE_DATE: Final = "DATE"


def _is_int(v: str) -> bool:
    try:
        int(v)
    except ValueError:
        return False
    return True


def _is_float(v: str) -> bool:
    try:
        f = float(v)
    except ValueError:
        return False
    return f == f  # reject NaN, which would make a text column look numeric


def _is_timestamp(v: str) -> bool:
    try:
        datetime.strptime(v, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return False
    return True


def _is_date(v: str) -> bool:
    try:
        date.fromisoformat(v)
    except ValueError:
        return False
    return True


def infer_column_type(values: list[str]) -> str:
    """Narrowest SQL type every non-empty value satisfies; TEXT if none do."""
    non_empty = [v for v in values if v != ""]
    if not non_empty:
        return TYPE_TEXT
    if all(_is_int(v) for v in non_empty):
        return TYPE_BIGINT
    if all(_is_float(v) for v in non_empty):
        return TYPE_DOUBLE
    if all(_is_timestamp(v) for v in non_empty):
        return TYPE_TIMESTAMP
    if all(_is_date(v) for v in non_empty):
        return TYPE_DATE
    return TYPE_TEXT


def profile_table(path: Path) -> dict[str, ColumnSpec]:
    """Read a .csv.gz fully and return {column: {type, nullable}}."""
    with gzip.open(path, mode="rt", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader)
        columns: list[list[str]] = [[] for _ in header]
        has_empty = [False] * len(header)
        for row in reader:
            for i, value in enumerate(row[: len(header)]):
                if value == "":
                    has_empty[i] = True
                else:
                    columns[i].append(value)

    return {
        name: {"type": infer_column_type(columns[i]), "nullable": has_empty[i]}
        for i, name in enumerate(header)
    }


def build_modules(data_root: Path) -> Modules:
    modules: Modules = {}
    for module in MODULES:
        module_dir = data_root / module
        if not module_dir.is_dir():
            continue
        tables: ModuleSpec = {}
        for path in sorted(module_dir.glob("*.csv.gz")):
            tables[path.name.removesuffix(".csv.gz")] = {"columns": profile_table(path)}
        modules[module] = tables
    return modules


def count_tables(modules: Modules) -> int:
    return sum(len(tables) for tables in modules.values())


def build_spec(data_root: Path, version: str) -> dict[str, object]:
    return spec_document(build_modules(data_root), version)


def spec_document(modules: Modules, version: str) -> dict[str, object]:
    return {
        "version": version,
        "populated": True,
        # Provenance names the release, not the dataset: src/ must not know
        # which dataset is mounted, or "swap by config change" stops holding.
        "source": f"physionet, release {version}, sha256-verified",
        "types_inferred_from": f"release {version} as downloaded; "
        "inference is from this release only and may not hold at full scale",
        "modules": modules,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True, help='e.g. "2.2"')
    args = parser.parse_args(argv)

    cfg = load()
    if args.version != cfg.mimic.version:
        print(
            f"config declares mimic.version={cfg.mimic.version!r} but --version="
            f"{args.version!r}. Point config at the release you want profiled.",
        )
        return 2

    modules = build_modules(cfg.mimic.data_root)
    spec = spec_document(modules, args.version)
    out = REPO_ROOT / "config" / "schema" / f"mimic-{args.version}.yaml"
    header = (
        f"# MIMIC-IV v{args.version} schema specification — the conformance gate.\n"
        f"# GENERATED by `make schema-spec MIMIC_VERSION={args.version}`. Do not\n"
        "# hand-edit: a spec that reflects expectations rather than data checks\n"
        "# nothing. Types are inferred from this release and may not hold at\n"
        "# full scale; the gate is what catches that on the next load.\n"
    )
    out.write_text(header + yaml.safe_dump(spec, sort_keys=False, width=100))

    print(f"wrote {out.relative_to(REPO_ROOT)}: {count_tables(modules)} tables")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
