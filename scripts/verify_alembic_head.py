"""Verify that PostgreSQL is upgraded to every current repository Alembic head."""

from __future__ import annotations

import os
import base64
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    database_uri = os.environ["SQLALCHEMY_DATABASE_URI"]
    alembic_config = Config(str(ROOT / "migrations" / "alembic.ini"))
    alembic_config.set_main_option("script_location", str(ROOT / "migrations"))
    script = ScriptDirectory.from_config(alembic_config)
    expected_heads = set(script.get_heads())
    if not expected_heads:
        raise SystemExit("Repository Alembic history has no head revision")

    engine = create_engine(database_uri)
    with engine.connect() as connection:
        current_heads = set(
            connection.execute(text("SELECT version_num FROM alembic_version")).scalars()
        )

    if current_heads != expected_heads:
        raise SystemExit(
            "PostgreSQL is not at the repository Alembic head(s): "
            f"database={sorted(current_heads)} repository={sorted(expected_heads)}"
        )

    print(
        "PostgreSQL matches repository Alembic head(s): "
        + ", ".join(sorted(expected_heads))
    )

    if (
        os.getenv("APP_ENV", "").strip().lower() == "staging"
        and os.getenv("RAILWAY_ENVIRONMENT_NAME") == "staging"
        and os.getenv("RAILWAY_PROJECT_ID") == "4acf602f-11e1-4da5-99e5-d0483ae56374"
        and os.getenv("RAILWAY_ENVIRONMENT_ID") == "2a158e6f-e984-4092-8e4f-046a403c5752"
        and os.getenv("STAGING_SYNTHETIC_FIXTURES_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}
    ):
        with tempfile.TemporaryDirectory(prefix="aura-staging-smoke-") as home:
            subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "smoke_isolated_staging_assessment.py")],
                check=True, cwd=home, timeout=45,
                env={
                    "PATH": os.defpath,
                    "HOME": home,
                    "APP_ENV": "testing",
                    "AURA_ISOLATED_ASSESSMENT_SMOKE": "1",
                    "SECRET_KEY": secrets.token_urlsafe(48),
                    "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                    "PROFILE_ENCRYPTION_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii"),
                    "PROFILE_ENCRYPTION_KEY_VERSION": "staging-synthetic-only",
                    "PYTHON_DOTENV_DISABLED": "1",
                },
            )


if __name__ == "__main__":
    main()
