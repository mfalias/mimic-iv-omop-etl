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
import json
import re
from pathlib import Path

import pytest

from mimic_omop.cdm import etl, mapping

# Both modules are mapping path. `etl` joins through mapping.maps_to_join rather
# than writing its own join, but it is walked anyway: the guard has to cover the
# module that *could* introduce a second join, not only the one that currently
# does not. Added 2026-08-06 with the load — a guard whose coverage does not move
# with the code stops guarding the moment the code moves.
MODULE_PATHS = (Path(mapping.__file__), Path(etl.__file__))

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


CHECKS_DIR = Path(mapping.__file__).resolve().parents[3] / "sql" / "checks"

# Matches a single-quoted SQL string literal, including '' escapes.
_SQL_STRING = re.compile(r"'(?:[^']|'')*'")


def executable_sql(text: str) -> str:
    """A committed .sql file with comments and string literals removed.

    Both removals are about testing what the pattern list actually means, not
    about excusing anything:

    * **Line comments** — these files explain the criteria they enforce, and the
      prose legitimately discusses matching, `LIKE`, and similarity.
    * **Single-quoted literals** — `'% '` in the forbidden list is a heuristic
      for pg_trgm's similarity *operator*, which appears between operands. In
      plpgsql, `%` is also the `RAISE` format placeholder, so every error message
      in these suites (`'OK — % checks, ...'`) would trip it. That is a pattern
      collision, not a violation: a percent sign inside a string literal is
      message text and is never executed as an operator.

    **Dollar-quoted blocks are deliberately NOT stripped.** `$q$ ... $q$` holds
    real SQL that runs, so it stays in scope — stripping it would hide the one
    place in these files where a mapping join could actually be written.
    """
    without_comments = "\n".join(line.split("--")[0] for line in text.splitlines())
    return _SQL_STRING.sub("''", without_comments).lower()


def _trees() -> list[ast.AST]:
    return [ast.parse(p.read_text()) for p in MODULE_PATHS]


def test_mapping_module_imports_no_similarity_library():
    for tree in _trees():
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    assert a.name.split(".")[0] not in FORBIDDEN_IMPORTS, a.name
            elif isinstance(node, ast.ImportFrom):
                assert (node.module or "").split(".")[0] not in FORBIDDEN_IMPORTS, node.module


def test_mapping_module_calls_no_similarity_function():
    for tree in _trees():
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", None)
            assert name not in FORBIDDEN_CALLS, f"{name} is a string-similarity call"


def test_the_load_does_not_write_a_second_mapping_join():
    """The ETL must join through the mapping module, not reimplement it.

    Counted rather than asserted by inspection: every ``"Maps to"`` traversal in
    the load's generated SQL comes from ``mapping.maps_to_join``, so the literal
    appears exactly as many times as that helper was called. A hand-written join
    would raise the count without raising the helper's.
    """
    routed = etl.routed_cte(cdm_schema="cdm", source="dx")
    assert routed.count("relationship_id") == 1
    assert f"'{mapping.MAPS_TO}'" in routed
    assert mapping.maps_to_join(cdm_schema="cdm", source="dx").strip() in routed


def test_generated_sql_does_no_string_matching():
    """Pushing a fuzzy match into SQL is the same violation, one layer down.

    `LIKE`, `ILIKE`, pg_trgm's `%` operator and `similarity()` would all match
    concept *names* rather than join on codes — which is precisely the failure
    mode the criterion exists to prevent, and the one a Python-only AST check
    would miss.
    """
    statements = [
        mapping.maps_to_sql(cdm_schema="cdm"),
        mapping.condition_source_cte(),
        mapping.drug_source_cte(),
        # The load's SQL is checked too. It is the larger surface: four routed
        # INSERTs, two source CTEs and the accounting, all generated.
        etl.diagnosis_source_cte(source_schema="mimiciv"),
        etl.prescription_source_cte(source_schema="mimiciv"),
        etl.person_sql(cdm_schema="cdm", source_schema="mimiciv"),
        etl.observation_period_sql(cdm_schema="cdm", source_schema="mimiciv", type_concept_id=0),
        etl.visit_occurrence_sql(cdm_schema="cdm", source_schema="mimiciv", type_concept_id=0),
        etl.death_sql(cdm_schema="cdm", source_schema="mimiciv", type_concept_id=0),
        *(
            etl.routed_insert_sql(
                cdm_schema="cdm", source_schema="mimiciv", target=t, type_concept_id=0
            )
            for t in etl.ROUTED_TARGETS
        ),
        *(
            etl.accounting_sql(cdm_schema="cdm", source_schema="mimiciv", which=w)
            for w in ("diagnosis", "prescription")
        ),
    ]
    sql = " ".join(statements).lower()
    for bad in FORBIDDEN_SQL:
        assert bad not in sql, f"generated SQL contains {bad!r}"


def test_committed_sql_checks_do_no_string_matching():
    """The hand-written suites in `sql/checks/` are inside the guard too.

    Added 2026-08-06 with `etl_row_level.sql`. The guard reaches generated SQL
    because it walks the Python that generates it — which leaves committed `.sql`
    files as the one place a mapping join could be written where nothing would
    look at it. Nothing does that today, and this is what keeps it that way.
    """
    scripts = sorted(CHECKS_DIR.glob("*.sql"))
    assert scripts, f"no committed check scripts found in {CHECKS_DIR}"
    for script in scripts:
        body = executable_sql(script.read_text())
        for bad in FORBIDDEN_SQL:
            assert bad not in body, f"{script.name} contains {bad!r} in executable SQL"


def test_committed_sql_checks_traverse_no_concept_relationship():
    """`sql/checks/` must not reimplement the mapping path at all.

    Stronger than the string-matching check and aimed at a different failure: a
    second `"Maps to"` join would be perfectly correct SQL and still wrong here,
    because the project's claim is that the mapping is auditable in one place.
    `etl_row_level.sql` deliberately omits the cardinality and no-silent-drop
    clauses for exactly this reason and says so in its own header.
    """
    for script in sorted(CHECKS_DIR.glob("*.sql")):
        body = executable_sql(script.read_text())
        assert "concept_relationship" not in body, (
            f"{script.name} joins concept_relationship — the mapping path belongs in "
            "src/mimic_omop/cdm/mapping.py, where the discipline test can see it"
        )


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


# --- canonicalisation is unambiguous, on the SOURCE side --------------------
# Written 2026-08-06. Until then the module docstring claimed this check was
# "pinned by a test" and no such test existed — a guard asserted and never
# written, the same failure-by-absence class as the synthetic fixture the README
# claimed until the same day.
#
# The counts come from manifests/mapping-coverage.json rather than from a live
# query, because every test in this repo is DB-free by design: a test that only
# fails when Postgres is up is a test that stops running. scripts/mapping_
# coverage.py computes them and refuses to write its artifacts if either is
# non-zero, so the manifest cannot record a passing number for a failing build.


def _coverage_manifest() -> dict:
    path = Path(mapping.__file__).resolve().parents[3] / "manifests" / "mapping-coverage.json"
    return json.loads(path.read_text())


def test_canonicalisation_destroys_no_distinction_between_codes():
    """THE evidence for the module docstring's claim: the rewrite is injective.

    The failure a similarity match produces here is **information loss** — given
    `41401` it has no reason to keep `414.01` and `414.1` apart, and every row
    carrying either becomes indistinguishable from the other. Injectivity rules
    that out; nothing else in this module does.

    **Verified capable of failing**, which is what makes it evidence rather than
    a formality: against a deliberately broken rule (ICD truncated to three
    characters) this count is 313; against the real rule, 0.

    Asserted as exactly 0. No allowlist, no tolerance: if a future release
    produces one, the fix is the canonicalisation or a recorded decision, never
    an exempt-code list. This project learned that from `LIKE` — the
    no-string-matching guard fired on a benign prefix test and the *code* was
    rewritten rather than the guard carved, because carve-outs are how a guard
    stops guarding.
    """
    canon = _coverage_manifest()["canonicalisation"]
    assert canon, "the coverage manifest records no canonicalisation checks"
    for path, counts in canon.items():
        assert counts["raw_codes_collapsing_onto_one_canonical_form"] == 0, path


def test_the_source_concept_ambiguity_count_is_recorded_but_is_not_evidence():
    """VACUOUS-BY-CONSTRUCTION, and asserted as such rather than as a guard.

    `(concept_code, vocabulary_id)` is unique within ICD9CM, ICD10CM and NDC, so
    this count cannot be non-zero for any canonicalisation this module could
    write — it stayed at 0 under the same broken rule that drove the injectivity
    count to 313. It is kept to catch a future Athena release duplicating a code
    within a source vocabulary, and it backs no claim in the docstring.

    Asserting 0 here is therefore *not* the point; the point is that the manifest
    says out loud that it is vacuous, so a later reader cannot promote the zero
    into a fact about the mapping. That promotion is the exact error this pass
    exists to correct, and it was nearly repeated by the first fix for it.
    """
    for path, counts in _coverage_manifest()["canonicalisation"].items():
        assert counts["canonical_codes_matching_more_than_one_source_concept"] == 0, path
    note = _coverage_manifest()["what_canonicalisation_checks_are"]
    assert "VACUOUS-BY-CONSTRUCTION" in note
    assert "backs nothing" in note


def test_the_manifest_distinguishes_the_three_quantities():
    """Three counts sit near each other and only one is evidence.

    Injectivity (real), source-concept ambiguity (vacuous), and target-side
    cardinality (legitimately 99, and not a defect). The original defect was one
    phrase — "zero collisions" — reading as true of whichever the reader had in
    mind, so the manifest has to name all three apart.
    """
    note = _coverage_manifest()["what_canonicalisation_checks_are"]
    assert "only one of them is evidence" in note
    assert "VACUOUS-BY-CONSTRUCTION" in note
    assert "TARGET-side cardinality is a third, different quantity" in note
    for counts in _coverage_manifest()["canonicalisation"].values():
        assert all("source_concept" in k or "canonical_form" in k for k in counts)


def test_the_collision_checks_never_reach_a_target_concept():
    """Structural, not a naming convention: the queries stop at the join's left
    side, so they cannot count targets even by mistake."""
    for sql in (
        mapping.ambiguous_source_concept_sql(
            cdm_schema="cdm", canonicalisation_cte=mapping.condition_canonicalisation_cte()
        ),
        mapping.raw_codes_collapsing_sql(canonicalisation_cte=mapping.drug_canonicalisation_cte()),
    ):
        assert "concept_relationship" not in sql
        assert "standard_concept" not in sql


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


def test_executable_sql_strips_comments_and_message_text_but_not_running_sql():
    """The three behaviours the `sql/checks/` guard depends on, each proved.

    Without the third, stripping literals would have hidden the only place in
    those files where a mapping join can actually be written.
    """
    # 1. Prose in a comment is not executable SQL.
    assert "like" not in executable_sql("-- this explains why LIKE is forbidden\nSELECT 1;")

    # 2. A percent sign in a RAISE message is message text, not pg_trgm's operator.
    assert "% " not in executable_sql("RAISE NOTICE 'OK — % checks run', n;")

    # 3. Dollar-quoted SQL still runs, so it stays in scope.
    kept = executable_sql("EXECUTE format($q$ SELECT * FROM concept_relationship $q$);")
    assert "concept_relationship" in kept


def test_the_sql_checks_guard_would_catch_a_planted_violation(tmp_path):
    """A guard that cannot fail is a formality wearing a pass."""
    planted = tmp_path / "planted.sql"
    planted.write_text("SELECT * FROM cdm.concept WHERE concept_name ILIKE 'aspirin%';")
    body = executable_sql(planted.read_text())
    assert any(b in body for b in FORBIDDEN_SQL), "guard missed a planted ILIKE"

    joined = tmp_path / "joined.sql"
    joined.write_text("SELECT 1 FROM cdm.concept_relationship cr WHERE cr.concept_id_1 = 1;")
    assert "concept_relationship" in executable_sql(joined.read_text())
