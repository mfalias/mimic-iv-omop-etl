"""Run the committed SQL check suite against the configured database.

The suite itself is plain SQL a stranger can run with ``psql -f`` against their
own build — that is the point of committing it, and it must stay true. This
module only supplies the connection from ``config/config.yaml`` so that the
repo's own invocation does not restate the database name in a second place.

``psql`` is used rather than a driver because the scripts carry meta-commands
(``\\echo``, ``\\set``) that only ``psql`` understands, and rewriting them to
suit a driver would make the committed file diverge from the one a stranger is
told to run.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from mimic_omop.config import REPO_ROOT, Config
from mimic_omop.config import load as load_config

CHECKS_DIR = REPO_ROOT / "sql" / "checks"


def psql_env(cfg: Config) -> dict[str, str]:
    env = dict(os.environ)
    env.update(
        PGHOST=cfg.database.host,
        PGPORT=str(cfg.database.port),
        PGUSER=cfg.database.user,
        PGDATABASE=cfg.database.name,
        # The suite reads this to target the configured schema, so the CDM
        # schema is named in config and nowhere else.
        PGOPTIONS=f"-c mimic_omop.cdm_schema={cfg.cdm.schema}",
    )
    if cfg.database.password:
        env["PGPASSWORD"] = cfg.database.password
    return env


def run(cfg: Config, script: Path) -> int:
    result = subprocess.run(
        ["psql", "-v", "ON_ERROR_STOP=1", "-f", str(script)],
        env=psql_env(cfg),
        check=False,
    )
    return result.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the CDM SQL check suite.")
    parser.add_argument(
        "script",
        nargs="?",
        help="a single check to run; default is every .sql file in sql/checks/",
    )
    args = parser.parse_args(argv)

    cfg = load_config()
    scripts = [CHECKS_DIR / args.script] if args.script else sorted(CHECKS_DIR.glob("*.sql"))
    if not scripts:
        print(f"no check scripts found in {CHECKS_DIR.relative_to(REPO_ROOT)}", file=sys.stderr)
        return 2

    failed = 0
    for script in scripts:
        if not script.exists():
            print(f"no such check: {script}", file=sys.stderr)
            return 2
        print(f"--- {script.relative_to(REPO_ROOT)}")
        if run(cfg, script) != 0:
            failed += 1

    if failed:
        print(f"\n{failed} check script(s) exited non-zero", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
