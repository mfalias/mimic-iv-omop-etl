"""Configuration loading — the only place data paths and versions are resolved.

No module under ``src/`` may contain a path literal, a version literal, or a
URL. Swapping the 100-patient demo for full MIMIC-IV is a change to
``config/config.yaml`` and nothing else; that property is what makes the
"config change, not a rewrite" claim testable rather than asserted.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO_ROOT / "config" / "config.yaml"


@dataclass(frozen=True)
class MimicConfig:
    version: str
    data_root: Path
    base_url: str

    @property
    def schema_spec_path(self) -> Path:
        return REPO_ROOT / "config" / "schema" / f"mimic-{self.version}.yaml"


@dataclass(frozen=True)
class DatabaseConfig:
    host: str
    port: int
    name: str
    user: str

    @property
    def password(self) -> str | None:
        """Never read from a config file — environment only."""
        return os.environ.get("MIMIC_OMOP_DB_PASSWORD")


@dataclass(frozen=True)
class CdmConfig:
    version: str
    ddl_source_tag: str
    schema: str
    source_schema: str


@dataclass(frozen=True)
class Config:
    mimic: MimicConfig
    database: DatabaseConfig
    cdm: CdmConfig


def load(path: Path | None = None) -> Config:
    """Load and validate configuration.

    ``data_root`` is resolved relative to the repo root when relative, so the
    same config works regardless of the working directory a command runs from.
    """
    cfg_path = path or DEFAULT_CONFIG
    with cfg_path.open() as fh:
        raw = yaml.safe_load(fh)

    m = raw["mimic"]
    data_root = Path(m["data_root"])
    if not data_root.is_absolute():
        data_root = REPO_ROOT / data_root

    d = raw["database"]
    c = raw["cdm"]

    return Config(
        mimic=MimicConfig(
            version=str(m["version"]),
            data_root=data_root,
            base_url=m["base_url"],
        ),
        database=DatabaseConfig(
            host=d["host"], port=int(d["port"]), name=d["name"], user=d["user"]
        ),
        cdm=CdmConfig(
            version=str(c["version"]),
            ddl_source_tag=c["ddl_source_tag"],
            schema=c["schema"],
            source_schema=c["source_schema"],
        ),
    )
