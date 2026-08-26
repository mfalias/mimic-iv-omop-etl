"""The leak pre-flight's patterns must actually bite.

`scripts/preflight.py` gates every push under the 2026-08-03 rule. A guard whose
patterns silently match nothing passes forever and guards nothing — the same
reason `test_config_discipline.py` and `test_mapping_discipline.py` carry
self-tests.

**Scope, corrected 2026-08-26.** This note used to end: *"The history traversal
itself is exercised every time `make preflight` runs."* That was false, and it is
why the secret check went unguarded from the day it was written. The traversal
ran, `git grep -E` rejected the verbose `SECRET_SHAPED` pattern with exit 128,
`_scan_blobs` ignored the return code and read empty stdout as clean, and
`make preflight` printed `ok` for a check that could not fail. **Testing the
pattern is not testing the path that carries it** — the sentence above asserted
coverage that no test provided, which is the failure this file now closes.

The pattern tests below still do what they always did. What is new is
`test_scan_blobs_*`, which builds a throwaway repository, plants a leak, deletes
it from the working tree, and asserts the scan still finds it in history. That is
the end-to-end check the old note claimed for free.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from preflight import (  # noqa: E402
    ABSOLUTE_PATH,
    FORBIDDEN_PATHS,
    PLACEHOLDER_VALUE,
    SECRET_SHAPED,
    _is_placeholder,
    _scan_blobs,
)

# --- forbidden paths -------------------------------------------------------


def test_forbidden_paths_catch_the_three_directories() -> None:
    for path in (
        "data/mimic-iv-demo-2.2/hosp/patients.csv",
        "vocab/CONCEPT.csv",
        "review/hand-check-review.md",
    ):
        assert FORBIDDEN_PATHS.search(path), path


def test_forbidden_paths_catch_bare_data_extensions() -> None:
    for path in ("manifests/export.csv", "backup.dump", "cdm.sql.gz"):
        assert FORBIDDEN_PATHS.search(path), path


def test_forbidden_paths_allow_legitimate_repo_files() -> None:
    for path in (
        "docs/hand-check.md",
        "src/mimic_omop/cdm/mapping.py",
        "manifests/test-count.json",
        "sql/ddl/mimiciv-2.2.sql",
    ):
        assert not FORBIDDEN_PATHS.search(path), path


# --- absolute paths --------------------------------------------------------


def test_absolute_path_catches_real_home_directories() -> None:
    """Assembled at runtime, for the same reason as the secret fixtures below.

    This is not hypothetical: the pre-flight **blocked this file's own first
    commit**, naming line 56 for a literal home-directory fixture, and then
    blocked it again for the pattern definition in `scripts/preflight.py`. Caught
    twice on its first real runs, against its author, which is the argument for
    the gate rather than a footnote to it. The username is dropped too — a
    fixture never needed one.
    """
    mac = "/" + "Users/someone/project/data"
    linux = "root = /" + "home/someone/vocab"
    assert ABSOLUTE_PATH.search(mac)
    assert ABSOLUTE_PATH.search(linux)


def test_absolute_path_ignores_relative_and_url_paths() -> None:
    for text in (
        "data/mimic-iv-demo-2.2",
        "https://physionet.org/files/mimic-iv-demo/2.2/",
        "./config/config.yaml",
    ):
        assert not ABSOLUTE_PATH.search(text), text


# --- secret-shaped strings -------------------------------------------------


def test_secret_pattern_catches_assignments() -> None:
    """Positive fixtures are assembled at runtime, never written as literals.

    `make preflight` greps every blob in history, so a literal secret-shaped
    string sitting in this file would trip the gate it exists to test. The
    alternative was excusing this path from the scan — and this repo already
    learned, when the no-string-matching test caught its author's own `LIKE`,
    that carve-outs are how a guard stops guarding. Assembling costs two lines
    and keeps the scan exception-free.
    """
    pw = "pass" + "word"
    api = "api" + "_key"
    token = "ACCESS" + "_TOKEN"
    aws = "AKIA" + "IOSFODNN7EXAMPLE"
    pem = "-----BEGIN " + "RSA PRIVATE KEY-----"
    for text in (
        f'{pw} = "hunter2andthensome"',
        f"{api}: sk-abcdefghijklmnop",
        f"{token}=ghp_0123456789abcdef",
        aws,
        pem,
    ):
        assert SECRET_SHAPED.search(text), text


def test_secret_pattern_ignores_prose_and_env_references() -> None:
    """The docs talk about passwords constantly. That must not trip the gate."""
    for text in (
        "Password comes from MIMIC_OMOP_DB_PASSWORD, never this file.",
        "the DB password is environment-only and never in config",
        "password = os.environ[",
        'password: ""',
        "export MIMIC_OMOP_DB_PASSWORD=$MY_SECRET",
    ):
        assert not SECRET_SHAPED.search(text), text


# --- the scan itself, not just its patterns -------------------------------


def _throwaway_repo(tmp_path: Path, files: dict[str, str], delete: str | None = None) -> Path:
    """A real git repository with real commits, built for one assertion.

    Secret-shaped fixtures are assembled by the caller, never written as literals
    in this file, for the same reason the pattern tests assemble theirs: every
    blob here is scanned by `make preflight`.
    """
    subprocess.run(["git", "init", "-q", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.invalid"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "test"], cwd=tmp_path, check=True)
    for name, body in files.items():
        (tmp_path / name).write_text(body)
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-qm", "first"], cwd=tmp_path, check=True)
    if delete is not None:
        subprocess.run(["git", "rm", "-q", delete], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-qm", "second"], cwd=tmp_path, check=True)
    return tmp_path


def test_scan_blobs_finds_a_secret_deleted_from_the_working_tree(tmp_path: Path) -> None:
    """The regression test for the 2026-08-26 defect.

    A leak removed in a later commit is still in every clone. This asserts the
    scan reads history rather than the checkout -- and, because it goes through
    `_scan_blobs` rather than the regex, it fails if the pattern is ever handed
    to an engine that cannot parse it.
    """
    api = "api" + "_key"
    repo = _throwaway_repo(
        tmp_path,
        {"leaked.yml": f"{api}: pa-NOTAREALKEY_00000000000000000000\n"},
        delete="leaked.yml",
    )
    assert not (repo / "leaked.yml").exists()
    hits = _scan_blobs(SECRET_SHAPED, "secret", root=repo, ignore=_is_placeholder)
    assert len(hits) == 1, hits
    assert "leaked.yml" in hits[0]


def test_scan_blobs_stays_quiet_on_correct_handling(tmp_path: Path) -> None:
    """The negative control. A scan that fires on everything is as useless as one
    that fires on nothing, and only running both directions distinguishes them."""
    pw = "pass" + "word"
    repo = _throwaway_repo(
        tmp_path,
        {
            "config.py": f"{pw} = os.environ['DB_{pw.upper()}']\n",
            "README.md": f"The {pw} is environment-only and never committed.\n",
        },
    )
    assert _scan_blobs(SECRET_SHAPED, "secret", root=repo, ignore=_is_placeholder) == []


def test_scan_blobs_skips_documentation_placeholders(tmp_path: Path) -> None:
    """`YOUR_KEY` in a manual is not a leak, and it sits in this repo's own
    history where it cannot be edited out. Filtered at match time instead."""
    api = "api" + "key"
    repo = _throwaway_repo(tmp_path, {"setup.md": f"java -Dumls-{api}=YOUR_KEY -jar cpt4.jar 5\n"})
    assert _scan_blobs(SECRET_SHAPED, "secret", root=repo) != []
    assert _scan_blobs(SECRET_SHAPED, "secret", root=repo, ignore=_is_placeholder) == []


def test_placeholder_filter_does_not_swallow_a_real_key() -> None:
    """The filter is shape-based on purpose. A real key is not all-caps prose."""
    api = "api" + "_key"
    assert not _is_placeholder(f"{api}=pa-NOTAREALKEY_00000000000000000000")
    assert _is_placeholder(f"{api}=YOUR_KEY")
    assert PLACEHOLDER_VALUE.match("CHANGEME")
    assert not PLACEHOLDER_VALUE.match("pa-NOTAREALKEY_00000000000000000000")


def test_bare_value_followed_by_a_paren_is_a_call_not_a_literal() -> None:
    """`password = db_password(),` is correct handling. The module docstring
    always claimed references were excluded; before 2026-08-26 that was only
    accidentally true, for references whose first identifier was under 6 chars."""
    pw = "pass" + "word"
    assert not SECRET_SHAPED.search(f"{pw} = db_{pw}(),")
    assert SECRET_SHAPED.search(f"{pw} = hunter2andthensome")
