"""Fetch and verify the MIMIC-IV source files.

Verification is against PhysioNet's own published ``SHA256SUMS.txt``, not
checksums we generate. A self-generated checksum only proves the same bytes
were downloaded twice; PhysioNet's proves the bytes are what they published.

Two gotchas are handled here deliberately, both discovered on 2026-07-27 and
both cheap to rediscover the hard way:

1. PhysioNet's ``SHA256SUMS.txt`` separates hash and filename with a SINGLE
   space. Both ``shasum -c`` and GNU ``sha256sum -c`` require two, and reject
   the entire file with "no properly formatted SHA checksum lines found" —
   which reads like a corrupt download rather than a format mismatch.

2. ``wget -r`` writes an ``index.html`` into every directory it walks. These
   are absent from the checksum manifest and would otherwise pollute the
   row-count manifest and the conformance check.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from pathlib import Path

from mimic_omop.config import Config, load

SHA256SUMS = "SHA256SUMS.txt"
_SUM_LINE = re.compile(r"^(?P<digest>[0-9a-f]{64})\s+(?P<name>.+)$")


class VerificationError(RuntimeError):
    """Raised when a downloaded file does not match its published checksum."""


def parse_sha256sums(text: str) -> dict[str, str]:
    """Parse PhysioNet's checksum manifest into {relative_path: digest}.

    Tolerates both the single-space form PhysioNet ships and the two-space
    form the standard tools expect, so the parser is not itself a gotcha.
    """
    sums: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        m = _SUM_LINE.match(line)
        if not m:
            raise VerificationError(f"unparseable checksum line: {line!r}")
        sums[m.group("name").lstrip("*")] = m.group("digest")
    return sums


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while block := fh.read(chunk):
            h.update(block)
    return h.hexdigest()


def remove_wget_artifacts(root: Path) -> list[Path]:
    """Delete index.html files wget leaves behind. Returns what was removed."""
    removed = [p for p in root.rglob("index.html") if p.is_file()]
    for p in removed:
        p.unlink()
    return removed


def verify(root: Path) -> tuple[int, list[str]]:
    """Verify every file listed in SHA256SUMS.txt. Returns (checked, failures)."""
    manifest = root / SHA256SUMS
    if not manifest.exists():
        raise VerificationError(f"{SHA256SUMS} not found in {root}")

    sums = parse_sha256sums(manifest.read_text())
    failures: list[str] = []
    for rel, expected in sums.items():
        target = root / rel
        if not target.exists():
            failures.append(f"MISSING  {rel}")
            continue
        actual = sha256_file(target)
        if actual != expected:
            failures.append(f"MISMATCH {rel} (expected {expected}, got {actual})")
    return len(sums), failures


def download(cfg: Config) -> Path:
    """Mirror the dataset with wget, into ``data_root``.

    ``-N`` (timestamping) and ``-c`` (continue) together make this idempotent
    and resumable; re-running after a complete download transfers nothing.
    """
    root = cfg.mimic.data_root
    root.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "wget",
            "-r",
            "-N",
            "-c",
            "-np",
            "-q",
            "--show-progress",
            "--cut-dirs=3",
            "-nH",
            "-P",
            str(root),
            cfg.mimic.base_url,
        ],
        check=True,
    )
    return root


def main() -> int:
    cfg = load()
    root = download(cfg)

    removed = remove_wget_artifacts(root)
    if removed:
        print(f"removed {len(removed)} wget index.html artifact(s)")

    checked, failures = verify(root)
    if failures:
        print(f"CHECKSUM VERIFICATION FAILED ({len(failures)} of {checked}):", file=sys.stderr)
        for f in failures:
            print(f"  {f}", file=sys.stderr)
        return 1

    print(f"verified {checked}/{checked} files against PhysioNet {SHA256SUMS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
