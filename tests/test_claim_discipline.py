"""A stated test count must equal the actual one.

The fourth guard in this repo, and the first aimed at a claim in prose rather
than at the code. Its ancestry is three facts written from what was on screen
rather than re-derived: OHDSI/MIMIC's last-commit date (wrong, caught by a
re-read), a SNOMED version from a truncated terminal printout (wrong, caught by
the vocabulary version gate), and "87 tests" against a suite of 86 (wrong,
caught by nothing for two days).

Two assertions:

1. ``manifests/test-count.json`` is current — it holds the number the suite
   actually collects right now.
2. **Every test count stated in repository documentation equals that number.**
   Documentation here means ``README.md``, ``CLAUDE.md`` and ``docs/*.md``.

There is deliberately **no exemption for historical counts.** A changelog line
saying "was 73 tests" would fail this guard, and the response is to raise it as
a decision rather than to add a carve-out — this repo already learned that
carve-outs are how a guard stops guarding, when the no-string-matching test
caught its author's own ``LIKE`` and the fix was to rewrite the code rather than
to except the line. No such claim exists today, so the strict version costs
nothing and is what gets committed.

**What this guard cannot reach**, stated because it is the honest limit: the
claim that actually drifted lived in a planning document *outside* this
repository. No test here can read it. What the manifest changes is the cost of
checking — a number with an artifact beside it is verified by opening one file,
which is exactly the citation discipline the drift violated.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from update_test_count import collect_test_count  # noqa: E402

MANIFEST = ROOT / "manifests" / "test-count.json"

# "86 tests", "1 test". Bounded so it cannot run across a sentence.
TEST_COUNT_CLAIM = re.compile(r"\b(\d{1,5})\s+tests?\b", re.IGNORECASE)

DOC_GLOBS = ("README.md", "CLAUDE.md", "docs/*.md")


def documentation_files() -> list[Path]:
    found: list[Path] = []
    for pattern in DOC_GLOBS:
        found.extend(sorted(ROOT.glob(pattern)))
    return found


def test_manifest_is_current() -> None:
    """The committed count equals what pytest collects right now."""
    assert MANIFEST.exists(), "manifests/test-count.json missing — run `make test-count`"
    recorded = json.loads(MANIFEST.read_text())
    actual, per_file = collect_test_count()

    assert recorded["tests"] == actual, (
        f"manifests/test-count.json says {recorded['tests']} tests, "
        f"pytest collects {actual}. Run `make test-count`."
    )
    assert recorded["per_file"] == dict(sorted(per_file.items())), (
        "per-file breakdown in manifests/test-count.json is stale. Run `make test-count`."
    )


def test_documentation_states_no_wrong_test_count() -> None:
    """Any test count in repo documentation matches the actual count.

    Fails on a *wrong* number, not on the absence of one — this guard does not
    require documentation to state a count, only to be right if it does.
    """
    actual, _ = collect_test_count()
    wrong: list[str] = []
    for doc in documentation_files():
        for lineno, line in enumerate(doc.read_text().splitlines(), 1):
            for match in TEST_COUNT_CLAIM.finditer(line):
                if int(match.group(1)) != actual:
                    rel = doc.relative_to(ROOT)
                    wrong.append(f"{rel}:{lineno} claims {match.group(1)}, actual {actual}")
    assert not wrong, "test-count claims disagree with the suite:\n  " + "\n  ".join(wrong)


# --- self-tests: prove each pattern actually bites -------------------------
# Same discipline as tests/test_config_discipline.py and
# tests/test_mapping_discipline.py. A guard whose pattern silently matches
# nothing passes forever and guards nothing.


def test_claim_pattern_matches_a_wrong_count() -> None:
    found = [int(m.group(1)) for m in TEST_COUNT_CLAIM.finditer("Gates: 87 tests, ruff clean.")]
    assert found == [87]


def test_claim_pattern_matches_the_singular() -> None:
    assert [m.group(1) for m in TEST_COUNT_CLAIM.finditer("1 test passing")] == ["1"]


def test_claim_pattern_ignores_unrelated_numbers() -> None:
    text = "76.5M rows across 9 tables; coverage 98.80% over 4,506 rows."
    assert not TEST_COUNT_CLAIM.findall(text)


def test_documentation_glob_finds_real_files() -> None:
    """The scan must actually reach files, or it asserts nothing."""
    docs = documentation_files()
    assert len(docs) >= 5, f"documentation scan found only {len(docs)} files"
    names = {d.name for d in docs}
    assert "README.md" in names and "licensing.md" in names
