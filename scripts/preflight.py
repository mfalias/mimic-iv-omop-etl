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
from collections.abc import Callable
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
        |   [A-Za-z0-9_\-+=/]{6,}(?![A-Za-z0-9_\-+=/(])   # bare token, and not a call
        )
    | AKIA[0-9A-Z]{16}
    | -----BEGIN\s+(RSA|OPENSSH|DSA|EC|PGP)\s+PRIVATE\s+KEY-----
    """
)

MUST_BE_IGNORED = ("data/", "vocab/", "review/")

# Documentation placeholders. These live in history and cannot be edited out of
# it, so they are filtered at match time rather than fixed at the source. The
# list is deliberately shape-based -- an all-caps token built from the words a
# manual uses when it means "put yours here" -- and never matches a real key,
# which is lowercase-mixed and carries entropy this does not.
PLACEHOLDER_VALUE = re.compile(
    r"^(YOUR|MY|THE|A|SOME|CHANGE|CHANGEME|REPLACE|EXAMPLE|SAMPLE|TEST|DUMMY|FAKE"
    r"|PLACEHOLDER|TODO|FIXME|XXX+)[_A-Z0-9]*$"
)


def _is_placeholder(line: str) -> bool:
    """True when the only secret-shaped thing on the line is a manual's stand-in."""
    m = SECRET_SHAPED.search(line)
    if m is None:
        return False
    value = (m.group(2) or "").strip("'\"")
    return bool(value) and bool(PLACEHOLDER_VALUE.match(value))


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


def _iter_blobs(root: Path) -> list[tuple[str, str]]:
    """Every (sha, path) blob reachable from every ref, deduplicated by sha+path."""
    listing = subprocess.run(
        ["git", "rev-list", "--objects", "--all"],
        cwd=root,
        capture_output=True,
        text=True,
    ).stdout
    candidates = []
    for line in listing.splitlines():
        parts = line.split(" ", 1)
        if len(parts) == 2 and parts[1].strip():
            candidates.append((parts[0], parts[1]))
    if not candidates:
        return []
    checked = subprocess.run(
        ["git", "cat-file", "--batch-check"],
        cwd=root,
        capture_output=True,
        text=True,
        input="\n".join(sha for sha, _ in candidates),
    ).stdout.splitlines()
    return [
        (sha, path)
        # strict: a short batch-check reply means blobs went unscanned, and a
        # guard that silently scans fewer objects is the defect this file exists
        # to avoid. Raise rather than truncate.
        for (sha, path), meta in zip(candidates, checked, strict=True)
        if " blob " in meta
    ]


def _scan_blobs(
    pattern: re.Pattern[str],
    label: str,
    root: Path | None = None,
    ignore: Callable[[str], bool] | None = None,
) -> list[str]:
    """Match a pattern against every blob in every reachable commit.

    History is what a clone receives, so a secret removed in a later commit is
    still in it -- hence blobs rather than the working tree.

    **Matching happens in Python, and that is the whole point of this function.**
    The previous version shelled out to `git grep -E` with `pattern.pattern`.
    `SECRET_SHAPED` is a `re.VERBOSE` pattern carrying `(?ix)`, embedded
    whitespace and `#` comments; POSIX ERE parses none of that. `git grep` exited
    **128** with `fatal: command line, '(?ix)': repetition-operator operand
    invalid`, this function ignored the return code, read an empty stdout, and
    reported clean. `check_no_secrets` could not return a finding under any
    input, and `make preflight` printed `ok` for it on every run from the day it
    was written until 2026-08-26.

    The tests did not catch it because they asserted `SECRET_SHAPED.search(text)`
    directly, where the regex is correct. The regex was under test; the plumbing
    carrying it was not. `test_scan_blobs_*` now covers this function against a
    throwaway repository with a planted leak.

    `git grep -P` was tried as the smaller fix and also fails here: the `#`
    comments break it too. Matching in Python removes the translation step
    entirely, which is why it is the fix rather than a different regex dialect.
    """
    root = ROOT if root is None else root
    hits: list[str] = []
    for sha, path in _iter_blobs(root):
        raw = subprocess.run(["git", "cat-file", "blob", sha], cwd=root, capture_output=True).stdout
        if b"\0" in raw[:8000]:  # binary, as `git grep -I` skipped
            continue
        text = raw.decode("utf-8", "replace")
        for lineno, line in enumerate(text.splitlines(), 1):
            if not pattern.search(line):
                continue
            if ignore is not None and ignore(line):
                continue
            hits.append(f"{label}: {sha[:8]}:{path}:{lineno}: {line.strip()[:110]}")
            if len(hits) >= 20:
                return hits
    return hits


def check_no_absolute_paths() -> list[str]:
    return _scan_blobs(ABSOLUTE_PATH, "absolute path in history")


def check_no_secrets() -> list[str]:
    return _scan_blobs(SECRET_SHAPED, "secret-shaped string in history", ignore=_is_placeholder)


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
