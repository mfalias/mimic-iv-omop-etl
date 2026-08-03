"""The no-string-matching criterion, enforced by test rather than by intention.

Now #3's first criterion is a *prohibition*:

    no hand-rolled string matching anywhere in the mapping path, verified by a
    test asserting the mapping module makes no call into any string-similarity
    function.

A comment saying "we don't fuzzy match" is worth nothing — this repo already
learned that once, when `CLAUDE.md` claimed the config boundary was "enforced by
test, not by convention" and nothing checked it (see the plan's Context notes).
So the check is an AST walk over the real module, with a self-test proving each
pattern actually bites.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from mimic_omop.cdm import mapping

MODULE_PATH = Path(mapping.__file__)

# Names that would constitute string matching in the mapping path. Includes the
# stdlib's own fuzzy matcher, the usual third-party suspects, and the SQL
# operators that are string matching by another route — a LIKE against a concept
# name is exactly the thing this criterion forbids, just pushed into the database.
FORBIDDEN_CALLS = {
    "get_close_matches",  # difflib
    "SequenceMatcher",  # difflib
    # rapidfuzz / fuzzywuzzy
    "ratio",
    "partial_ratio",
    "token_sort_ratio",
    "token_set_ratio",
    "extractOne",
    "extract",
    "levenshtein",
    "jaro",
    "jaro_winkler",
    "damerau_levenshtein",
    "soundex",
    "metaphone",
    "nysiis",
}
FORBIDDEN_IMPORTS = {
    "difflib",
    "rapidfuzz",
    "fuzzywuzzy",
    "Levenshtein",
    "jellyfish",
    "textdistance",
}
FORBIDDEN_SQL = (
    "similarity(",
    "levenshtein(",
    "soundex(",
    "difference(",
    "% ",
    " like ",
    " ilike ",
)


def _tree() -> ast.AST:
    return ast.parse(MODULE_PATH.read_text())


def test_mapping_module_imports_no_similarity_library():
    for node in ast.walk(_tree()):
        if isinstance(node, ast.Import):
            for a in node.names:
                assert a.name.split(".")[0] not in FORBIDDEN_IMPORTS, a.name
        elif isinstance(node, ast.ImportFrom):
            assert (node.module or "").split(".")[0] not in FORBIDDEN_IMPORTS, node.module


def test_mapping_module_calls_no_similarity_function():
    for node in ast.walk(_tree()):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", None)
        assert name not in FORBIDDEN_CALLS, f"{name} is a string-similarity call"


def test_generated_sql_does_no_string_matching():
    """Pushing a fuzzy match into SQL is the same violation, one layer down.

    `LIKE`, `ILIKE`, pg_trgm's `%` operator and `similarity()` would all match
    concept *names* rather than join on codes — which is precisely the failure
    mode the criterion exists to prevent, and the one a Python-only AST check
    would miss.
    """
    sql = " ".join(
        [
            mapping.maps_to_sql(cdm_schema="cdm"),
            mapping.condition_source_cte(),
            mapping.drug_source_cte(),
        ]
    ).lower()
    for bad in FORBIDDEN_SQL:
        assert bad not in sql, f"generated SQL contains {bad!r}"


def test_mapping_path_traverses_exactly_one_relationship():
    """The whole mapping path must be auditable in one grep.

    If a second relationship were traversed, coverage would depend on which
    relationships were followed — a claim the coverage number does not carry.
    """
    sql = mapping.maps_to_sql(cdm_schema="cdm")
    assert sql.count("relationship_id") == 1
    assert f"'{mapping.MAPS_TO}'" in sql
    assert mapping.MAPS_TO == "Maps to"


def test_target_must_be_a_standard_concept():
    """A non-standard target is not a mapping — it is a synonym or a classification."""
    assert "standard_concept = 'S'" in mapping.maps_to_sql(cdm_schema="cdm")


def test_unmapped_codes_are_kept_not_dropped():
    """LEFT JOIN, not INNER. An inner join would convert a coverage question into
    a survivorship one, silently."""
    sql = mapping.maps_to_sql(cdm_schema="cdm").lower()
    assert "left join" in sql
    assert "inner join" not in sql


def test_icd_version_resolves_per_row_not_per_table():
    """`diagnoses_icd` mixes ICD-9 and ICD-10 in one column; a single vocabulary
    id for the table would mis-resolve about half the rows to codes that happen
    to exist in the other system."""
    sql = mapping.condition_source_cte()
    assert "ICD9CM" in sql and "ICD10CM" in sql
    assert "icd_version" in sql


def test_coverage_denominator_is_codes_used():
    cov = mapping.Coverage(
        domain="condition_occurrence",
        source="mimiciv.diagnoses_icd",
        vocabulary_ids=("ICD9CM", "ICD10CM"),
        rows_total=4506,
        rows_mapped=4000,
        codes_total=1474,
        codes_mapped=1300,
    )
    d = cov.to_dict()
    assert d["denominator"] == "codes used in the source data, never dictionary size"
    # Both rates are reported: they answer different questions and diverge.
    assert d["row_coverage"] == pytest.approx(0.8877, abs=1e-4)
    assert d["code_coverage"] == pytest.approx(0.8819, abs=1e-4)


def test_measurement_is_not_a_v1_source():
    """Deliberately absent: MIMIC-IV v2.2 ships no lab code, only free text, so
    mapping labs would require the string matching this module forbids. Pinned so
    re-adding it is a decision rather than a drift."""
    assert "measurement" not in mapping.V1_SOURCES
    assert set(mapping.V1_SOURCES) == {"condition_occurrence", "drug_exposure"}


# --- the self-test: prove each pattern actually bites -----------------------


@pytest.mark.parametrize(
    "snippet",
    [
        "import difflib\nx = difflib.get_close_matches('a', ['b'])",  # noqa: E501
        "from rapidfuzz import fuzz\ny = fuzz.ratio('a', 'b')",
        "import jellyfish\nz = jellyfish.soundex('a')",
    ],
)
def test_the_ast_checks_would_catch_a_real_violation(snippet, tmp_path):
    """A guard that cannot fail is a formality wearing a pass."""
    tree = ast.parse(snippet)
    imports_bad = any(
        (
            isinstance(n, ast.Import)
            and any(a.name.split(".")[0] in FORBIDDEN_IMPORTS for a in n.names)
        )
        or (isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] in FORBIDDEN_IMPORTS)
        for n in ast.walk(tree)
    )
    calls_bad = any(
        isinstance(n, ast.Call)
        and (n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", None))
        in FORBIDDEN_CALLS
        for n in ast.walk(tree)
    )
    assert imports_bad or calls_bad, f"guard missed: {snippet!r}"


def test_the_sql_check_would_catch_a_real_violation():
    bad = "SELECT * FROM concept WHERE concept_name LIKE '%aspirin%'".lower()
    assert any(b in bad for b in FORBIDDEN_SQL)
