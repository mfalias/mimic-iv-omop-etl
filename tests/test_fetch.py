"""Tests for fetch and checksum verification.

The single-space test is the point of this module: PhysioNet ships a manifest
that the standard command-line checkers reject outright, and the failure looks
like a corrupt download. Pinning the parser stops that being rediscovered.
"""

from __future__ import annotations

import hashlib

import pytest

from mimic_omop.fetch import (
    VerificationError,
    parse_sha256sums,
    remove_wget_artifacts,
    sha256_file,
    verify,
)

DIGEST_A = "a" * 64
DIGEST_B = "b" * 64


def test_parses_physionet_single_space_format():
    """PhysioNet's real format. `shasum -c` rejects this; we must not."""
    text = f"{DIGEST_A} LICENSE.txt\n{DIGEST_B} hosp/admissions.csv.gz\n"
    assert parse_sha256sums(text) == {
        "LICENSE.txt": DIGEST_A,
        "hosp/admissions.csv.gz": DIGEST_B,
    }


def test_parses_standard_two_space_format():
    """The GNU/BSD form, so the parser isn't itself a new gotcha."""
    text = f"{DIGEST_A}  LICENSE.txt\n{DIGEST_B} *hosp/admissions.csv.gz\n"
    assert parse_sha256sums(text) == {
        "LICENSE.txt": DIGEST_A,
        "hosp/admissions.csv.gz": DIGEST_B,
    }


def test_rejects_unparseable_line():
    with pytest.raises(VerificationError, match="unparseable"):
        parse_sha256sums("not-a-checksum-line\n")


def _write_dataset(root, body: bytes = b"hello\n"):
    (root / "hosp").mkdir(parents=True)
    f = root / "hosp" / "admissions.csv.gz"
    f.write_bytes(body)
    digest = hashlib.sha256(body).hexdigest()
    (root / "SHA256SUMS.txt").write_text(f"{digest} hosp/admissions.csv.gz\n")
    return f


def test_verify_passes_on_intact_files(tmp_path):
    _write_dataset(tmp_path)
    checked, failures = verify(tmp_path)
    assert (checked, failures) == (1, [])


def test_verify_fails_on_single_corrupted_byte(tmp_path):
    """The criterion's own verification: one byte changed must be caught,
    and the failure must name the offending file."""
    f = _write_dataset(tmp_path)
    original = f.read_bytes()
    f.write_bytes(b"H" + original[1:])  # flip exactly one byte

    checked, failures = verify(tmp_path)
    assert checked == 1
    assert len(failures) == 1
    assert "hosp/admissions.csv.gz" in failures[0]
    assert failures[0].startswith("MISMATCH")


def test_verify_reports_missing_file(tmp_path):
    f = _write_dataset(tmp_path)
    f.unlink()
    _, failures = verify(tmp_path)
    assert failures == ["MISSING  hosp/admissions.csv.gz"]


def test_verify_raises_without_manifest(tmp_path):
    with pytest.raises(VerificationError, match="SHA256SUMS.txt not found"):
        verify(tmp_path)


def test_removes_wget_index_artifacts(tmp_path):
    (tmp_path / "hosp").mkdir()
    (tmp_path / "icu").mkdir()
    for p in [
        tmp_path / "index.html",
        tmp_path / "hosp" / "index.html",
        tmp_path / "icu" / "index.html",
    ]:
        p.write_text("<html></html>")
    keep = tmp_path / "hosp" / "admissions.csv.gz"
    keep.write_bytes(b"x")

    removed = remove_wget_artifacts(tmp_path)

    assert len(removed) == 3
    assert not list(tmp_path.rglob("index.html"))
    assert keep.exists()


def test_sha256_file_matches_hashlib(tmp_path):
    body = b"some bytes" * 1000
    f = tmp_path / "f.bin"
    f.write_bytes(body)
    assert sha256_file(f) == hashlib.sha256(body).hexdigest()
