"""The README's vocabulary facts must equal `config/config.yaml`.

Companion to `test_claim_discipline.py`, and the same shape: a claim written in
prose is checked against the machine-readable value it duplicates.

**Why this one exists.** The README gained a six-row vocabulary version table on
2026-08-03, hand-transcribed from `config.vocabulary.key_versions`. That made it a
*third* copy of the same data. The existing version gate asserts the second copy
against the first — `config.yaml` against `VOCABULARY.csv`, before any row loads —
but nothing watched the third, and hand-typed copies of machine-readable data are
exactly the class that has already failed twice here: a SNOMED version transcribed
from a truncated terminal printout, and a test count stated as 87 against a suite
of 86. Both were caught late, by a human, by accident.

    Where the artifact is machine-readable, make the check a test rather than a
    habit.

So the chain is now closed end to end: `VOCABULARY.csv` → `config.yaml` → README,
each link asserted. A reader who trusts the README's table is trusting something a
test re-derives on every `make check`.

**What is checked:** the six vocabulary versions, the Athena download date, and the
CPT-4 reconstitution flag — every vocabulary fact the README states that also lives
in config. Not the prose around them.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
CONFIG = ROOT / "config" / "config.yaml"

# A data row of the vocabulary table: first cell is a backticked identifier, so
# the header (`| vocabulary | version |`) and the separator never match.
VOCAB_ROW = re.compile(r"^\|\s*`([A-Za-z0-9_]+)`\s*\|\s*(.+?)\s*\|\s*$")

# The table's own header. Rows are collected only after it, and only until the
# table ends.
#
# SCOPED TO THE HEADER ON 2026-08-06, after this test caught a real false
# positive: the README gained a CDM row-count table whose first cell is also a
# backticked identifier (`| `condition_occurrence` | 3,824 | ... |`), and the
# unscoped parser swept all ten rows in and reported them as vocabularies. The
# file's own self-test already said "prose tables elsewhere in the README must
# not be swept in" — it guarded only against rows *without* a backticked name,
# which is not the same thing.
#
# Scoping narrows what the parser reads, not what it asserts: every row of the
# real table is still compared to config, and a missing or extra row inside the
# table still fails. If the header is ever renamed the parser finds nothing,
# which fails loudly against a six-entry config rather than passing quietly.
VOCAB_HEADER = re.compile(r"^\|\s*vocabulary\s*\|\s*version\s*\|\s*$", re.IGNORECASE)


def readme_vocabulary_table(text: str | None = None) -> dict[str, str]:
    """The vocabulary table's rows, as name -> version.

    Only rows belonging to the table introduced by ``| vocabulary | version |``.
    """
    body = README.read_text() if text is None else text
    found: dict[str, str] = {}
    in_table = False
    for line in body.splitlines():
        if VOCAB_HEADER.match(line):
            in_table = True
            continue
        if not in_table:
            continue
        if not line.lstrip().startswith("|"):
            in_table = False
            continue
        m = VOCAB_ROW.match(line)
        if m:
            found[m.group(1)] = m.group(2)
    return found


def config_vocabulary() -> dict:
    return yaml.safe_load(CONFIG.read_text())["vocabulary"]


# --- the assertions --------------------------------------------------------


def test_readme_versions_match_config_exactly() -> None:
    """Same keys, same values. An extra or missing row fails as loudly as a wrong one."""
    readme = readme_vocabulary_table()
    expected = config_vocabulary()["key_versions"]

    assert readme == expected, (
        "README vocabulary table disagrees with config.vocabulary.key_versions.\n"
        f"  only in README: {sorted(set(readme) - set(expected))}\n"
        f"  only in config: {sorted(set(expected) - set(readme))}\n"
        "  differing: "
        + str(sorted(k for k in set(readme) & set(expected) if readme[k] != expected[k]))
    )


def test_readme_states_the_athena_download_date() -> None:
    date = config_vocabulary()["athena_downloaded"]
    assert date in README.read_text(), (
        f"README does not state the Athena download date {date!r} from config."
    )


def test_readme_agrees_on_cpt4_reconstitution() -> None:
    """The README says CPT-4 was not reconstituted; config must agree.

    Guarded because the two would diverge silently the day CPT-4 is picked up for
    `procedure_occurrence` — the config flag would flip and the README's "deselect
    it and you skip both steps" paragraph would quietly become false.
    """
    assert config_vocabulary()["cpt4_reconstituted"] is False, (
        "config.vocabulary.cpt4_reconstituted is no longer False — the README's "
        "CPT-4 section describes it as not reconstituted and must be updated."
    )
    assert "cpt4_reconstituted" in README.read_text()


# --- self-tests: prove the parser bites ------------------------------------
# Same discipline as tests/test_config_discipline.py, test_mapping_discipline.py
# and test_claim_discipline.py. A parser that silently matches nothing turns this
# whole file into a test that always passes.


def test_parser_finds_the_real_table() -> None:
    found = readme_vocabulary_table()
    assert len(found) >= 6, f"parser found only {len(found)} rows in the real README"


def test_parser_ignores_header_and_separator() -> None:
    table = "| vocabulary | version |\n|---|---|\n| `SNOMED` | 2025-02-01 |\n"
    assert readme_vocabulary_table(table) == {"SNOMED": "2025-02-01"}


def test_parser_ignores_rows_without_a_backticked_name() -> None:
    """Prose tables elsewhere in the README must not be swept in."""
    table = "| vocabulary | version |\n|---|---|\n| Tables | 39 |\n| Primary keys | 28 |\n"
    assert readme_vocabulary_table(table) == {}


def test_parser_ignores_a_backticked_table_that_is_not_the_vocabulary_table() -> None:
    """The real false positive that scoped this parser, exercised directly.

    The CDM row-count table's first cell is a backticked identifier too. Before
    scoping, all ten of its rows were reported as vocabulary versions.
    """
    other = (
        "| table | rows | source |\n"
        "|---|---:|---|\n"
        "| `condition_occurrence` | 3,824 | `diagnoses_icd` |\n"
        "| `measurement` | 33 | not labs |\n"
    )
    assert readme_vocabulary_table(other) == {}
    # ...and it is still found when it IS the vocabulary table.
    assert readme_vocabulary_table("| vocabulary | version |\n|---|---|\n| `LOINC` | 2.80 |\n") == {
        "LOINC": "2.80"
    }


def test_parser_stops_at_the_end_of_the_table() -> None:
    """A later table must not be absorbed into an earlier one."""
    text = (
        "| vocabulary | version |\n|---|---|\n| `LOINC` | 2.80 |\n"
        "\nsome prose\n\n| table | rows |\n|---|---|\n| `person` | 100 |\n"
    )
    assert readme_vocabulary_table(text) == {"LOINC": "2.80"}


def test_parser_detects_a_changed_version() -> None:
    """The failure this file exists to catch, exercised directly."""
    tampered = readme_vocabulary_table("| vocabulary | version |\n|---|---|\n| `LOINC` | 9.99 |\n")
    assert tampered == {"LOINC": "9.99"}
    assert tampered != {"LOINC": config_vocabulary()["key_versions"]["LOINC"]}
