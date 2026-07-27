"""The pinned CDM DDL is upstream's, unmodified — enforced here, not promised.

Two claims are made about ``sql/ddl/omop-cdm-v5.4.2/``: that the files are
byte-identical to the OHDSI tag, and that the only thing this repository does
to them is substitute the schema placeholder. Both are the kind of claim that
decays silently — someone fixes a type, adds a header, drops a line that looked
redundant — and neither is reliably caught in review.

The checksum test defends the first. The line-by-line test defends the second,
and is the stronger of the two: a checksum on the *source* file says nothing
about what happened to the text after it was read into memory.
"""

from __future__ import annotations

import pytest

from mimic_omop.cdm import ddl
from mimic_omop.config import load as load_config

CFG = load_config()

# What the pinned tag contains. Asserted rather than merely documented so that
# a tag bump cannot quietly change the shape of the target model.
EXPECTED_TABLES = 39
EXPECTED_FOREIGN_KEYS = 176


def _vendored(step: str) -> str:
    return (CFG.cdm.ddl_dir / CFG.cdm.ddl_filename(step)).read_text()


def test_every_step_is_vendored_and_matches_its_checksum():
    assert ddl.verify(CFG) == [], "vendored CDM DDL has drifted from the pinned tag"


def test_render_changes_only_the_schema_placeholder():
    """Line-by-line, so an added, removed or reordered line fails too.

    Comparing whole files would pass for any transformation that happens to
    preserve length; comparing line counts and then each line means the only
    admissible difference is the substitution itself.
    """
    for step in ddl.STEPS:
        original = _vendored(step)
        rendered = ddl.render(original, CFG.cdm.schema)

        before, after = original.splitlines(), rendered.splitlines()
        assert len(before) == len(after), f"{step}: rendering changed the line count"

        for number, (was, now) in enumerate(zip(before, after, strict=True), start=1):
            assert was.replace(ddl.PLACEHOLDER, CFG.cdm.schema) == now, (
                f"{step}:{number} differs by more than the schema substitution"
            )


def test_no_placeholder_survives_rendering():
    for step in ddl.STEPS:
        assert ddl.PLACEHOLDER not in ddl.render(_vendored(step), CFG.cdm.schema)


def test_the_placeholder_is_actually_present_upstream():
    """A substitution test passes vacuously if there is nothing to substitute.

    Each foreign key names the schema twice — once for the table being altered
    and once for the table referenced — so the constraints file carries two
    placeholders per key, not one.
    """
    assert _vendored("ddl").count(ddl.PLACEHOLDER) == EXPECTED_TABLES
    assert _vendored("constraints").count(ddl.PLACEHOLDER) == EXPECTED_FOREIGN_KEYS * 2


def test_pinned_tag_has_the_expected_shape():
    """A tag bump that changes the model must be a deliberate, visible change."""
    assert _vendored("ddl").count("CREATE TABLE") == EXPECTED_TABLES
    assert _vendored("constraints").count("FOREIGN KEY") == EXPECTED_FOREIGN_KEYS


@pytest.mark.parametrize(
    "requested",
    [
        ("constraints", "ddl"),
        ("constraints", "indices", "primary_keys", "ddl"),
        ("indices", "ddl"),
    ],
)
def test_steps_are_reordered_into_dependency_order(requested):
    """The command line says which steps, never when."""
    ordered = ddl.order_steps(requested)
    assert list(ordered) == [s for s in ddl.STEPS if s in requested]
    if "ddl" in requested:
        assert ordered[0] == "ddl"
    if "constraints" in requested:
        assert ordered[-1] == "constraints"


def test_foreign_keys_are_always_last():
    """The populated build depends on this: constraints follow the load."""
    assert ddl.STEPS[0] == "ddl"
    assert ddl.STEPS[-1] == "constraints"


@pytest.mark.parametrize(
    "schema",
    ["cdm; DROP SCHEMA public CASCADE", "public.cdm", "cdm-5", '"cdm"', "", "CDM"],
)
def test_render_rejects_a_schema_it_cannot_safely_interpolate(schema):
    """Substitution is textual, so the value is checked rather than trusted."""
    with pytest.raises(ddl.DdlError):
        ddl.render("CREATE TABLE @cdmDatabaseSchema.person ()", schema)


def test_a_drifted_file_is_named(tmp_path, monkeypatch):
    """A guard that cannot fail is not a guard."""
    from dataclasses import replace

    corrupted = tmp_path / CFG.cdm.ddl_dir.name
    corrupted.mkdir()
    for step in ddl.STEPS:
        (corrupted / CFG.cdm.ddl_filename(step)).write_text(_vendored(step))

    victim = CFG.cdm.ddl_filename("constraints")
    (corrupted / victim).write_text("-- helpfully tidied\n")

    cfg = replace(CFG, cdm=replace(CFG.cdm))
    monkeypatch.setattr(type(cfg.cdm), "ddl_dir", property(lambda self: corrupted))

    drift = ddl.verify(cfg)
    assert len(drift) == 1
    assert victim in drift[0]
    assert "CHECKSUM" in drift[0]
