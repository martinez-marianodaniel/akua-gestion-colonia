"""DNI opcional del tutor y parentescos ampliados. Conserva las filas anteriores."""

from __future__ import annotations

_RELATIONSHIPS = (
    "'madre', 'padre', 'tia', 'tio', 'abuela', 'abuelo', 'tutora', 'tutor', 'legal', 'otro'"
)


def upgrade(connection) -> None:
    columns = {
        row[1]
        for row in connection.exec_driver_sql("PRAGMA table_info(guardians)").fetchall()
    }
    if "dni" not in columns:
        connection.exec_driver_sql("ALTER TABLE guardians ADD COLUMN dni TEXT")
    connection.exec_driver_sql(
        f"""
        CREATE TABLE person_guardians_v3 (
            id INTEGER PRIMARY KEY,
            person_id INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
            guardian_id INTEGER NOT NULL REFERENCES guardians(id) ON DELETE RESTRICT,
            relationship TEXT NOT NULL CHECK (relationship IN ({_RELATIONSHIPS})),
            is_primary INTEGER NOT NULL DEFAULT 0 CHECK (is_primary IN (0, 1)),
            UNIQUE (person_id, guardian_id)
        )
        """
    )
    connection.exec_driver_sql(
        """
        INSERT INTO person_guardians_v3 (id, person_id, guardian_id, relationship, is_primary)
        SELECT id, person_id, guardian_id, relationship, is_primary FROM person_guardians
        """
    )
    connection.exec_driver_sql("DROP TABLE person_guardians")
    connection.exec_driver_sql("ALTER TABLE person_guardians_v3 RENAME TO person_guardians")
    connection.exec_driver_sql(
        "CREATE INDEX ix_person_guardians_person ON person_guardians (person_id)"
    )
    connection.exec_driver_sql(
        "CREATE INDEX ix_person_guardians_guardian ON person_guardians (guardian_id)"
    )
