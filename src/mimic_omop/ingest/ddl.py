"""Render typed source-schema DDL from a generated schema spec.

The staging schema is not text-everywhere. Loading every column as ``TEXT``
would make the load always succeed, which sounds convenient and is the problem:
it defers every type surprise to the mapping stage, where it surfaces as a
wrong value rather than a failed load.

So the DDL carries the spec's inferred types, and ``COPY`` enforces them. Two
consequences worth stating plainly, because both are intended:

* A type inferred from 100 patients can be wrong at full scale — an integer-only
  column that carries decimals in full MIMIC-IV. That load **fails**, naming the
  column. The fix is to regenerate the spec against the real download, not to
  widen the type here.
* ``NOT NULL`` is likewise demo-derived. A column never null across 100 patients
  can be null in the full data, and that load fails too. Same fix.

Neither is a defect in the gate. A failed load that names a column is the
cheapest possible place to learn that the demo was not representative.
"""

from __future__ import annotations

from mimic_omop.ingest.conformance import Spec, Table

_HEADER = """\
-- MIMIC-IV v{version} source-schema DDL — GENERATED, do not hand-edit.
--
-- Rendered from config/schema/mimic-{version}.yaml by
--   {command}
--
-- Types and NOT NULL are inferred from that release and may not hold at full
-- scale. That is deliberate: a load that fails naming a column is how the
-- next release's differences get discovered. Widen the spec by regenerating
-- it from a real download, never by editing this file.
"""


def _quote(identifier: str) -> str:
    """Double-quote an identifier, doubling any embedded quote."""
    escaped = identifier.replace('"', '""')
    return f'"{escaped}"'


def render_table(table: Table, schema: str) -> str:
    width = max(len(c.name) for c in table.columns) + 2
    lines = []
    for column in table.columns:
        constraint = "" if column.nullable else " NOT NULL"
        lines.append(f"    {_quote(column.name):<{width}} {column.type}{constraint}")
    body = ",\n".join(lines)
    name = f"{_quote(schema)}.{_quote(table.name)}"
    return f"DROP TABLE IF EXISTS {name};\nCREATE TABLE {name} (\n{body}\n);\n"


def render(spec: Spec, schema: str, command: str) -> str:
    """The whole staging schema as one idempotent DDL script."""
    parts = [
        _HEADER.format(version=spec.version, command=command),
        f"\nCREATE SCHEMA IF NOT EXISTS {_quote(schema)};\n",
    ]
    module = None
    for table in spec.tables:
        if table.module != module:
            module = table.module
            parts.append(f"\n-- {module}\n")
        parts.append("\n" + render_table(table, schema))
    return "".join(parts)
