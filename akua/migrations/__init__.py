"""Migraciones versionadas. La revisión 1 es SQL congelado, no el modelo vivo."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.engine import Engine

from akua.migrations.v001_initial import upgrade as upgrade_v001
from akua.migrations.v002_records import upgrade as upgrade_v002
from akua.migrations.v003_guardian_dni import upgrade as upgrade_v003
from akua.migrations.v004_payments import upgrade as upgrade_v004
from akua.migrations.v005_health import upgrade as upgrade_v005
from akua.migrations.v006_search import upgrade as upgrade_v006
from akua.migrations.v007_integrity import upgrade as upgrade_v007
from akua.migrations.v008_imports import upgrade as upgrade_v008
from akua.migrations.v009_finance_identity import upgrade as upgrade_v009
from akua.migrations.v010_profiles_and_legacy_payments import upgrade as upgrade_v010
from akua.migrations.v011_forms import upgrade as upgrade_v011
from akua.migrations.v012_inbox import upgrade as upgrade_v012
from akua.migrations.v013_review import upgrade as upgrade_v013
from akua.services.profile import ensure_profile_row

MIGRATIONS: tuple[tuple[int, object], ...] = (
    (1, upgrade_v001),
    (2, upgrade_v002),
    (3, upgrade_v003),
    (4, upgrade_v004),
    (5, upgrade_v005),
    (6, upgrade_v006),
    (7, upgrade_v007),
    (8, upgrade_v008),
    (9, upgrade_v009),
    (10, upgrade_v010),
    (11, upgrade_v011),
    (12, upgrade_v012),
    (13, upgrade_v013),
)


def upgrade(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        connection.exec_driver_sql(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                revision INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
            """
        )
        applied = {
            row[0]
            for row in connection.exec_driver_sql(
                "SELECT revision FROM schema_migrations"
            ).fetchall()
        }
        for revision, step in MIGRATIONS:
            if revision in applied:
                continue
            step(connection)
            connection.exec_driver_sql(
                "INSERT INTO schema_migrations (revision, applied_at) VALUES (?, ?)",
                (revision, datetime.now(timezone.utc).isoformat(timespec="seconds")),
            )
        ensure_profile_row(connection)
