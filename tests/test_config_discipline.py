"""Enforce the configuration boundary by test rather than by convention.

The README claims that swapping the 100-patient demo for full MIMIC-IV is a
change to ``config/config.yaml`` and nothing else. That claim decays the moment
someone inlines a path "just for now", and code review is not a reliable place
to catch it. So it is checked here: every string literal under ``src/`` is
walked, and a data path, a version, or a URL fails the build.

Repo-layout paths (``config/schema``, ``sql/ddl``, ``manifests``) are
deliberately *not* flagged. They describe this repository's own structure,
which does not change when the dataset does — the boundary being defended is
about the data, not about where source files live.
"""

from __future__ import annotations

import ast
import re

import pytest

from mimic_omop.config import REPO_ROOT

SRC = REPO_ROOT / "src"

# A bare version number: "2.2", "3.1", "5.4", "v5.4.2".
_VERSION = re.compile(r"^v?\d+\.\d+(\.\d+)?$")
# Anything naming the dataset or its location.
_DATA_PATH = re.compile(r"(^|/)data/|mimic-iv-|mimiciv/", re.IGNORECASE)


def _string_literals() -> list[tuple[str, int, str]]:
    """Every string constant under src/, as (relative path, line, value)."""
    found = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                found.append((str(path.relative_to(REPO_ROOT)), node.lineno, node.value))
    return found


def _offenders(predicate) -> list[str]:
    return [
        f"{rel}:{line} -> {value!r}"
        for rel, line, value in _string_literals()
        if not _is_docstring(value) and predicate(value)
    ]


def _is_docstring(value: str) -> bool:
    """Prose explaining the boundary must be allowed to mention what it forbids.

    Docstrings here are recognised structurally — multi-line, or long enough to
    be prose — rather than by position, which keeps the check simple. A path
    literal short enough to actually be used is never mistaken for prose.
    """
    return "\n" in value or len(value) > 120


def test_no_url_literal_under_src():
    offenders = _offenders(lambda v: "://" in v)
    assert offenders == [], "URLs belong in config/config.yaml only:\n  " + "\n  ".join(offenders)


def test_no_version_literal_under_src():
    offenders = _offenders(lambda v: bool(_VERSION.match(v.strip())))
    assert offenders == [], "Version literals belong in config/config.yaml only:\n  " + "\n  ".join(
        offenders
    )


def test_no_data_path_literal_under_src():
    offenders = _offenders(lambda v: bool(_DATA_PATH.search(v)))
    assert offenders == [], "Data paths belong in config/config.yaml only:\n  " + "\n  ".join(
        offenders
    )


def test_the_check_would_actually_catch_a_violation():
    """A guard that cannot fail is not a guard. Prove each pattern bites."""
    assert _VERSION.match("2.2") and _VERSION.match("v5.4.2")
    assert _DATA_PATH.search("data/mimic-iv-demo-2.2")
    assert _DATA_PATH.search("mimic-iv-demo-2.2/hosp")
    # And does not bite the repo's own layout.
    assert not _DATA_PATH.search("config/schema")
    assert not _DATA_PATH.search("sql/ddl")
    assert not _VERSION.match("%Y-%m-%d %H:%M:%S")


@pytest.mark.parametrize("key", ["version", "data_root", "base_url"])
def test_config_supplies_what_src_may_not_hardcode(key):
    """The other half: what src/ is forbidden to state, config must provide."""
    import yaml

    raw = yaml.safe_load((REPO_ROOT / "config" / "config.yaml").read_text())
    assert raw["mimic"][key], f"config/config.yaml is missing mimic.{key}"
