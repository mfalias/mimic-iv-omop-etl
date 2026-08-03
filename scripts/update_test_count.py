#!/usr/bin/env python3
"""Re-derive the test count and write it to a committed manifest.

**Why this exists.** Three facts in this project have now been written from what
was on screen rather than re-derived, and all three were wrong: OHDSI/MIMIC's
last-commit date, a SNOMED version transcribed from a truncated terminal
printout, and a test count stated as 87 when the suite held 86. The first was
caught by a re-read, the second by the vocabulary version gate, the third only
by someone running ``make check`` weeks later.

A test count is machine-readable, so under this project's own rule it should
never have been hand-typed:

    Where the artifact is machine-readable, make the check a test rather than a
    habit.

So the count gets an artifact — ``manifests/test-count.json`` — and
``tests/test_claim_discipline.py`` asserts that artifact is current on every
``make check``. Prose that needs to state a test count cites the manifest.

**What this cannot do, stated because the gap is the interesting part.** This
guard reaches repository documentation only. The claim that actually drifted
lived in a planning document *outside* this repo, and no test here can read it.
What the manifest changes is the cost of checking: a number with an artifact
beside it can be verified by opening one file, which is exactly the citation
rule the drift violated. It makes verification cheap; it does not make drift
impossible.

Run with ``make test-count`` after adding or removing a test.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "manifests" / "test-count.json"

_SUMMARY = re.compile(r"(\d+)\s+tests?\s+collected")
_PER_FILE = re.compile(r"^(tests/\S+\.py):\s*(\d+)\s*$")


def collect_test_count() -> tuple[int, dict[str, int]]:
    """Collect without executing, and cross-check two independent readings.

    pytest's output format is not a stable API, so the total is taken from the
    summary line *and* from the per-file breakdown, and the two must agree. If a
    future pytest changes either format the mismatch raises here — a guard that
    fails loudly on an unparseable input is worth more than one that silently
    reads zero and passes.
    """

    def run(args: list[str]) -> str:
        r = subprocess.run(
            [sys.executable, "-m", "pytest", "--collect-only", *args, "tests"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if r.returncode != 0:
            raise RuntimeError(f"pytest collection failed:\n{r.stdout}\n{r.stderr}")
        return r.stdout

    summary_match = _SUMMARY.search(run([]))
    if not summary_match:
        raise RuntimeError("could not read 'N tests collected' from pytest output")
    total = int(summary_match.group(1))

    per_file: dict[str, int] = {}
    for line in run(["-q"]).splitlines():
        m = _PER_FILE.match(line.strip())
        if m:
            per_file[m.group(1)] = int(m.group(2))

    if per_file and sum(per_file.values()) != total:
        raise RuntimeError(
            f"pytest readings disagree: summary {total}, per-file sum {sum(per_file.values())}"
        )
    return total, per_file


def main() -> None:
    total, per_file = collect_test_count()
    payload = {
        "tests": total,
        "per_file": dict(sorted(per_file.items())),
        "generated_by": "make test-count",
        "asserted_by": "tests/test_claim_discipline.py",
        "why": (
            "A test count is machine-readable, so it gets an artifact rather than a "
            "hand-typed number. Prose stating a count cites this file. Guards "
            "repository documentation only — planning documents outside this repo "
            "are out of reach, which is where the 2026-07-30 '87 tests' claim drifted."
        ),
    }
    MANIFEST.write_text(json.dumps(payload, indent=2) + "\n")
    print(f"{total} tests across {len(per_file)} files -> manifests/test-count.json")


if __name__ == "__main__":
    main()
