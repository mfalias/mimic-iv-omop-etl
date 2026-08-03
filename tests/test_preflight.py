"""The leak pre-flight's patterns must actually bite.

`scripts/preflight.py` gates every push under the 2026-08-03 rule. A guard whose
patterns silently match nothing passes forever and guards nothing — the same
reason `test_config_discipline.py` and `test_mapping_discipline.py` carry
self-tests.

**Scope, stated honestly.** These test the *patterns*, not a planted leak in real
history. Proving the end-to-end check by rewriting this repo's history is not
worth the risk, so what is verified here is that each regex fires on the thing it
exists to catch and stays quiet on the lookalike that would make it useless. The
history traversal itself is exercised every time `make preflight` runs.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from preflight import ABSOLUTE_PATH, FORBIDDEN_PATHS, SECRET_SHAPED  # noqa: E402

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
