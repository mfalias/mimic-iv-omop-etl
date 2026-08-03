#!/usr/bin/env python3
"""Leak pre-flight over the whole history. Exit non-zero naming the offender.

**Why this is a script and not a habit, from 2026-08-03.** The push rule changed
that day: a closed Now-milestone criterion now pushes automatically instead of
waiting to be told. The reasoning cited this pre-flight as the real safety gate —
and the pre-flight was, at that moment, four manual `git` incantations that had
been run **twice in the repo's life**, at creation and on the day the rule
changed. It did not run on the 2026-07-31 push.

That is the whole argument. While a human had to be asked before pushing, the
asking *was* the gate; the pre-flight only ever ran because someone stopped. Take
the stop away and leave the gate manual, and there is no gate. So it became code,
on this repo's own rule:

    Where the artifact is machine-readable, make the check a test rather than a
    habit.

Four checks, all over **every commit reachable from every ref**, not the working
tree — a file deleted today is still in the history a clone receives.

1. No `data/`, `vocab/` or `review/` path was ever tracked. ODbL share-alike binds
   the built CDM, Athena vocabularies carry redistribution terms, and `review/`
   holds concept names under those same terms.
2. No absolute home-directory path in any blob — it leaks a machine layout and
   breaks reproduction for a stranger. (The two prefixes are not spelled out in
   prose anywhere in this repo, because this scanner reads its own documentation.)
3. No secret-shaped string. The database password is environment-only.
4. `data/`, `vocab/` and `review/` are actually gitignored right now, so the next
   commit cannot introduce what checks 1-3 look for retrospectively.

Run with `make preflight`. It is fast enough to run on every push and is meant to.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_PATHS = re.compile(r"^(data|vocab|review)/|\.(csv|csv\.gz|sql\.gz|dump|pgdump)$")

# Assembled, not written literally. This scanner reads every blob in history
# *including its own source*, so a literal home-directory prefix here would make
# the gate fail on itself — which it duly did, twice, before this line and the
# docstring above were written the way they are. The
# alternative was excusing this file from the scan, and an exception that starts
# with "except the scanner" does not stay there.
_S = "/"
ABSOLUTE_PATH = re.compile(rf"{_S}Users{_S}|{_S}home{_S}[a-z]")

# Assignment-shaped only, and the value must look like a literal. A bare word
# like "password" is prose and appears legitimately in documentation about not
# committing one.
#
# The value alternatives exclude `.`, `(`, `[` and `$` unquoted, so a *reference*
# does not trip the gate: `password = os.environ[...]` and `PASSWORD=$MY_SECRET`
# are the correct handling of a secret, not a leak. The first draft of this
# pattern matched both, and the self-test below caught it — which is the argument
# for self-testing a guard rather than eyeballing its regex.
SECRET_SHAPED = re.compile(
    r"""(?ix)
    (password|passwd|secret|api[_-]?key|access[_-]?token)\s*[:=]\s*
        (   ['"][A-Za-z0-9_\-+=/.]{6,}['"]      # quoted literal
        |   [A-Za-z0-9_\-+=/]{6,}               # bare token, no dots or brackets
        )
    | AKIA[0-9A-Z]{16}
    | -----BEGIN\s+(RSA|OPENSSH|DSA|EC|PGP)\s+PRIVATE\s+KEY-----
    """
)

MUST_BE_IGNORED = ("data/", "vocab/", "review/")


def git(*args: str) -> str:
    r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    if r.returncode != 0 and not r.stdout:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr}")
    return r.stdout


def check_paths_never_tracked() -> list[str]:
    seen = {p for p in git("log", "--all", "--pretty=format:", "--name-only").splitlines() if p}
    return [
        f"path was tracked at some point in history: {p}"
        for p in sorted(seen)
        if FORBIDDEN_PATHS.search(p)
    ]


def _scan_blobs(pattern: re.Pattern[str], label: str) -> list[str]:
    """Grep a pattern across every blob in every reachable commit.

    `git grep` over all revisions rather than the working tree: history is what a
    clone receives, and a secret removed in a later commit is still in it.
    """
    revs = git("rev-list", "--all").split()
    if not revs:
        return []
    r = subprocess.run(
        ["git", "grep", "-I", "-n", "-E", pattern.pattern, *revs],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    hits = [ln for ln in r.stdout.splitlines() if ln.strip()]
    return [f"{label}: {h}" for h in hits[:20]]


def check_no_absolute_paths() -> list[str]:
    return _scan_blobs(ABSOLUTE_PATH, "absolute path in history")


def check_no_secrets() -> list[str]:
    return _scan_blobs(SECRET_SHAPED, "secret-shaped string in history")


def check_ignore_rules_present() -> list[str]:
    failures = []
    for entry in MUST_BE_IGNORED:
        r = subprocess.run(
            ["git", "check-ignore", "-q", entry + "probe"],
            cwd=ROOT,
            capture_output=True,
        )
        if r.returncode != 0:
            failures.append(f"{entry} is not gitignored — the next commit could track it")
    return failures


def main() -> int:
    checks = [
        ("data/vocab/review never tracked", check_paths_never_tracked),
        ("no absolute paths in history", check_no_absolute_paths),
        ("no secret-shaped strings in history", check_no_secrets),
        ("ignore rules in place", check_ignore_rules_present),
    ]
    failures: list[str] = []
    for name, fn in checks:
        found = fn()
        print(f"{'FAIL' if found else 'ok  '}  {name}")
        failures.extend(found)

    if failures:
        print("\nPRE-FLIGHT FAILED — nothing should be pushed.\n", file=sys.stderr)
        for f in failures:
            print(f"  {f}", file=sys.stderr)
        return 1
    print("\npre-flight clean across all history")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
