"""Datos de contacto, tutores compartidos, fotos e inscripciones. Conserva las filas de la revisión 1."""

from __future__ import annotations


def upgrade(connection) -> None:
    connection.exec_driver_sql("ALTER TABLE persons ADD COLUMN address TEXT")
    connection.exec_driver_sql("ALTER TABLE persons ADD COLUMN email TEXT")
    connection.exec_driver_sql("ALTER TABLE persons ADD COLUMN phone TEXT")
    connection.exec_driver_sql("ALTER TABLE persons ADD COLUMN phone_alt TEXT")
    connection.exec_driver_sql(
        """
        ALTER TABLE persons ADD COLUMN record_status TEXT NOT NULL DEFAULT 'activo'
        CHECK (record_status IN ('activo', 'baja'))
        """
    )
    connection.exec_driver_sql(
        """
        ALTER TABLE persons ADD COLUMN photo_kind TEXT NOT NULL DEFAULT 'ninguna'
        CHECK (photo_kind IN ('ninguna', 'ejemplo', 'cargada'))
        """
    )
    connection.exec_driver_sql(
        "UPDATE persons SET photo_kind = 'ejemplo' WHERE has_example_photo = 1"
    )
    connection.exec_driver_sql("ALTER TABLE enrollments ADD COLUMN notes TEXT NOT NULL DEFAULT ''")
    connection.exec_driver_sql("ALTER TABLE enrollments ADD COLUMN starts_on TEXT")
    connection.exec_driver_sql("ALTER TABLE enrollments ADD COLUMN ends_on TEXT")
    _share_guardians(connection)


def _share_guardians(connection) -> None:
    connection.exec_driver_sql(
        """
        CREATE TABLE guardian_links_import (
            person_id INTEGER NOT NULL,
            guardian_id INTEGER NOT NULL,
            relationship TEXT NOT NULL,
            is_primary INTEGER NOT NULL
        )
        """
    )
    connection.exec_driver_sql(
        """
        INSERT INTO guardian_links_import (person_id, guardian_id, relationship, is_primary)
        SELECT person_id, id, relationship, is_primary FROM guardians
        """
    )
    connection.exec_driver_sql(
        """
        CREATE TABLE guardians_v2 (
            id INTEGER PRIMARY KEY,
            full_name TEXT NOT NULL CHECK (length(trim(full_name)) > 0),
            phone_1 TEXT,
            phone_2 TEXT,
            occupation TEXT,
            email TEXT
        )
        """
    )
    connection.exec_driver_sql(
        """
        INSERT INTO guardians_v2 (id, full_name, phone_1, phone_2)
        SELECT id, full_name, phone_1, phone_2 FROM guardians
        """
    )
    connection.exec_driver_sql("DROP INDEX IF EXISTS ix_guardians_person")
    connection.exec_driver_sql("DROP TABLE guardians")
    connection.exec_driver_sql("ALTER TABLE guardians_v2 RENAME TO guardians")
    connection.exec_driver_sql(
        """
        CREATE TABLE person_guardians (
            id INTEGER PRIMARY KEY,
            person_id INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
            guardian_id INTEGER NOT NULL REFERENCES guardians(id) ON DELETE RESTRICT,
            relationship TEXT NOT NULL CHECK (relationship IN ('madre', 'padre', 'tutora', 'tutor', 'otro')),
            is_primary INTEGER NOT NULL DEFAULT 0 CHECK (is_primary IN (0, 1)),
            UNIQUE (person_id, guardian_id)
        )
        """
    )
    connection.exec_driver_sql(
        """
        INSERT INTO person_guardians (person_id, guardian_id, relationship, is_primary)
        SELECT person_id, guardian_id, relationship, is_primary FROM guardian_links_import
        """
    )
    connection.exec_driver_sql("DROP TABLE guardian_links_import")
    connection.exec_driver_sql(
        "CREATE INDEX ix_person_guardians_person ON person_guardians (person_id)"
    )
    connection.exec_driver_sql(
        "CREATE INDEX ix_person_guardians_guardian ON person_guardians (guardian_id)"
    )
